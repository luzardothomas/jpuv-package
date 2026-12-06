#!/usr/bin/env python3
"""Edita el catálogo de jpuv-package (catalog/index.json) sin reformatearlo.

  index_tool.py check [--covers]      valida: JSON, ids/dirs/aliases duplicados y, con --covers, que cada
                                      título tenga su portada en work/covers/ (o en work/staging/, que se publica junto)
  index_tool.py apply cambios.json    aplica cambios declarativos (ver changes.example.json):
      {"upsert": [ {item completo o parcial con "dir"} ],     agrega, o actualiza los campos dados
       "add_aliases": {"<dir>": ["alias", ...]},
       "remove": ["<dir>", ...],
       "dedupe": true,                                          quita items repetidos idénticos
       "covers_remove": ["series/<dir>/cover.webp", ...]}       portadas a quitar (las mueve publish.sh)
  index_tool.py roundtrip             comprueba que leer+escribir no cambia el archivo
  index_tool.py summary [VIEJO.json]  resume en una línea qué cambió respecto de VIEJO (por defecto, el
                                      index.json del último commit): el mensaje de commit de publish.sh
"""
import json
import os
import sys
import unicodedata

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from paths import PKG, WORK  # noqa: E402

INDEX = os.environ.get("JPUV_INDEX") or os.path.join(PKG, "catalog", "index.json")
COVERS = os.path.join(WORK, "covers")


def dumps(v):
    return json.dumps(v, ensure_ascii=False, separators=(", ", ": "))


def fmt_item(it):
    lines = []
    for k, v in it.items():
        if isinstance(v, dict):
            inner = [f'        {json.dumps(sk, ensure_ascii=False)}: {dumps(sv)}' for sk, sv in v.items()]
            lines.append(f'      {json.dumps(k)}: {{\n' + ",\n".join(inner) + '\n      }' if inner else f'      {json.dumps(k)}: {{}}')
        else:
            lines.append(f'      {json.dumps(k)}: {dumps(v)}')
    return "    {\n" + ",\n".join(lines) + "\n    }"


def fmt(index):
    other = {k: v for k, v in index.items() if k != "items"}
    head = "".join(f'  {json.dumps(k)}: {dumps(v)},\n' for k, v in other.items())
    return "{\n" + head + '  "items": [\n' + ",\n".join(fmt_item(i) for i in index["items"]) + "\n  ]\n}\n"


def load():
    with open(INDEX, encoding="utf-8") as f:
        text = f.read()
    try:
        return json.loads(text)
    except json.JSONDecodeError as e:
        # Editado a mano: mostrar dónde está el error, no un traceback
        lines = text.splitlines()
        row = lambda n: f"  {n:>5} | {lines[n - 1]}"
        ctx = [row(n) for n in range(max(1, e.lineno - 2), e.lineno + 1)]
        ctx.append("  " + " " * 5 + "   " + " " * (e.colno - 1) + "^")
        ctx += [row(n) for n in range(e.lineno + 1, min(len(lines), e.lineno + 1) + 1)]
        sys.exit(f"index.json no es un JSON válido, línea {e.lineno}, columna {e.colno}: {e.msg}\n" + "\n".join(ctx))


def save(index):
    with open(INDEX, "w", encoding="utf-8") as f:
        f.write(fmt(index))


def norm(a):
    a = "".join(c for c in unicodedata.normalize("NFD", a) if unicodedata.category(c) != "Mn")
    return "_".join(a.strip().lower().replace("-", "_").split())


def check(covers=None):
    idx = load()
    errs, seen_dir, seen_alias = [], {}, {}
    for it in idx["items"]:
        for k in ("id", "dir", "type"):
            if not it.get(k):
                errs.append(f"item sin {k}: {it}")
        d = it.get("dir")
        if d in seen_dir:
            errs.append(f"dir duplicado: {d}")
        seen_dir[d] = it
        for a in (it.get("aliases") or []) + [it.get("id", "")]:
            n = norm(a)
            if n in seen_alias and seen_alias[n] != d:
                errs.append(f"alias '{a}' en {seen_alias[n]} y {d}")
            seen_alias[n] = d
    if covers is not None:
        for it in idx["items"]:
            if it["type"] == "movie":
                p = f"peliculas/{it['dir']}/cover.webp"
                if p not in covers:
                    errs.append(f"sin portada: {p}")
            else:
                root = f"series/{it['dir']}/cover.webp" in covers
                for s in range(1, len(it.get("seasonEpisodeCounts") or [1]) + 1):
                    p = f"series/{it['dir']}/s{s:02d}/cover.webp"
                    if not root and p not in covers:
                        errs.append(f"sin portada: {p}")
    return idx, errs


