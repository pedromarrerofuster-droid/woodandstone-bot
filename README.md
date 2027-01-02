# @woodandstoneworld: publicación automática

Cada día, sin intervención:

1. Elige un **lugar o edificio real** de `places.yaml` (sin repetir en 120 días y variando la categoría).
2. **Claude** escribe el prompt de la imagen, el texto del post (español + inglés), el texto alternativo y los hashtags.
3. **OpenAI (gpt-image)** genera la imagen. Si el post lleva figura humana (20 % de las veces), es una persona **totalmente ficticia**, tratada de forma artística: silueta, de espaldas, a contraluz.
4. La imagen se recorta a **1080×1350 (4:5)** en JPEG, que es el único formato que acepta la API.
5. Se aloja en una URL pública y se publica con la **API oficial de Instagram** (`/media` y luego `/media_publish`).
6. La misma imagen se publica también como **reel** vertical (1080×1920, 8 s, sin música) con un movimiento de cámara lento. Se ajusta o se desactiva en `config.yaml` (`reel`). Si el reel falla, la foto ya está publicada y la ejecución sale en rojo en Actions.
7. Se guarda en `data/history.json` y en `posts/`.

Todo se ejecuta gratis en **GitHub Actions**, una vez al día a partir de las 17:30 UTC (`post_after_utc` en `config.yaml`).

> **Por qué la API oficial y no un bot con tu contraseña:** la automatización por usuario y contraseña va contra las condiciones de Instagram y suele acabar en bloqueos o en la suspensión de la cuenta. La API oficial es gratuita, estable y permite hasta 100 publicaciones al día.

> **Aviso de IA:** Meta exige etiquetar el contenido realista creado con IA. Cada post incluye al final *"Imagen generada con IA, inspirada en un lugar real"* y el hashtag #aiart. Puedes cambiar el texto en `config.yaml` (`ai_disclosure`), pero no lo quites.

---

## Lo que tienes que configurar tú (una sola vez, unos 30-45 min)

### 1. Cuenta de Instagram profesional
En la app: **Configuración → Tipo de cuenta y herramientas → Cambiar a cuenta profesional** → elige **Creador** o **Empresa**. Con el método de "Instagram Login" no necesitas página de Facebook.

### 2. App de Meta y token de Instagram (hecho el 07/12/2026)
Las apps nuevas de Meta usan el "inicio de sesión unificado". Pasos que se siguieron:
1. En developers.facebook.com se creó la app **woodandstone-bot** con el caso de uso *Administrar mensajes y contenido en Instagram*.
2. Se creó el portfolio comercial **Wood and Stone World** y se conectó a la app.
3. En *Roles de la app* se invitó a @woodandstoneworld como **Evaluador de Instagram** y se aceptó en instagram.com/accounts/manage_access/.
4. En Meta Business Suite → *Cuentas de Instagram* se añadió @woodandstoneworld al portfolio.
5. En la app → *API setup with Unified login* se creó la configuración por defecto y en *2. Generar tokens de acceso* se pulsó **Generar token**.
- ID de Instagram: `17841469867161812` (variable `IG_USER_ID`).
- El código detecta el tipo de token: si empieza por `IG` usa graph.instagram.com (y el flujo semanal lo renueva); si no, usa graph.facebook.com (no caduca).

### 3. Claves de las IA
- **Anthropic (textos):** <https://console.anthropic.com> → API Keys → crear clave. Coste aproximado: céntimos al mes.
- **OpenAI (imágenes):** <https://platform.openai.com/api-keys> → crear clave y añadir saldo. Coste aproximado: entre 0,05 y 0,25 $ por imagen según la calidad, unos 2-8 $ al mes con un post diario.

### 4. Repositorio en GitHub
1. Crea un repositorio nuevo, por ejemplo `woodandstone-bot`, y sube el contenido de esta carpeta.
   - **Público** si quieres el alojamiento de imágenes gratuito por defecto (la imagen se sirve desde el propio repo). Las claves siguen protegidas como *Secrets*.
   - **Privado** si prefieres que no se vea. En ese caso crea una cuenta gratuita en [Cloudinary](https://cloudinary.com) y en *Settings → Variables* añade `IMAGE_HOST = cloudinary`.
2. En **Settings → Secrets and variables → Actions → New repository secret** añade:

| Secreto | Valor |
|---|---|
| `ANTHROPIC_API_KEY` | clave de Anthropic |
| `OPENAI_API_KEY` | clave de OpenAI |
| `IG_ACCESS_TOKEN` | token de Instagram (paso 2) |
| `IG_USER_ID` | (variable, no secreto) `17841469867161812` |
| `GH_SECRETS_PAT` | solo si tu token de Instagram empieza por `IG`: token de GitHub *fine-grained* con permiso **Secrets: Read and write** sobre este repo |
| `CLOUDINARY_CLOUD_NAME`, `CLOUDINARY_API_KEY`, `CLOUDINARY_API_SECRET` | solo si usas Cloudinary |

### 5. Primera prueba
**Actions → Publicar en Instagram → Run workflow** con *Solo generar* marcado. Descarga la imagen del artefacto `post` y revisa el texto en el registro. Si te gusta, lánzalo con la casilla desmarcada para publicar de verdad. A partir de ahí se publica solo cada día.

---

## Personalizar

| Quiero… | Dónde |
|---|---|
| Cambiar la hora | `config.yaml`, `post_after_utc` (en UTC). Si la pones después de las 21:00 o antes de las 13:30, ajusta también los avisos `cron` de `.github/workflows/post.yml`. |
| Añadir o quitar lugares | `places.yaml` |
| Cambiar el estilo visual, el idioma, los hashtags o el % de figuras humanas | `config.yaml` |
| Cambiar de modelo de IA | `config.yaml` (`text_model`, `image_model`) |
| Probar en local | `pip install -r requirements.txt`, exporta las variables y ejecuta `python src/post.py --dry-run` |

## Límites y buenas prácticas
- Instagram admite hasta 100 posts al día por API. Para crecer, lo ideal es 1 al día, o como mucho 2.
- Los edificios con derechos de autor sobre su diseño o iluminación (por ejemplo, la Torre Eiffel de noche) son un caso dudoso para uso comercial. Para una cuenta editorial suele bastar con no venderlos como producto.
- Revisa la cuenta de vez en cuando: la IA puede equivocarse en algún detalle arquitectónico.
