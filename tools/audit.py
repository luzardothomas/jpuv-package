#!/usr/bin/env python3
"""Audita cómo ve la app cada video de los shares SMB.

Uso: audit.py [--index index.json] [--covers DIR] [--out audit.json] SHARE=lista.txt ...
  lista.txt: rutas relativas al share (una por línea). tools/audit_nas.sh arma las listas y lo corre.
  --index   por defecto catalog/index.json de este repo
  --covers  por defecto work/covers/ (portadas fuente en WebP); de ahí sale también qué serie tiene portada única
  (Modo viejo, con la API y R2: --series-map map.json --r2 r2_files.txt)
Escribe audit.json y muestra los problemas: portada no encontrada / inexistente,
episodios sin número, series sin grupo.
"""
import argparse, collections, json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import jpuv_parse as jp
from paths import PKG, WORK

ap = argparse.ArgumentParser()
ap.add_argument("--index", default=os.path.join(PKG, "catalog", "index.json"))
ap.add_argument("--covers", default=os.path.join(WORK, "covers"))
ap.add_argument("--series-map", help="(viejo) get_series_map de la API")
ap.add_argument("--r2", help="(viejo) listado 'rclone lsf -R --files-only' del bucket")
ap.add_argument("--out", default=os.path.join(WORK, "audit.json"))
ap.add_argument("lists", nargs="+")
a = ap.parse_args()

index = jp.load_index(a.index)
if a.series_map:
    series_map = json.load(open(a.series_map))
    r2 = set(open(a.r2).read().split("\n")) if a.r2 else None
else:
    # Mismo criterio que tools/package.py: una serie con series/<dir>/cover.webp usa esa portada única
    series_map = {it["dir"]: os.path.isfile(os.path.join(a.covers, "series", it["dir"], "cover.webp"))
                  for it in index.get("items", []) if it.get("type") == "series"}
    r2 = None
res = jp.Resolver(index, series_map)


def cover_missing(path):
    if a.series_map:
        return r2 is not None and path not in r2
    return not os.path.isfile(os.path.join(a.covers, os.path.dirname(path), "cover.webp"))
rows = []
for spec in a.lists:
    share, lst = spec.split("=", 1)
    for line in open(lst, encoding="utf-8"):
        p = line.rstrip("\n")
        if not p:
            continue
        d = jp.describe(p, share, res)
        d["share"] = share
        probs = []
        c = d["cover"]
        if c.get("type") is None:
            probs.append("SIN_INDEX")
        elif cover_missing(c["path"]):
            probs.append("SIN_PORTADA:" + c["path"])
        if d["is_series"] and "Cap " not in d["title"]:
            probs.append("EPISODIO_SIN_NUMERO")
        if d["is_series"] and c.get("type") == "movie":
            probs.append("SERIE_RESUELTA_COMO_PELICULA")
        if not d["is_series"] and c.get("type") == "series":
            probs.append("PELICULA_RESUELTA_COMO_SERIE")
        d["problems"] = probs
        del d["cover"]["url"]
        rows.append(d)

# Episodios repetidos dentro de un mismo grupo (dos archivos con el mismo "T01 Cap 05")
by = collections.defaultdict(list)
for d in rows:
    if d["is_series"]:
        by[(d["share"], d["group"], d["title"])].append(d)
for k, v in by.items():
    if len(v) > 1:
        for d in v:
            d["problems"].append("TITULO_DUPLICADO")

json.dump(rows, open(a.out, "w"), ensure_ascii=False, indent=1)
cnt = collections.Counter(p.split(":")[0] for d in rows for p in d["problems"])
print(f"{len(rows)} videos, {sum(1 for d in rows if d['problems'])} con problemas: {dict(cnt)}")
