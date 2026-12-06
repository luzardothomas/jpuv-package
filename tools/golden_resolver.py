#!/usr/bin/env python3
"""Genera el fixture del test de regresión del resolver de la app (CatalogResolverTest).

  golden_resolver.py --index VIEJO_index.json --series-map sm.json --lock covers.lock.json --out golden.json

Usa jpuv_parse.Resolver (port exacto del LocalCoverResolver de antes, con la API y R2) para calcular,
para miles de consultas armadas con los alias reales, qué devolvía la app vieja: tipo, título, dir,
temporada, episodio, skips. La portada se traduce a lo que la app nueva tiene que mostrar: el
"<hash>.webp" de esa misma imagen según covers.lock.json (o la de "no encontrada" si la ruta vieja
apuntaba a una portada que no existía).
Los skips siguen la semántica de Kotlin (?:), no la del `or` de Python: un 0 explícito es 0.
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import jpuv_parse as jp  # noqa: E402


def kskip(item, typ, season, episode, field_map, field_default, field_movie):
    if typ == "series":
        v = ((item.get(field_map) or {}).get(str(season)) or {}).get(str(episode))
        if v is None:
            v = item.get(field_default)
        return 0 if v is None else v
    v = item.get(field_movie)
    return 0 if v is None else v


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--index", required=True)
    ap.add_argument("--series-map", required=True)
    ap.add_argument("--lock", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    index = json.load(open(a.index, encoding="utf-8"))
    res = jp.Resolver(index, json.load(open(a.series_map)))
    covers = json.load(open(a.lock))["covers"]
    not_found = covers["no_encontrada/cover.webp"] + ".webp"
    by_dir = {i["dir"]: i for i in index["items"]}

    queries = ["zzz titulo que no existe", "pelicula_desconocida_2099", ""]
    for it in index["items"]:
        names = (it.get("aliases") or []) + [it["id"]]
        for n in names:
            queries += [n, n + ".mkv", n.upper()]
            if it["type"] == "series":
                counts = it.get("seasonEpisodeCounts") or [1]
                queries += [f"{n} s01e02", f"{n} 1x03", f"{n} 5", f"{n}_ep12", f"{n} s{len(counts) + 2:02d}e01"]
                for s, c in enumerate(counts, 1):
                    queries += [f"{n} s{s:02d}e{c:02d}", f"{n} t{s}_e1"]
            else:
                queries += [f"{n} 1080p", f"{n}-extended"]

    cases, seen = [], set()
    for q in queries:
        if q in seen or not q:
            continue
        seen.add(q)
        r = res.resolve(q)
        if r["type"] is None:
            cases.append({"q": q, "type": None, "cover": not_found})
            continue
        item = by_dir[r["dir"]]
        webp = os.path.join(os.path.dirname(r["path"]), "cover.webp")
        cover = covers[webp] + ".webp" if webp in covers else not_found
        cases.append({
            "q": q, "type": r["type"], "id": r["id"], "dir": r["dir"],
            "season": r["season"], "episode": r["episode"],
            "skip": kskip(item, r["type"], r["season"], r["episode"], "episodeSkips", "episodeSkipDefault", "skipSeconds"),
            "delay": kskip(item, r["type"], r["season"], r["episode"], "delaySkips", "delaySkipDefault", "delaySeconds"),
            "cover": cover,
        })
    with open(a.out, "w", encoding="utf-8") as f:
        json.dump(cases, f, ensure_ascii=False)
    print(f"{len(cases)} casos -> {a.out}")


if __name__ == "__main__":
    main()
