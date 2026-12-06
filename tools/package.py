#!/usr/bin/env python3
"""Arma los paquetes de catálogo de JPUV que bajan las apps desde GitHub Releases.

  package.py validate
      Valida catalog/index.json y catalog/covers.lock.json. No necesita las portadas: lo usa la Action.

  package.py build --covers DIR --out DIR [--release catalogo|catalogo-beta] [--version YYYYMMDDHHMM]
                   [--compact] [--repo owner/name]
      Valida, calcula el hash de cada portada usada y arma en --out:
        catalog-<version>.json.gz  el catálogo completo, con cada portada referenciada como "<hash>.webp"
        covers-NNNN.zip            solo las portadas que no están en ningún pack ya publicado (si hay)
        manifest.json              lo primero que lee la app: versión, sha256 y URLs de todo lo anterior
      Además actualiza catalog/covers.lock.json, que registra qué portada está en qué pack.
      Con --compact arma un pack nuevo con TODAS las portadas en uso, que reemplaza a los anteriores.

Hay un solo release estable, "catalogo", que se pisa en cada publicación (y "catalogo-beta" para
probar). Los packs de portadas viven siempre en "catalogo", aunque se publique en beta.

Las portadas viven fuera del repo (en la Mac), con esta estructura, en WebP:
  peliculas/<dir>/cover.webp
  series/<dir>/cover.webp           portada única de la serie (si existe, gana)
  series/<dir>/sNN/cover.webp       una por temporada
  no_encontrada/cover.webp          la que se muestra cuando un video no está en el catálogo

Compatible con Python 3.9 (macOS) y sin dependencias externas.
"""
import argparse
import datetime
import gzip
import hashlib
import io
import json
import os
import re
import sys
import unicodedata
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
INDEX = os.path.join(ROOT, "catalog", "index.json")
LOCK = os.path.join(ROOT, "catalog", "covers.lock.json")
DEFAULT_REPO = "luzardothomas/jpuv-package"
STABLE_RELEASE = "catalogo"
BETA_RELEASE = "catalogo-beta"

FORMAT_VERSION = 1
# Versión mínima de la app (versionCode) que entiende este formato.
MIN_APP_VERSION_CODE = 9

ITEM_KEYS = {
    "id": str, "type": str, "dir": str, "aliases": list,
    "seasonEpisodeCounts": list, "episodeSkips": dict, "delaySkips": dict,
    "skipSeconds": int, "delaySeconds": int, "episodeSkipDefault": int, "delaySkipDefault": int,
}
DIR_RE = re.compile(r"^[a-z0-9][a-z0-9_-]*$")
# El repo es público: nada que parezca una IP, un share SMB o una ruta real de un disco.
SENSITIVE_RES = [
    (re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b"), "una IP"),
    (re.compile(r"smb://", re.I), "una URL smb://"),
    (re.compile(r"\\\\"), "una ruta de red \\\\"),
    (re.compile(r"/volumes/|/users/|/mnt/|/storage/", re.I), "una ruta de disco"),
    (re.compile(r"\b(password|passwd|contrase(ñ|n)a)\b", re.I), "una contraseña"),
]
NOT_FOUND_PATH = "no_encontrada/cover.webp"


def norm(a):
    """Igual que LocalCoverResolver.normalizeQuery en la app."""
    a = "".join(c for c in unicodedata.normalize("NFD", a) if unicodedata.category(c) != "Mn")
    a = re.sub(r"\s+", "_", a.strip().lower())
    a = re.sub(r"-+", "_", a)
    return re.sub(r"__+", "_", a)


def load_json(path, default=None):
    if not os.path.exists(path):
        return default
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def write_json(path, data):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1, sort_keys=True)
        f.write("\n")
    os.replace(tmp, path)


def empty_lock():
    return {"formatVersion": FORMAT_VERSION, "packs": {}, "covers": {}, "hashPack": {}}


# ─── Validación ──────────────────────────────────────────────────────────────

