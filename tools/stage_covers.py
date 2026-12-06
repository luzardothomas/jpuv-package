#!/usr/bin/env python3
"""Pasa las portadas de work/staging/ (las que baja covers.py) a work/covers/ en WebP, que es la
fuente de covers.zip. Lo llama publish.sh.

  stage_covers.py --covers DIR [--changes cambios.json] [--keep-staging]

- "covers_remove" del archivo de cambios: mueve esas portadas a work/covers_backup/<fecha>/ (por ejemplo
  series/<dir>/cover.webp para pasar una serie a una portada por temporada). Acepta también las
  rutas viejas "r2_remove" (.jpg): se traducen a la .webp equivalente.
- Cada carpeta de staging con una imagen cover*.jpg/png/webp pasa a covers/<carpeta>/cover.webp. Si
  hay varias (cover.jpg y cover_v2.jpg), gana la más nueva. La que se reemplaza va al backup.
- Al final mueve staging/ a work/staging_publicado/<fecha>/ (salvo --keep-staging, para el dry-run).
"""
import argparse
import datetime
import json
import os
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import coverconv  # noqa: E402
from paths import WORK  # noqa: E402

IMG_EXT = (".jpg", ".jpeg", ".png", ".webp")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--covers", required=True)
    ap.add_argument("--staging", default=os.path.join(WORK, "staging"))
    ap.add_argument("--changes")
    ap.add_argument("--keep-staging", action="store_true")
    a = ap.parse_args()
    stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    # En el dry-run (--keep-staging, sobre una copia de covers/) el backup va junto a esa copia
    backup_root = os.path.dirname(os.path.abspath(a.covers)) if a.keep_staging else WORK
    backup = os.path.join(backup_root, "covers_backup", stamp)

    def back_up(rel):
        src = os.path.join(a.covers, rel)
        if os.path.isfile(src):
            dst = os.path.join(backup, rel)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.move(src, dst)
            return True
        return False

    if a.changes:
        with open(a.changes, encoding="utf-8") as f:
            ch = json.load(f)
        for p in ch.get("covers_remove", []) + ch.get("r2_remove", []):
            rel = coverconv.webp_path(p)
            print(("  - " if back_up(rel) else "  (no existe) ") + rel)

    n = 0
    if os.path.isdir(a.staging):
        for root, dirs, files in os.walk(a.staging):
            dirs[:] = [d for d in dirs if not d.startswith("_")]
            imgs = [f for f in files if f.startswith("cover") and f.lower().endswith(IMG_EXT)]
            if not imgs:
                continue
            src = max((os.path.join(root, f) for f in imgs), key=os.path.getmtime)
            rel = os.path.join(os.path.relpath(root, a.staging), "cover.webp")
            replaced = back_up(rel)
            size = coverconv.to_webp(src, os.path.join(a.covers, rel))
            print(f"  {'~' if replaced else '+'} {rel}  ({size / 1e3:.0f} KB)")
            n += 1
        if not a.keep_staging and n:
            dest = os.path.join(WORK, "staging_publicado", stamp)
            os.makedirs(dest, exist_ok=True)
            for e in os.listdir(a.staging):
                shutil.move(os.path.join(a.staging, e), os.path.join(dest, e))
            os.rmdir(a.staging)
    print(f"{n} portada(s) de staging" if n else "(staging vacío)")
    if os.path.isdir(backup):
        print(f"reemplazadas/quitadas guardadas en {backup if a.keep_staging else os.path.relpath(backup, WORK)}")


if __name__ == "__main__":
    main()
