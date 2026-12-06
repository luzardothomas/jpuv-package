#!/usr/bin/env python3
"""Descarga portadas a work/staging/ (misma estructura que work/covers/), recortadas a 500x750.

  covers.py tvmaze SHOW_ID series/<dir> [--seasons 1-6] [--root]
      Portada por temporada (sNN/cover.jpg) desde TVmaze; si una temporada no tiene imagen usa la
      del show. --root además guarda series/<dir>/cover.jpg (portada única para toda la serie).
  covers.py jikan ANIME_ID DEST [--pick N]       DEST = series/<dir>/s03 o peliculas/<dir>
  covers.py ddg "consulta" DEST [--pick N]       primera imagen vertical de DuckDuckGo
  covers.py url URL DEST
  covers.py sheet                                arma work/staging/_sheet.jpg para revisar todo a ojo

Todo queda en work/staging/<DEST>/cover.jpg. publish.sh las pasa a work/covers/ en WebP y las publica.
"""
import io
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request

from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from paths import WORK  # noqa: E402

STAGING = os.path.join(WORK, "staging")
UA = {"User-Agent": "Mozilla/5.0 (Macintosh) catalog-sync"}
W, H = 500, 750


def get(url, headers=None, tries=3):
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={**UA, **(headers or {})})
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.read()
        except Exception as e:  # noqa: BLE001
            if i == tries - 1:
                raise
            time.sleep(1.5 * (i + 1))


def save_cover(data, dest):
    im = Image.open(io.BytesIO(data)).convert("RGB")
    # Recorte centrado a 2:3 y escalado a 500x750 (formato del resto del bucket)
    w, h = im.size
    if w / h > W / H:
        nw = int(h * W / H)
        im = im.crop(((w - nw) // 2, 0, (w - nw) // 2 + nw, h))
    else:
        nh = int(w * H / W)
        im = im.crop((0, (h - nh) // 2, w, (h - nh) // 2 + nh))
    im = im.resize((W, H), Image.LANCZOS)
    path = os.path.join(STAGING, dest.strip("/"), "cover.jpg")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    im.save(path, "JPEG", quality=88)
    print("  ->", os.path.relpath(path, WORK))


def parse_range(s):
    out = []
    for part in s.split(","):
        a, _, b = part.partition("-")
        out += list(range(int(a), int(b or a) + 1))
    return out


def tvmaze(show_id, dest, seasons=None, root=False):
    show = json.loads(get(f"https://api.tvmaze.com/shows/{show_id}"))
    show_img = (show.get("image") or {}).get("original")
    print(f"{show['name']} ({show.get('premiered')})")
    if root and show_img:
        save_cover(get(show_img), dest)
    ss = json.loads(get(f"https://api.tvmaze.com/shows/{show_id}/seasons"))
    by_num = {s["number"]: (s.get("image") or {}).get("original") for s in ss}
    for n in seasons or sorted(by_num):
        img = by_num.get(n) or show_img
        if not img:
            print(f"  s{n:02d}: sin imagen")
            continue
        print(f"  s{n:02d}: {'temporada' if by_num.get(n) else 'show'}")
        save_cover(get(img), f"{dest}/s{n:02d}")


def jikan(anime_id, dest, pick=0):
    data = json.loads(get(f"https://api.jikan.moe/v4/anime/{anime_id}/pictures"))["data"]
    url = data[min(pick, len(data) - 1)]["jpg"].get("large_image_url") or data[pick]["jpg"]["image_url"]
    print(f"jikan {anime_id} #{pick} de {len(data)}")
    save_cover(get(url), dest)


def ddg(query, dest, pick=0):
    html = get("https://duckduckgo.com/?q=" + urllib.parse.quote(query) + "&iax=images&ia=images").decode("utf-8", "replace")
    m = re.search(r"vqd=['\"]?([\d-]+)", html)
    if not m:
        raise SystemExit("DDG: sin vqd")
    url = f"https://duckduckgo.com/i.js?l=us-en&o=json&q={urllib.parse.quote(query)}&vqd={m.group(1)}&f=,,,,,&p=1"
    res = json.loads(get(url, {"Referer": "https://duckduckgo.com/"})).get("results", [])
    # Solo imágenes verticales tipo póster
    res = [r for r in res if r.get("height") and r.get("width") and 1.3 <= r["height"] / r["width"] <= 1.6]
    print(f"ddg '{query}': {len(res)} candidatas verticales")
    for r in res[pick:pick + 5]:
        try:
            save_cover(get(r["image"]), dest)
            print("    ", r["image"][:110])
            return
        except Exception as e:  # noqa: BLE001
            print("    falló", r["image"][:80], e)
    raise SystemExit("DDG: ninguna imagen sirvió")


def sheet():
    files = []
    for root, _, fs in os.walk(STAGING):
        files += [os.path.join(root, f) for f in fs if f == "cover.jpg"]
    files.sort()
    if not files:
        print("staging vacío")
        return
    cols, tw, th = 8, 150, 225
    rows = (len(files) + cols - 1) // cols
    from PIL import ImageDraw
    sheet_im = Image.new("RGB", (cols * tw, rows * (th + 28)), "white")
    d = ImageDraw.Draw(sheet_im)
    for i, f in enumerate(files):
        x, y = (i % cols) * tw, (i // cols) * (th + 28)
        sheet_im.paste(Image.open(f).resize((tw, th)), (x, y))
        label = os.path.relpath(os.path.dirname(f), STAGING).replace("peliculas/", "").replace("series/", "")
        d.text((x + 2, y + th + 2), label[:24], fill="black")
        d.text((x + 2, y + th + 14), label[24:48], fill="black")
    out = os.path.join(STAGING, "_sheet.jpg")
    sheet_im.save(out, quality=80)
    print(out, len(files), "portadas")


if __name__ == "__main__":
    a = sys.argv[1:]
    if not a:
        raise SystemExit(__doc__)
    opt = lambda k, d=None: a[a.index(k) + 1] if k in a else d  # noqa: E731
    cmd = a[0]
    if cmd == "tvmaze":
        tvmaze(int(a[1]), a[2], parse_range(opt("--seasons")) if opt("--seasons") else None, "--root" in a)
    elif cmd == "jikan":
        jikan(int(a[1]), a[2], int(opt("--pick", 0)))
    elif cmd == "ddg":
        ddg(a[1], a[2], int(opt("--pick", 0)))
    elif cmd == "url":
        save_cover(get(a[1]), a[2])
    elif cmd == "sheet":
        sheet()
    else:
        raise SystemExit(__doc__)