def validate_index(idx):
    errs = []
    if not isinstance(idx, dict) or not isinstance(idx.get("items"), list):
        return ["index.json tiene que ser {\"items\": [...]}"]
    extra = set(idx) - {"items"}
    if extra:
        errs.append(f"claves desconocidas en la raíz: {sorted(extra)}")
    seen_dir, seen_alias = {}, {}
    for n, it in enumerate(idx["items"]):
        where = f"items[{n}] ({it.get('dir', '?') if isinstance(it, dict) else '?'})"
        if not isinstance(it, dict):
            errs.append(f"{where}: no es un objeto")
            continue
        for k in ("id", "type", "dir"):
            if not it.get(k):
                errs.append(f"{where}: falta {k}")
        for k, v in it.items():
            t = ITEM_KEYS.get(k)
            if t is None:
                errs.append(f"{where}: clave desconocida '{k}'")
            elif not isinstance(v, t) or (t is int and isinstance(v, bool)):
                errs.append(f"{where}: '{k}' tiene que ser {t.__name__}")
        if it.get("type") not in ("movie", "series"):
            errs.append(f"{where}: type tiene que ser movie o series")
        d = it.get("dir") or ""
        if d and not DIR_RE.match(d):
            errs.append(f"{where}: dir inválido '{d}' (solo a-z, 0-9, _ y -)")
        if d in seen_dir:
            errs.append(f"dir duplicado: {d}")
        seen_dir[d] = True
        for a in (it.get("aliases") or []) + [it.get("id") or ""]:
            if not isinstance(a, str):
                errs.append(f"{where}: alias no es texto: {a!r}")
                continue
            na = norm(a)
            if na and na in seen_alias and seen_alias[na] != d:
                errs.append(f"alias '{a}' repetido en {seen_alias[na]} y {d}")
            seen_alias[na] = d
        counts = it.get("seasonEpisodeCounts")
        if counts is not None and not all(isinstance(c, int) and c > 0 for c in counts):
            errs.append(f"{where}: seasonEpisodeCounts tiene que ser una lista de enteros > 0")
        for k in ("episodeSkips", "delaySkips"):
            for s, eps in (it.get(k) or {}).items():
                if not s.isdigit() or not isinstance(eps, dict):
                    errs.append(f"{where}: {k}[{s}] inválido")
                    continue
                for e, secs in eps.items():
                    if not e.isdigit() or not isinstance(secs, int) or isinstance(secs, bool) or secs < 0:
                        errs.append(f"{where}: {k}[{s}][{e}] inválido")
        for v in json_strings(it):
            for rx, what in SENSITIVE_RES:
                if rx.search(v):
                    errs.append(f"{where}: '{v}' parece {what}; el repo es público")
    return errs


def json_strings(v):
    if isinstance(v, str):
        yield v
    elif isinstance(v, list):
        for x in v:
            yield from json_strings(x)
    elif isinstance(v, dict):
        for k, x in v.items():
            yield k
            yield from json_strings(x)


def cover_paths(it, available):
    """Portadas que usa un item. available(path) dice si existe. Devuelve (root, {season: path}, errores)."""
    d = it["dir"]
    if it["type"] == "movie":
        p = f"peliculas/{d}/cover.webp"
        return (p, {}, []) if available(p) else (None, {}, [f"falta la portada {p}"])
    root = f"series/{d}/cover.webp"
    if available(root):
        return root, {}, []
    seasons, errs = {}, []
    for s in range(1, len(it.get("seasonEpisodeCounts") or [1]) + 1):
        p = f"series/{d}/s{s:02d}/cover.webp"
        if available(p):
            seasons[s] = p
        else:
            errs.append(f"falta la portada {p} (o la única {root})")
    return None, seasons, errs


def validate_lock(idx, lock):
    """Sin las portadas a mano (Action): el lock tiene que cubrir todo lo que usa el index."""
    errs = []
    covers = lock.get("covers", {})
    for it in idx["items"]:
        _, _, e = cover_paths(it, lambda p: p in covers)
        errs += [f"{it['dir']}: {x} en covers.lock.json" for x in e]
    if NOT_FOUND_PATH not in covers:
        errs.append(f"falta {NOT_FOUND_PATH} en covers.lock.json")
    for p, h in covers.items():
        if str(lock.get("hashPack", {}).get(h)) not in lock.get("packs", {}):
            errs.append(f"{p}: su hash {h} no está en ningún pack publicado")
    return errs


# ─── Armado ──────────────────────────────────────────────────────────────────

