#!/usr/bin/env python3
"""Reconstruye work/covers/ (las portadas fuente en WebP) bajando covers.zip del release "catalogo".
Sirve si se pierde la carpeta o para armar el entorno en otra Mac.

  tools/covers_restore.py [--covers DIR]

Usa catalog/covers.lock.json del clon (qué ruta es qué hash) y baja covers.zip del release
"catalogo". No pisa portadas que ya existen con el mismo contenido.
"""
import argparse
import hashlib
import io
import json
import os
import urllib.request
import sys
import zipfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from paths import PKG, WORK  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pkg", default=PKG)
    ap.add_argument("--covers", default=os.path.join(WORK, "covers"))
    ap.add_argument("--repo", default="luzardothomas/jpuv-package")
    a = ap.parse_args()
    with open(os.path.join(a.pkg, "catalog", "covers.lock.json"), encoding="utf-8") as f:
        lock = json.load(f)

    blobs = {}
    z = lock.get("zip")
    if z:   # formato actual: un solo covers.zip en el release "catalogo"
        sources = [(f"https://github.com/{a.repo}/releases/download/catalogo/{z['file']}", z)]
    else:   # formato viejo: covers-NNNN.zip en releases cat-*
        sources = [(f"https://github.com/{a.repo}/releases/download/{p['tag']}/{p['file']}", p)
                   for _, p in sorted(lock["packs"].items(), key=lambda x: int(x[0]))]
    for url, p in sources:
        print(f"bajando {url.rsplit('/', 1)[1]} ({p['size'] / 1e6:.1f} MB)")
        data = urllib.request.urlopen(url, timeout=300).read()
        if hashlib.sha256(data).hexdigest() != p["sha256"]:
            raise SystemExit(f"sha256 distinto en {url}")
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            for name in zf.namelist():
                blobs[name[:-5]] = zf.read(name)

    written = 0
    for rel, h in lock["covers"].items():
        data = blobs.get(h)
        if data is None:
            print("FALTA en los packs:", rel, h)
            continue
        dst = os.path.join(a.covers, rel)
        if os.path.isfile(dst) and hashlib.sha256(open(dst, "rb").read()).hexdigest()[:20] == h:
            continue
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        with open(dst, "wb") as f:
            f.write(data)
        written += 1
    print(f"{written} portadas escritas en {a.covers}")


if __name__ == "__main__":
    main()