def apply(path):
    with open(path, encoding="utf-8") as f:
        ch = json.load(f)
    idx = load()
    if ch.get("dedupe"):
        seen, out = set(), []
        for i in idx["items"]:
            key = json.dumps(i, sort_keys=True, ensure_ascii=False)
            if key in seen:
                print("  = duplicado quitado:", i["dir"])
                continue
            seen.add(key)
            out.append(i)
        idx["items"] = out
    by_dir = {i["dir"]: i for i in idx["items"]}
    for d in ch.get("remove", []):
        idx["items"] = [i for i in idx["items"] if i["dir"] != d]
        by_dir.pop(d, None)
        print("  -", d)
    for it in ch.get("upsert", []):
        cur = by_dir.get(it["dir"])
        if cur:
            cur.update(it)
            print("  ~", it["dir"])
        else:
            base = {"type": it.get("type", "movie"), "id": it["id"], "dir": it["dir"], "aliases": []}
            base.update(it)
            idx["items"].append(base)
            by_dir[it["dir"]] = base
            print("  +", it["dir"])
    for d, aliases in ch.get("add_aliases", {}).items():
        cur = by_dir[d]
        have = {norm(a) for a in cur.get("aliases") or []}
        for a in aliases:
            if norm(a) not in have:
                cur.setdefault("aliases", []).append(a)
                have.add(norm(a))
        print("  a", d)
    # Ya no hacen falta: cada portada se identifica por el hash de su contenido (tools/package.py)
    for it in idx["items"]:
        it.pop("coverVersion", None)
        it.pop("coverFile", None)
    save(idx)


# Cómo se nombra en el resumen cada campo que cambió
FIELD_WORDS = {
    "episodeSkips": "skips", "episodeSkipDefault": "skips", "skipSeconds": "skips",
    "delaySkips": "delay", "delaySkipDefault": "delay", "delaySeconds": "delay",
    "aliases": "alias", "id": "título", "seasonEpisodeCounts": "temporadas", "type": "tipo",
}


def summary(old, new, max_len=100):
    """'Samurai Jack (skips); + Nueva Peli; - Otra' a partir de dos index.json."""
    a = {i["dir"]: i for i in old.get("items", [])}
    b = {i["dir"]: i for i in new.get("items", [])}
    parts = [f"+ {b[d]['id']}" for d in b if d not in a]
    parts += [f"- {a[d]['id']}" for d in a if d not in b]
    for d in b:
        if d in a and a[d] != b[d]:
            keys = [k for k in set(a[d]) | set(b[d]) if a[d].get(k) != b[d].get(k)]
            words = sorted({FIELD_WORDS.get(k, k) for k in keys})
            parts.append(f"{b[d]['id']} ({', '.join(words)})")
    out = ""
    for i, p in enumerate(parts):
        cand = p if not out else f"{out}; {p}"
        if len(cand) > max_len:
            return f"{out} y {len(parts) - i} más" if out else p
        out = cand
    return out


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "roundtrip":
        orig = open(INDEX, encoding="utf-8").read()
        out = fmt(json.loads(orig))
        print("idéntico" if out == orig else "DIFERENTE")
        if out != orig:
            import difflib
            sys.stdout.writelines(list(difflib.unified_diff(orig.splitlines(1), out.splitlines(1)))[:40])
    elif cmd == "check":
        covers = None
        if "--covers" in sys.argv:
            covers = set()
            for root, _, fs in os.walk(COVERS):
                covers.update(os.path.relpath(os.path.join(root, f), COVERS) for f in fs if f == "cover.webp")
            # Lo que está en staging se convierte y publica en el mismo publish
            st = os.path.join(WORK, "staging")
            for root, _, fs in os.walk(st):
                covers.update(os.path.join(os.path.relpath(root, st), "cover.webp") for f in fs
                              if f.startswith("cover") and f.lower().endswith((".jpg", ".jpeg", ".png", ".webp")))
        _, errs = check(covers)
        for e in errs:
            print("ERROR", e)
        print("OK" if not errs else f"{len(errs)} errores")
        sys.exit(1 if errs else 0)
    elif cmd == "summary":
        if len(sys.argv) > 2:
            old = json.load(open(sys.argv[2], encoding="utf-8"))
        else:
            import subprocess
            rel = os.path.relpath(INDEX, PKG)
            r = subprocess.run(["git", "-C", PKG, "show", f"HEAD:{rel}"], capture_output=True, text=True)
            old = json.loads(r.stdout) if r.returncode == 0 else {"items": []}
        print(summary(old, load()))
    elif cmd == "apply":
        apply(sys.argv[2])
    else:
        print(__doc__)