def file_hash(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()[:20]


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def write_zip(path, files):
    """Zip determinístico (mismo contenido → mismos bytes), sin comprimir: WebP ya está comprimido."""
    with zipfile.ZipFile(path, "w", zipfile.ZIP_STORED) as z:
        for name in sorted(files):
            info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.external_attr = 0o644 << 16
            with open(files[name], "rb") as f:
                z.writestr(info, f.read())


def build(args):
    idx = load_json(INDEX)
    errs = validate_index(idx)
    covers_dir = os.path.abspath(args.covers)
    lock = load_json(LOCK, empty_lock())

    def available(p):
        return os.path.isfile(os.path.join(covers_dir, p))

    used = {}  # path -> hash
    items_out = []
    for it in idx.get("items", []):
        root, seasons, e = cover_paths(it, available)
        errs += [f"{it['dir']}: {x}" for x in e]
        out = {k: v for k, v in it.items()}
        for p in ([root] if root else []) + list(seasons.values()):
            used[p] = file_hash(os.path.join(covers_dir, p))
        if root:
            out["cover"] = used[root] + ".webp"
        if seasons:
            out["seasonCovers"] = {str(s): used[p] + ".webp" for s, p in seasons.items()}
        items_out.append(out)
    if not available(NOT_FOUND_PATH):
        errs.append(f"falta {NOT_FOUND_PATH}")
    else:
        used[NOT_FOUND_PATH] = file_hash(os.path.join(covers_dir, NOT_FOUND_PATH))
    if errs:
        for e in errs:
            print("ERROR", e, file=sys.stderr)
        sys.exit(f"{len(errs)} errores: no se arma nada")

    stamp = args.version or datetime.datetime.utcnow().strftime("%Y%m%d%H%M")
    if not re.fullmatch(r"\d{12}", stamp):
        sys.exit(f"versión inválida {stamp}: tiene que ser YYYYMMDDHHMM")
    version = int(stamp)
    if args.release not in (STABLE_RELEASE, BETA_RELEASE):
        sys.exit(f"release inválido {args.release}: {STABLE_RELEASE} o {BETA_RELEASE}")
    os.makedirs(args.out, exist_ok=True)
    base_url = f"https://github.com/{args.repo}/releases/download"

    # Portadas: qué hash ya está publicado en algún pack y cuáles van en el pack nuevo.
    hash_path = {}
    for p, h in sorted(used.items()):
        hash_path.setdefault(h, p)
    if args.compact:
        lock = empty_lock()
    new_hashes = sorted(h for h in hash_path if str(lock["hashPack"].get(h)) not in lock["packs"])
    new_pack = None
    if new_hashes:
        pack_id = max([int(k) for k in lock["packs"]] + [0]) + 1
        name = f"covers-{pack_id:04d}.zip"
        zpath = os.path.join(args.out, name)
        write_zip(zpath, {h + ".webp": os.path.join(covers_dir, hash_path[h]) for h in new_hashes})
        new_pack = {"tag": STABLE_RELEASE, "file": name, "sha256": sha256_file(zpath),
                    "size": os.path.getsize(zpath), "count": len(new_hashes)}
        lock["packs"][str(pack_id)] = new_pack
        for h in new_hashes:
            lock["hashPack"][h] = pack_id
    # Todos los packs viven en el release estable (los de releases viejos cat-* se vuelven a subir ahí)
    for p in lock["packs"].values():
        p["tag"] = STABLE_RELEASE
    lock["covers"] = dict(sorted(used.items()))
    lock["formatVersion"] = FORMAT_VERSION

    catalog = {
        "formatVersion": FORMAT_VERSION,
        "catalogVersion": version,
        "notFoundCover": used[NOT_FOUND_PATH] + ".webp",
        "items": items_out,
    }
    raw = json.dumps(catalog, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    # Nombre por versión: mientras se reemplazan los archivos del release, un manifest viejo nunca
    # apunta a un catálogo nuevo (la app lo rechazaría por sha256)
    cname = f"catalog-{version}.json.gz"
    cpath = os.path.join(args.out, cname)
    with open(cpath, "wb") as f:
        with gzip.GzipFile(filename="", mode="wb", fileobj=f, mtime=0, compresslevel=9) as gz:
            gz.write(raw)

    needed = sorted({int(lock["hashPack"][h]) for h in hash_path})
    manifest = {
        "formatVersion": FORMAT_VERSION,
        "catalogVersion": version,
        "minAppVersionCode": MIN_APP_VERSION_CODE,
        "createdAt": datetime.datetime.utcnow().replace(microsecond=0).isoformat() + "Z",
        "catalog": {
            "url": f"{base_url}/{args.release}/{cname}",
            "sha256": sha256_file(cpath),
            "size": os.path.getsize(cpath),
            "items": len(items_out),
        },
        "coverPacks": [
            {"id": pid, "url": f"{base_url}/{lock['packs'][str(pid)]['tag']}/{lock['packs'][str(pid)]['file']}",
             "sha256": lock["packs"][str(pid)]["sha256"], "size": lock["packs"][str(pid)]["size"],
             "count": lock["packs"][str(pid)]["count"]}
            for pid in needed
        ],
        "coverCount": len(hash_path),
    }
    with open(os.path.join(args.out, "manifest.json"), "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=1)
        f.write("\n")
    if not args.dry_run:
        write_json(LOCK, lock)

    print(f"{args.release} v{version}: {len(items_out)} títulos, {len(hash_path)} portadas en {len(needed)} pack(s)")
    print(f"  {cname}  {os.path.getsize(cpath) / 1e3:.1f} KB")
    if new_pack:
        print(f"  {new_pack['file']}  {new_pack['count']} portadas nuevas, {new_pack['size'] / 1e6:.2f} MB")
    else:
        print("  sin portadas nuevas")
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd")
    sub.add_parser("validate")
    b = sub.add_parser("build")
    b.add_argument("--covers", required=True)
    b.add_argument("--out", required=True)
    b.add_argument("--release", default=STABLE_RELEASE, help=f"{STABLE_RELEASE} o {BETA_RELEASE}")
    b.add_argument("--version", help="YYYYMMDDHHMM (por defecto, ahora en UTC)")
    b.add_argument("--repo", default=DEFAULT_REPO)
    b.add_argument("--compact", action="store_true")
    b.add_argument("--dry-run", action="store_true", help="no escribe covers.lock.json")
    args = ap.parse_args()
    if args.cmd == "validate":
        idx = load_json(INDEX)
        errs = validate_index(idx)
        lock = load_json(LOCK)
        if lock is None:
            errs.append("falta catalog/covers.lock.json (se crea con el primer build)")
        elif not errs:
            errs += validate_lock(idx, lock)
        for e in errs:
            print("ERROR", e)
        print("OK" if not errs else f"{len(errs)} errores")
        return 1 if errs else 0
    if args.cmd == "build":
        return build(args)
    ap.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())
