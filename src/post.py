"""Pipeline de publicación automática para @woodandstoneworld.

Flujo: elegir lugar real -> Claude escribe prompt de imagen + texto -> generar imagen IA
-> preparar JPEG 4:5 -> alojarla en una URL pública -> publicar con la API oficial de Instagram
-> publicar la misma imagen, animada, como reel.

Uso:
    python src/post.py              # genera y publica
    python src/post.py --dry-run    # genera imagen y texto, NO publica (para revisar)
"""
from __future__ import annotations

import argparse
import base64
import datetime as dt
import hashlib
import io
import json
import os
import random
import re
import subprocess
import sys
import time
from pathlib import Path

import anthropic
import requests
import yaml
from PIL import Image

from reel import make_reel

ROOT = Path(__file__).resolve().parent.parent
HISTORY = ROOT / "data" / "history.json"
POSTS_DIR = ROOT / "posts"
REELS_DIR = ROOT / "reels"  # no se guarda en el repositorio: el vídeo se envía directamente a Instagram


def env(name: str, default: str | None = None) -> str:
    val = os.environ.get(name, default)
    if val is None or val == "":
        sys.exit(f"Falta la variable de entorno {name}. Revisa el README (paso de configuración).")
    return val


# ---------------------------------------------------------------- 1. elegir lugar
def load_history() -> list[dict]:
    return json.loads(HISTORY.read_text()) if HISTORY.exists() else []


def save_history(history: list[dict]) -> None:
    HISTORY.parent.mkdir(exist_ok=True)
    HISTORY.write_text(json.dumps(history, ensure_ascii=False, indent=2))


def pick_place(places: list[dict], history: list[dict], avoid_days: int) -> dict:
    cutoff = dt.date.today() - dt.timedelta(days=avoid_days)
    recent = {h["place"] for h in history if dt.date.fromisoformat(h["date"]) >= cutoff}
    last_cats = [h.get("category") for h in history[-2:]]
    candidates = [p for p in places if p["name"] not in recent] or places
    # variedad: evita tres posts seguidos de la misma categoría
    varied = [p for p in candidates if not (len(last_cats) == 2 and last_cats[0] == last_cats[1] == p["category"])]
    return random.choice(varied or candidates)


# ---------------------------------------------------------------- 2. planificar con Claude
PLAN_SCHEMA = {
    "type": "object",
    "properties": {
        "image_prompt": {"type": "string"},
        "caption_es": {"type": "string"},
        "caption_en": {"type": "string"},
        "hashtags": {"type": "array", "items": {"type": "string"}},
        "alt_text": {"type": "string"},
    },
    "required": ["image_prompt", "caption_es", "caption_en", "hashtags", "alt_text"],
    "additionalProperties": False,
}

SYSTEM = """Eres el director creativo de @woodandstoneworld, una cuenta de Instagram de lujo, arquitectura,
paisajes y fotografía artística. Cada post es una imagen generada con IA que representa con fidelidad un lugar
o construcción REAL (forma, materiales, entorno y luz reconocibles; nada de inventar edificios que no existen).

Reglas para figuras humanas: solo si se pide. Deben ser personas totalmente ficticias, generadas por IA,
que no se parezcan a ninguna persona real ni famosa. Trátalas de forma muy artística y editorial: siluetas,
de espaldas, a contraluz, en movimiento, pequeñas en el encuadre o como elemento escultórico. Nunca menores,
nunca desnudos, nunca contenido sexualizado.

Texto del post: el objetivo es que quien NO sigue la cuenta se pare, lo comparta o lo guarde. Estructura, por idioma:
1) Primera línea de menos de 90 caracteres, sola en su párrafo: un dato sorprendente y verdadero o una idea que dé curiosidad.
   Es lo único que se ve antes de "más". Nada de arranques genéricos ("At dawn...", "Some places...", "A place to...").
2) Dos o tres frases cortas con el nombre completo del lugar, la ciudad y el país escritos con las palabras que la gente busca,
   y un dato concreto (arquitecto, año, material, historia).
3) Una última línea con UNA sola invitación natural: enviárselo a alguien con quien se iría, guardarlo para un viaje
   o una pregunta fácil de responder. Varía de un post a otro y no exageres.
Tono cálido y elegante, sin clichés ("breathe slowly", "timeless", "whisper", "stillness"). Máximo 1 emoji. No inventes datos: si no estás seguro,
no lo menciones. No afirmes que la imagen es una fotografía real.

Hashtags: relevantes y específicos del lugar y temática, sin espacios, empezando por #. No uses hashtags sobre IA (#aiart, #ai, #midjourney...)."""


