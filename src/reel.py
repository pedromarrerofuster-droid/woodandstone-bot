"""Convierte la imagen del día en un reel vertical 9:16: un movimiento de cámara lento y suave sobre la foto.

Uso para probar sin publicar:
    python src/reel.py imagen.jpg salida.mp4 [zoom_in|zoom_out|pan_right|pan_left]
"""
from __future__ import annotations

import random
import subprocess
import sys
from pathlib import Path

import imageio_ffmpeg
from PIL import Image

W, H, FPS = 1080, 1920, 30
MOVES = ("zoom_in", "zoom_out", "pan_right", "pan_left")
ZOOM = 1.14  # acercamiento máximo; más alto se vería borroso


def crop_box(size: tuple[int, int], move: str, t: float) -> tuple[float, float, float, float]:
    """Recorte 9:16 (con decimales, para que no haya saltos) en el instante t, de 0 a 1."""
    w, h = size
    full_w, full_h = (h * W / H, h) if w / h > W / H else (w, w * H / W)
    e = t * t * (3 - 2 * t)  # arranque y frenada suaves
    pos = 0.5
    if move == "zoom_in":
        zoom = 1 + (ZOOM - 1) * e
    elif move == "zoom_out":
        zoom = ZOOM - (ZOOM - 1) * e
    elif move in ("pan_right", "pan_left"):
        zoom = 1.04
        pos = e if move == "pan_right" else 1 - e
    else:
        raise ValueError(f"Movimiento desconocido: {move}")
    cw, ch = full_w / zoom, full_h / zoom
    x, y = (w - cw) * pos, (h - ch) / 2
    return x, y, min(x + cw, w), min(y + ch, h)


def make_reel(img: Image.Image, path: Path, seconds: float = 8, move: str | None = None) -> Path:
    img = img.convert("RGB")
    move = move or random.choice(MOVES)
    path.parent.mkdir(parents=True, exist_ok=True)
    frames = round(seconds * FPS)
    # H.264 4:2:0, moov al principio y sin edit lists: lo que pide Instagram para los reels
    cmd = [imageio_ffmpeg.get_ffmpeg_exe(), "-y", "-loglevel", "error",
           "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
           "-vf", "scale=out_color_matrix=bt709:out_range=tv,format=yuv420p",
           "-c:v", "libx264", "-preset", "medium", "-crf", "17", "-maxrate", "20M", "-bufsize", "40M",
           "-bf", "0", "-g", str(FPS * 2), "-flags", "+cgop",
           "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
           "-movflags", "+faststart", "-use_editlist", "0", str(path)]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    try:
        for i in range(frames):
            box = crop_box(img.size, move, i / (frames - 1))
            proc.stdin.write(img.resize((W, H), Image.BICUBIC, box=box).tobytes())
        proc.stdin.close()
    except BrokenPipeError:
        pass  # ffmpeg ha fallado: el código de salida lo dice abajo
    if proc.wait() != 0:
        raise RuntimeError(f"ffmpeg no pudo crear el reel (código {proc.returncode})")
    return path


if __name__ == "__main__":
    make_reel(Image.open(sys.argv[1]), Path(sys.argv[2]), move=sys.argv[3] if len(sys.argv) > 3 else None)
