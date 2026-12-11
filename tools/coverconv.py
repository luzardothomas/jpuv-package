"""Conversión de portadas al formato de los paquetes de jpuv-package: WebP 400x600, calidad 75.

Las portadas solo se muestran en tarjetas, así que 400x600 sobra; así la base completa pesa ~40 MB.
"""
import io
import os

from PIL import Image

SIZE = (400, 600)
QUALITY = 75


def to_webp_bytes(src):
    im = Image.open(src)
    im = im.convert("RGB")
    if im.size != SIZE:
        w, h = im.size
        tw, th = SIZE
        if w / h > tw / th:
            nw = int(round(h * tw / th))
            im = im.crop(((w - nw) // 2, 0, (w - nw) // 2 + nw, h))
        elif w / h < tw / th:
            nh = int(round(w * th / tw))
            im = im.crop((0, (h - nh) // 2, w, (h - nh) // 2 + nh))
        im = im.resize(SIZE, Image.LANCZOS)
    buf = io.BytesIO()
    im.save(buf, "WEBP", quality=QUALITY, method=6)
    return buf.getvalue()


def to_webp(src, dst):
    """Convierte src (jpg/png/webp) a dst .webp. Escritura atómica."""
    data = to_webp_bytes(src)
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    tmp = dst + ".tmp"
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, dst)
    return len(data)


def webp_path(rel):
    """peliculas/x/cover.jpg (o cover_v2.jpg) -> peliculas/x/cover.webp"""
    d = os.path.dirname(rel)
    return os.path.join(d, "cover.webp")