def plan_post(place: dict, cfg: dict, with_figure: bool, lifestyle: str | None = None) -> dict:
    client = anthropic.Anthropic()  # lee ANTHROPIC_API_KEY
    ask = (
        f"Lugar: {place['name']} — {place['location']} (categoría: {place['category']}).\n"
        f"Figura humana artística IA: {'SÍ, incluye una' if with_figure else 'NO, sin personas'}.\n"
        f"Público objetivo: {cfg.get('audience', 'general')}. Imagen y texto deben resultarle atractivos y aspiracionales.\n"
        + (f"Países donde se promociona la cuenta: {', '.join(cfg['target_countries'])}. Escribe en un inglés sencillo que se entienda en todos ellos.\n" if cfg.get('target_countries') else "")
        + (f"Detalle de estilo de vida a integrar con naturalidad (sin tapar el lugar, que sigue siendo protagonista): {lifestyle}.\n" if lifestyle else "")
        + (f"Si hay figura humana, que sea una mujer ficticia elegante, vista de espaldas, de perfil o a lo lejos, estilo editorial de viajes.\n" if with_figure else "")
        + "Sin objetos de atrezo colocados delante (sillas con mantas, sombreros, bandejas, copas, bolsos, libros, maletas, flores puestas para la foto): solo lo que existe de verdad en el lugar, como en una foto documental real.\n"
        + f"Estilo visual de la cuenta: {cfg['visual_style']}\n\n"
        "Devuelve: image_prompt (en inglés, detallado y fotorrealista: describe el lugar real con precisión arquitectónica, como lo vería un fotógrafo profesional in situ: punto de vista concreto, hora del día, objetivo y focal, luz natural creíble, materiales y texturas reales; encuadre vertical 4:5; la vista más reconocible y espectacular del lugar, con un punto focal claro que se entienda en miniatura en el móvil; primer plano limpio, sin objetos de atrezo ni bodegones montados; evita todo lo que suene a ilustración o render, "
        "luz, composición y el estilo de la cuenta), caption_es, caption_en, hashtags (4, específicos: el lugar, el arquitecto o estilo, el país y el tema; nada genérico como #wanderlust o #travelgram) y alt_text "
        f"(descripción accesible de la imagen en {'inglés' if cfg.get('caption_language') == 'en' else 'español'}, máx. 200 caracteres)."
    )
    resp = client.beta.messages.create(
        model=cfg["text_model"],
        max_tokens=16000,
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
        output_config={"effort": "medium", "format": {"type": "json_schema", "schema": PLAN_SCHEMA}},
        system=SYSTEM,
        messages=[{"role": "user", "content": ask}],
    )
    if resp.stop_reason == "refusal":
        raise RuntimeError(f"Claude rechazó planificar este post: {resp.stop_details}")
    text = "".join(b.text for b in resp.content if b.type == "text")
    return json.loads(text)


