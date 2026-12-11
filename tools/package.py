#!/usr/bin/env python3
"""Arma los paquetes de catálogo de JPUV que bajan las apps desde GitHub Releases.

  package.py validate
      Valida catalog/index.json y catalog/covers.lock.json. No necesita las portadas: lo usa la Action.

  package.py build --covers DIR --out DIR [--version YYYYMMDDHHMM]
                   [--repo owner/name]
      Valida, calcula el hash de cada portada usada y arma en --out:
        catalog-<version>-<sha>.json.gz  el catálogo completo, con cada portada referenciada como "<hash>.webp"
        covers.zip                 TODAS las portadas en uso, como "<hash>.webp" (sin comprimir)
        manifest.json              lo primero que lee la app: versión, sha256 y URLs de todo lo anterior
      Además actualiza catalog/covers.lock.json (qué ruta es qué hash, y el sha256 de covers.zip).

  package.py build --from-lock --out DIR [--version ...]
      Lo mismo sin los archivos de portada: toma los hashes de covers.lock.json y reutiliza el
      covers.zip ya publicado. Sirve para cambios de skips, alias, títulos... (lo usa la Action
      publish.yml). Si index.json usa una portada que no está publicada, falla: eso se publica desde
      la Mac con publish.sh.

Hay un solo release, "catalogo", que se pisa en cada publicación, con un solo covers.zip. covers.zip es determinístico: si no cambió ninguna portada, sale
idéntico y no hace falta volver a subirlo. La app no lo baja entero: lee su índice (al final del
zip) y pide con HTTP Range solo las portadas que le faltan; cada una se verifica con su hash.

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
RELEASE = "catalogo"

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


COVERS_ZIP = "covers.zip"
# El id del pack en el manifest: siempre 1 (hay uno solo)
COVERS_PACK_ID = 1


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
    p0 = f"series/{d}/s00/cover.webp"
    if available(p0):
        seasons[0] = p0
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
    z = lock.get("zip") or {}
    if not z and "packs" in lock:
        print("AVISO covers.lock.json tiene el formato viejo (covers-NNNN.zip): el próximo publish lo pasa a covers.zip")
        return errs
    if not (z.get("file") == COVERS_ZIP and len(z.get("sha256", "")) == 64 and z.get("size", 0) > 0):
        errs.append(f"covers.lock.json: falta el {COVERS_ZIP} publicado (file/sha256/size)")
    elif z.get("count") != len(set(covers.values())):
        errs.append(f"covers.lock.json: {COVERS_ZIP} tiene {z.get('count')} portadas y el catálogo usa {len(set(covers.values()))}")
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
    old_lock = load_json(LOCK, {}) or {}
    old_zip = old_lock.get("zip") or {}
    if args.from_lock:
        if not old_zip:
            sys.exit("--from-lock necesita covers.lock.json con covers.zip publicado")
        locked = old_lock.get("covers", {})

        def available(p):
            return p in locked

        def cover_hash(p):
            return locked[p]
    else:
        if not args.covers:
            sys.exit("falta --covers (o --from-lock)")
        covers_dir = os.path.abspath(args.covers)

        def available(p):
            return os.path.isfile(os.path.join(covers_dir, p))

        def cover_hash(p):
            return file_hash(os.path.join(covers_dir, p))

    used = {}  # path -> hash
    items_out = []
    for it in idx.get("items", []):
        root, seasons, e = cover_paths(it, available)
        errs += [f"{it['dir']}: {x}" for x in e]
        out = {k: v for k, v in it.items()}
        for p in ([root] if root else []) + list(seasons.values()):
            used[p] = cover_hash(p)
        if root:
            out["cover"] = used[root] + ".webp"
        if seasons:
            out["seasonCovers"] = {str(s): used[p] + ".webp" for s, p in seasons.items()}
        items_out.append(out)
    if not available(NOT_FOUND_PATH):
        errs.append(f"falta {NOT_FOUND_PATH}")
    else:
        used[NOT_FOUND_PATH] = cover_hash(NOT_FOUND_PATH)
    if errs:
        for e in errs:
            print("ERROR", e, file=sys.stderr)
        if args.from_lock:
            print("(si falta una portada nueva, hay que publicarla desde la Mac con publish.sh)", file=sys.stderr)
        sys.exit(f"{len(errs)} errores: no se arma nada")

    stamp = args.version or datetime.datetime.utcnow().strftime("%Y%m%d%H%M")
    if not re.fullmatch(r"\d{12}", stamp):
        sys.exit(f"versión inválida {stamp}: tiene que ser YYYYMMDDHHMM")
    version = int(stamp)
    os.makedirs(args.out, exist_ok=True)
    base_url = f"https://github.com/{args.repo}/releases/download"

    # Portadas: un solo zip con todas las que usa el catálogo
    hash_path = {}
    for p, h in sorted(used.items()):
        hash_path.setdefault(h, p)
    old_hashes = set(old_lock.get("covers", {}).values())
    added = sorted(set(hash_path) - old_hashes)
    removed = sorted(old_hashes - set(hash_path))
    if args.from_lock:
        # Se reutiliza el covers.zip publicado (puede traer alguna portada que ya no se usa: no molesta)
        zip_info = old_zip
        lock = old_lock
    else:
        zpath = os.path.join(args.out, COVERS_ZIP)
        write_zip(zpath, {h + ".webp": os.path.join(covers_dir, p) for h, p in hash_path.items()})
        zip_info = {"file": COVERS_ZIP, "sha256": sha256_file(zpath), "size": os.path.getsize(zpath),
                    "count": len(hash_path)}
        lock = {"formatVersion": FORMAT_VERSION, "covers": dict(sorted(used.items())), "zip": zip_info}

    catalog = {
        "formatVersion": FORMAT_VERSION,
        "catalogVersion": version,
        "notFoundCover": used[NOT_FOUND_PATH] + ".webp",
        "items": items_out,
    }
    raw = json.dumps(catalog, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    # Nombre por versión y por contenido (sha256): mientras se reemplazan los archivos del release,
    # un manifest viejo nunca apunta a un catálogo nuevo; y dos publicaciones en el mismo minuto
    # (misma versión) no comparten URL. Si la compartieran, GitHub sigue sirviendo un rato la copia
    # cacheada del archivo anterior y la app lo rechaza por sha256 hasta que vence ese caché.
    tmp = os.path.join(args.out, "catalog.json.gz.tmp")
    with open(tmp, "wb") as f:
        with gzip.GzipFile(filename="", mode="wb", fileobj=f, mtime=0, compresslevel=9) as gz:
            gz.write(raw)
    cname = f"catalog-{version}-{sha256_file(tmp)[:12]}.json.gz"
    cpath = os.path.join(args.out, cname)
    for old_cat in os.listdir(args.out):
        if old_cat.startswith("catalog-") and old_cat.endswith(".json.gz") and old_cat != cname:
            os.remove(os.path.join(args.out, old_cat))
    os.replace(tmp, cpath)

    manifest = {
        "formatVersion": FORMAT_VERSION,
        "catalogVersion": version,
        "minAppVersionCode": MIN_APP_VERSION_CODE,
        "createdAt": datetime.datetime.utcnow().replace(microsecond=0).isoformat() + "Z",
        "catalog": {
            "url": f"{base_url}/{RELEASE}/{cname}",
            "sha256": sha256_file(cpath),
            "size": os.path.getsize(cpath),
            "items": len(items_out),
        },
        "coverPacks": [
            {"id": COVERS_PACK_ID, "url": f"{base_url}/{RELEASE}/{COVERS_ZIP}",
             "sha256": zip_info["sha256"], "size": zip_info["size"], "count": zip_info["count"]}
        ],
        "coverCount": len(hash_path),
    }
    with open(os.path.join(args.out, "manifest.json"), "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=1)
        f.write("\n")
    if not args.dry_run and not args.from_lock:
        write_json(LOCK, lock)

    print(f"{RELEASE} v{version}: {len(items_out)} títulos, {len(hash_path)} portadas")
    print(f"  {cname}  {os.path.getsize(cpath) / 1e3:.1f} KB")
    if args.from_lock:
        print(f"  {COVERS_ZIP}  el publicado ({zip_info['size'] / 1e6:.1f} MB), no se vuelve a subir")
    else:
        same = old_zip.get("sha256") == zip_info["sha256"]
        print(f"  {COVERS_ZIP}  {zip_info['size'] / 1e6:.1f} MB, " +
              ("sin cambios" if same else f"{len(added)} portada(s) nueva(s), {len(removed)} que ya no se usa(n)"))
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd")
    sub.add_parser("validate")
    b = sub.add_parser("build")
    b.add_argument("--covers")
    b.add_argument("--from-lock", action="store_true", help="sin portadas: usa covers.lock.json y el covers.zip publicado")
    b.add_argument("--out", required=True)
    b.add_argument("--version", help="YYYYMMDDHHMM (por defecto, ahora en UTC)")
    b.add_argument("--repo", default=DEFAULT_REPO)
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