def build_caption(plan: dict, cfg: dict) -> str:
    lang = cfg.get("caption_language", "es+en")
    parts = []
    if "es" in lang:
        parts.append(plan["caption_es"].strip())
    if "en" in lang:
        parts.append(plan["caption_en"].strip())
    tags: list[str] = []
    for t in cfg["base_hashtags"] + plan["hashtags"]:
        t = "#" + re.sub(r"[^\w]", "", t.lstrip("#"))
        if t.lower() not in {x.lower() for x in tags} and len(t) > 1:
            tags.append(t)
    tags = tags[: min(cfg.get("max_hashtags", 5), 30)]
    follow = (cfg.get("follow_line") or "").strip()
    disclosure = (cfg.get("ai_disclosure") or "").strip()
    caption = "\n\n".join(parts + ([follow] if follow else []) + ([disclosure] if disclosure else []) + [" ".join(tags)])
    return caption[:2200]  # límite de Instagram


# ---------------------------------------------------------------- 3. generar imagen
class ImageRejected(RuntimeError):
    """El filtro de seguridad de OpenAI rechazó el prompt (a veces por error)."""


def generate_image(prompt: str, cfg: dict) -> Image.Image:
    r = requests.post(
        "https://api.openai.com/v1/images/generations",
        headers={"Authorization": f"Bearer {env('OPENAI_API_KEY')}"},
        json={"model": cfg["image_model"], "prompt": prompt, "size": "1024x1536", "n": 1},
        timeout=300,
    )
    if r.status_code == 400 and "safety" in r.text:
        raise ImageRejected(f"Imagen rechazada por el filtro: {r.text[:500]}")
    if r.status_code >= 400:
        raise RuntimeError(f"Error generando imagen ({r.status_code}): {r.text[:500]}")
    data = r.json()["data"][0]
    raw = base64.b64decode(data["b64_json"]) if data.get("b64_json") else requests.get(data["url"], timeout=120).content
    return Image.open(io.BytesIO(raw))


def to_instagram_jpeg(img: Image.Image, path: Path) -> Path:
    """Recorta a 4:5 vertical (1080x1350), el formato que más ocupa en el feed, y guarda en JPEG."""
    img = img.convert("RGB")
    w, h = img.size
    target = 4 / 5
    if w / h > target:  # demasiado ancha
        nw = int(h * target)
        img = img.crop(((w - nw) // 2, 0, (w - nw) // 2 + nw, h))
    else:  # demasiado alta
        nh = int(w / target)
        img = img.crop((0, (h - nh) // 2, w, (h - nh) // 2 + nh))
    img = img.resize((1080, 1350), Image.LANCZOS)
    path.parent.mkdir(parents=True, exist_ok=True)
    img.save(path, "JPEG", quality=92, optimize=True, progressive=False)
    return path


# ---------------------------------------------------------------- 4. alojar imagen (URL pública)
def host_image(path: Path) -> str:
    host = os.environ.get("IMAGE_HOST", "github")
    if host == "cloudinary":
        cloud, key, secret = env("CLOUDINARY_CLOUD_NAME"), env("CLOUDINARY_API_KEY"), env("CLOUDINARY_API_SECRET")
        ts = str(int(time.time()))
        public_id = f"woodandstone/{path.stem}"
        sig = hashlib.sha1(f"public_id={public_id}&timestamp={ts}{secret}".encode()).hexdigest()
        with path.open("rb") as f:
            r = requests.post(
                f"https://api.cloudinary.com/v1_1/{cloud}/image/upload",
                data={"api_key": key, "timestamp": ts, "public_id": public_id, "signature": sig},
                files={"file": f},
                timeout=120,
            )
        r.raise_for_status()
        return r.json()["secure_url"]
    # github: se sube la imagen al propio repositorio (debe ser público) y se usa la URL raw
    repo, branch = env("GITHUB_REPOSITORY"), os.environ.get("GITHUB_REF_NAME", "main")
    rel = path.relative_to(ROOT).as_posix()
    git("add", rel)
    git("commit", "-m", f"Imagen {path.stem}")
    git("push")
    url = f"https://raw.githubusercontent.com/{repo}/{branch}/{rel}"
    for _ in range(12):  # espera a que la URL esté disponible
        if requests.head(url, timeout=20).status_code == 200:
            return url
        time.sleep(5)
    raise RuntimeError(f"La imagen no está accesible públicamente en {url} (¿repositorio privado?)")


def git(*args: str) -> None:
    subprocess.run(["git", *args], cwd=ROOT, check=True)


# ---------------------------------------------------------------- 5. publicar en Instagram
def ig_api() -> tuple[str, str, str, str]:
    """Devuelve (URL base, versión, id de usuario, token)."""
    ver = os.environ.get("IG_API_VERSION", "v27.0")
    token = env("IG_ACCESS_TOKEN")
    # Tokens de Instagram (empiezan por "IG") van a graph.instagram.com; los de Facebook/sistema a graph.facebook.com.
    default_host = "graph.instagram.com" if token.startswith("IG") else "graph.facebook.com"
    host = os.environ.get("IG_GRAPH_HOST") or default_host
    return f"https://{host}/{ver}", ver, env("IG_USER_ID"), token


def ig_wait_and_publish(container: str) -> str:
    base, _, user, token = ig_api()
    for _ in range(30):  # Meta recomienda consultar el estado hasta 5 min
        s = requests.get(f"{base}/{container}", params={"fields": "status_code,status", "access_token": token}, timeout=30).json()
        if s.get("status_code") == "FINISHED":
            break
        if s.get("status_code") in ("ERROR", "EXPIRED"):
            raise RuntimeError(f"El contenedor falló: {s}")
        time.sleep(10)

    r = requests.post(f"{base}/{user}/media_publish", data={"creation_id": container, "access_token": token}, timeout=60)
    if r.status_code >= 400:
        raise RuntimeError(f"No se pudo publicar: {r.text}")
    return r.json()["id"]


def ai_label_field(on: bool) -> dict:
    """Etiqueta "AI info" de Instagram: sin ella no recomienda a gente nueva el contenido realista de IA."""
    return {"is_ai_generated": "true"} if on else {}


def ig_publish(image_url: str, caption: str, alt_text: str, ai_label: bool = False) -> str:
    base, _, user, token = ig_api()
    payload = {"image_url": image_url, "caption": caption, "alt_text": alt_text, "access_token": token, **ai_label_field(ai_label)}
    r = requests.post(f"{base}/{user}/media", data=payload, timeout=60)
    if r.status_code >= 400 and "alt_text" in r.text:  # por si la versión de la API no acepta alt_text
        payload.pop("alt_text")
        r = requests.post(f"{base}/{user}/media", data=payload, timeout=60)
    if r.status_code >= 400:
        raise RuntimeError(f"Instagram rechazó el contenedor: {r.text}")
    return ig_wait_and_publish(r.json()["id"])


def ig_publish_reel(video: Path, caption: str, share_to_feed: bool, ai_label: bool = False) -> str:
    """Sube el vídeo directamente a Meta (subida "resumable", sin URL pública) y lo publica como reel."""
    base, ver, user, token = ig_api()
    r = requests.post(f"{base}/{user}/media", timeout=60, data={
        "media_type": "REELS", "upload_type": "resumable", "caption": caption,
        "share_to_feed": "true" if share_to_feed else "false", "access_token": token,
        **ai_label_field(ai_label)})
    if r.status_code >= 400:
        raise RuntimeError(f"Instagram rechazó el contenedor del reel: {r.text}")
    container = r.json()["id"]
    r = requests.post(
        f"https://rupload.facebook.com/ig-api-upload/{ver}/{container}",
        headers={"Authorization": f"OAuth {token}", "offset": "0", "file_size": str(video.stat().st_size)},
        data=video.read_bytes(), timeout=300)
    if r.status_code >= 400 or not r.json().get("success"):
        raise RuntimeError(f"Falló la subida del vídeo: {r.text}")
    return ig_wait_and_publish(container)


# ---------------------------------------------------------------- main
def should_post_now(history: list[dict], now: dt.datetime, start: str) -> bool:
    """GitHub retrasa horas los cron, así que hay varios al día: publica el primero que llegue desde `start` (UTC)."""
    hour, minute = map(int, start.split(":"))
    done_today = any(h["date"] == now.date().isoformat() for h in history)
    return not done_today and (now.hour, now.minute) >= (hour, minute)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", help="genera todo pero no publica")
    ap.add_argument("--place", default=os.environ.get("PLACE") or None, help="fuerza un lugar concreto (nombre exacto de places.yaml)")
    ap.add_argument("--scheduled", action="store_true", help="solo publica si ya es la hora y hoy no se ha publicado")
    args = ap.parse_args()

    cfg = yaml.safe_load((ROOT / "config.yaml").read_text())
    places = yaml.safe_load((ROOT / "places.yaml").read_text())["places"]
    history = load_history()

    if args.scheduled and not should_post_now(history, dt.datetime.now(dt.timezone.utc), cfg.get("post_after_utc", "17:30")):
        print("Aún no es la hora o ya se ha publicado hoy: nada que hacer.")
        return

    place = next((p for p in places if p["name"] == args.place), None) if args.place else None
    place = place or pick_place(places, history, cfg.get("avoid_repeat_days", 120))
    with_figure = random.random() < cfg.get("human_figure_ratio", 0.2)
    print(f"Lugar: {place['name']} | figura humana: {with_figure}")

    lifestyle = random.choice(cfg["lifestyle_elements"]) if cfg.get("lifestyle_elements") and random.random() < cfg.get("lifestyle_ratio", 0.8) else None
    print(f"Estilo de vida: {lifestyle}")
    for attempt in range(3):
        plan = plan_post(place, cfg, with_figure, lifestyle)
        try:
            original = generate_image(f"{plan['image_prompt']}\n\nStyle: {cfg['visual_style']}", cfg)
            break
        except ImageRejected as e:  # otro lugar antes que quedarse un día sin publicar
            print(e)
            if args.place or attempt == 2:
                raise
            place = pick_place([p for p in places if p["name"] != place["name"]], history, cfg.get("avoid_repeat_days", 120))
            print(f"Nuevo intento con: {place['name']}")
    caption = build_caption(plan, cfg)
    print("Texto del post:\n" + caption)

    slug = re.sub(r"[^a-z0-9]+", "-", place["name"].lower()).strip("-")[:50]
    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%d-%H%M")
    img_path = to_instagram_jpeg(original, POSTS_DIR / f"{stamp}-{slug}.jpg")
    (img_path.with_suffix(".json")).write_text(json.dumps({"place": place, "plan": plan, "caption": caption}, ensure_ascii=False, indent=2))
    print(f"Imagen: {img_path}")

    reel_cfg = cfg.get("reel") or {}
    reel_on = reel_cfg.get("enabled", False)
    reel_path = REELS_DIR / f"{img_path.stem}.mp4"

    if args.dry_run:
        if reel_on:
            print(f"Reel: {make_reel(original, reel_path, reel_cfg.get('seconds', 8))}")
        print("Modo prueba: no se publica.")
        return

    ai_label = bool(cfg.get("ai_label", False))
    url = host_image(img_path)
    media_id = ig_publish(url, caption, plan["alt_text"], ai_label)
    print(f"Publicado. media_id={media_id}")

    entry = {"date": dt.date.today().isoformat(), "place": place["name"], "category": place["category"],
                    "media_id": media_id, "image": img_path.name, "figure": with_figure}
    history.append(entry)
    save_history(history)  # antes del reel: si el reel falla, el post ya queda registrado

    if reel_on:
        make_reel(original, reel_path, reel_cfg.get("seconds", 8))
        entry["reel_id"] = ig_publish_reel(reel_path, caption, reel_cfg.get("share_to_feed", False), ai_label)
        print(f"Reel publicado. media_id={entry['reel_id']}")
        save_history(history)


if __name__ == "__main__":
    main()
