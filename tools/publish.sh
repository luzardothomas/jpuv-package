#!/bin/bash
# Publica el catálogo de JPUV en github.com/luzardothomas/jpuv-package. Hay UN solo release estable,
# "catalogo", que se pisa en cada publicación (no se acumulan releases). Las apps lo toman solas en
# el próximo chequeo: no hace falta sacar un APK nuevo.
#
#   tools/publish.sh [changes/ARCHIVO.json] [-m "mensaje"] [--dry-run]     (o ./publish.sh desde la raíz)
#
#  Sin -m, el mensaje del commit se arma solo con lo que cambió, por ejemplo
#  "feat(catalog): Samurai Jack (skips); + Nueva Peli" (index_tool.py summary).
#
#  Trabaja sobre work/ (fuera del git, ver tools/paths.py): work/covers, work/staging, work/build...
#  Un archivo de cambios se busca tal cual o dentro de work/ (changes/X.json -> work/changes/X.json).
#
#  1. Portadas: work/staging/ (lo que bajó covers.py) -> work/covers/ en WebP 400x600. "covers_remove"
#     del archivo de cambios saca portadas (quedan en work/covers_backup/).
#  2. Aplica los cambios a jpuv-package/catalog/index.json y valida (JSON, duplicados, portadas).
#     También se puede editar index.json a mano (skips, alias...) y correr publish.sh sin archivo de
#     cambios: lo valida y lo commitea junto con la publicación.
#  3. tools/package.py arma en work/build/<version>/: catalog-<version>-<sha>.json.gz, manifest.json y covers.zip
#     (todas las portadas en uso; sale idéntico si no cambió ninguna). Actualiza catalog/covers.lock.json.
#  4. Commit + push de index.json y covers.lock.json (solo texto: las portadas nunca van al git).
#  5. Reemplaza los archivos del release: covers.zip (solo si cambió), el catálogo y al final el
#     manifest. Verifica el manifest público y recién entonces borra el catálogo anterior.
#     La app no baja covers.zip entero: pide solo las portadas que le faltan (HTTP Range).
#
#  --dry-run  arma todo en una copia y no publica nada
#
#  Volver atrás: git revert del commit en jpuv-package + tools/publish.sh -m "revert ...".
#  Los cambios sin commitear en tools/ (o en cualquier archivo que no sea catalog/index.json) frenan la
#  publicación: primero se commitean.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"          # tools/
PKG="$(dirname "$HERE")"                       # el clon de jpuv-package
WORK="${JPUV_WORK:-$PKG/work}"                 # fuera del git (.gitignore)
GH_REPO="luzardothomas/jpuv-package"
REMOTE="https://github.com/$GH_REPO.git"
COVERS="$WORK/covers"

CHANGES="" MSG="" DRY=0
while [ $# -gt 0 ]; do
  case "$1" in
    -m) MSG="$2"; shift 2 ;;
    --dry-run) DRY=1; shift ;;
    --compact) echo "--compact ya no hace falta: covers.zip siempre tiene solo las portadas en uso"; shift ;;
    -h|--help) sed -n '2,/^set -euo/p' "$0" | sed '$d'; exit 0 ;;
    -*) echo "Opción desconocida: $1 (ver tools/publish.sh --help)"; exit 1 ;;
    *)
      if [ -n "$CHANGES" ]; then
        echo "Argumento de más: '$1'. Solo se acepta un archivo de cambios (¿quedó pegado un comentario #...?)"; exit 1
      fi
      CHANGES="$1"; shift ;;
  esac
done
if [ -n "$CHANGES" ] && [ ! -f "$CHANGES" ]; then CHANGES="$WORK/$CHANGES"; fi
if [ -n "$CHANGES" ] && [ ! -f "$CHANGES" ]; then echo "No existe el archivo de cambios: $CHANGES"; exit 1; fi
if [ -n "$CHANGES" ]; then CHANGES="$(cd "$(dirname "$CHANGES")" && pwd)/$(basename "$CHANGES")"; fi

if [ $DRY -eq 0 ]; then
  command -v gh >/dev/null || { echo "Falta gh: brew install gh && gh auth login"; exit 1; }
  gh auth status >/dev/null 2>&1 || { echo "gh no tiene sesión: gh auth login"; exit 1; }
fi
[ -d "$PKG/.git" ] || { echo "No encuentro el clon de jpuv-package en $PKG"; exit 1; }
[ -d "$COVERS" ] || { echo "No están las portadas fuente en $COVERS: tools/covers_restore.py las baja del release"; exit 1; }

REL="catalogo"
VERSION="$(date -u +%Y%m%d%H%M)"
OUT="$WORK/build/$VERSION"
if [ $DRY -eq 1 ]; then
  TMPD="$(mktemp -d)"
  trap 'rm -rf "$TMPD"' EXIT
  cp -R "$COVERS" "$TMPD/covers"
  cp "$PKG/catalog/index.json" "$TMPD/index.json"
  COVERS_USE="$TMPD/covers"
  export JPUV_INDEX="$TMPD/index.json"
  OUT="$TMPD/build"
else
  COVERS_USE="$COVERS"
fi

echo "== 1/5 Portadas"
python3 "$HERE/stage_covers.py" --covers "$COVERS_USE" ${CHANGES:+--changes "$CHANGES"} $([ $DRY -eq 1 ] && echo --keep-staging)

echo "== 2/5 Catálogo"
cd "$PKG"
if [ $DRY -eq 0 ]; then
  # catalog/index.json editado a mano (un skip, un alias...) está bien: se valida y se commitea con la
  # publicación. Cualquier otro cambio sin commitear frena todo.
  OTROS="$(git status --porcelain | grep -v ' catalog/index.json$' || true)"
  [ -z "$OTROS" ] || { echo "jpuv-package tiene cambios sin commitear (fuera de catalog/index.json):"; echo "$OTROS"; exit 1; }
  if ! git diff --quiet -- catalog/index.json; then
    echo "catalog/index.json editado a mano:"; git --no-pager diff --stat -- catalog/index.json
  fi
  git pull -q --ff-only --autostash "$REMOTE" main
fi
[ -n "$CHANGES" ] && python3 "$HERE/index_tool.py" apply "$CHANGES"
python3 "$HERE/index_tool.py" check --covers

echo "== 3/5 Paquete $REL v$VERSION"
BUILD_ARGS=(--covers "$COVERS_USE" --out "$OUT" --version "$VERSION")
if [ $DRY -eq 1 ]; then
  # package.py lee catalog/index.json del repo: en el dry-run, armamos sobre una copia del repo
  rsync -a --exclude '/work/' "$PKG/" "$TMPD/pkg/"
  cp "$JPUV_INDEX" "$TMPD/pkg/catalog/index.json"
  python3 "$TMPD/pkg/tools/package.py" build "${BUILD_ARGS[@]}"
  (cd "$TMPD/pkg" && git --no-pager diff --stat)
  echo "(dry-run: no se publicó nada)"
  exit 0
fi
python3 tools/package.py build "${BUILD_ARGS[@]}"
python3 tools/package.py validate
# El nombre lleva el sha del contenido (ver package.py): se toma del manifest
CATALOG_FILE="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["catalog"]["url"].rsplit("/",1)[1])' "$OUT/manifest.json")"

echo "== 4/5 Commit + push"
rm -f .DS_Store catalog/.DS_Store
git add catalog/index.json catalog/covers.lock.json
if git diff --cached --quiet; then
  echo "sin cambios de texto (puede ser solo un rebuild)"
else
  git --no-pager diff --cached --stat
  if [ -z "$MSG" ]; then
    WHAT="$(python3 "$HERE/index_tool.py" summary)"
    if git diff --cached --quiet -- catalog/covers.lock.json; then :
    else WHAT="${WHAT:+$WHAT; }portadas"; fi
    MSG="feat(catalog): ${WHAT:-catálogo}"
  fi
  echo "commit: $MSG"
  git commit -q -m "$MSG" -m "Publicado desde la Mac: $REL v$VERSION"   # la Action publish.yml no lo vuelve a publicar
  git push -q "$REMOTE" HEAD:main
  echo "push OK: $(git rev-parse --short HEAD)"
fi
COMMIT="$(git rev-parse --short HEAD)"

echo "== 5/5 Release $REL"
assets() { gh release view "$1" --repo "$GH_REPO" --json assets --jq '.assets[].name' 2>/dev/null || true; }
if ! gh release view "$REL" --repo "$GH_REPO" >/dev/null 2>&1; then
  # Se crea sin "latest": recién pasa a latest cuando ya tiene su manifest
  gh release create "$REL" --repo "$GH_REPO" --target "$(git rev-parse HEAD)" \
    --title "Catálogo JPUV" --notes "Se reemplaza en cada publicación." --latest=false >/dev/null
  echo "release $REL creado"
fi

# covers.zip: solo si cambió (GitHub informa el sha256 de cada archivo)
LOCAL_SHA="$(shasum -a 256 < "$OUT/covers.zip" | cut -d' ' -f1)"
REMOTE_SHA="$(gh api "repos/$GH_REPO/releases/tags/$REL" --jq '.assets[] | select(.name=="covers.zip") | .digest' 2>/dev/null | sed 's/^sha256://')"
if [ "$LOCAL_SHA" = "$REMOTE_SHA" ]; then
  echo "covers.zip sin cambios"
else
  echo "subiendo covers.zip ($(( $(stat -f%z "$OUT/covers.zip") / 1000000 )) MB)"
  gh release upload "$REL" "$OUT/covers.zip" --repo "$GH_REPO" --clobber
fi
# Catálogo nuevo (nombre por versión, no pisa al que está usando el manifest actual) y al final el manifest
gh release upload "$REL" "$OUT/$CATALOG_FILE" --repo "$GH_REPO" --clobber
gh release upload "$REL" "$OUT/manifest.json" --repo "$GH_REPO" --clobber
# Notas neutras: el detalle de cada cambio queda en el git de jpuv-package, no en el release
NOTES="$(python3 -c 'import json,sys; m=json.load(open(sys.argv[1])); v=str(m["catalogVersion"]); n=m["catalog"]["items"]; c=m["coverCount"]; print("Catálogo v%s · %d títulos · %d portadas · %s/%s/%s %s:%s UTC" % (v, n, c, v[6:8], v[4:6], v[:4], v[8:10], v[10:]))' "$OUT/manifest.json")"
gh release edit "$REL" --repo "$GH_REPO" --title "Catálogo JPUV" --notes "$NOTES" --prerelease=false --latest >/dev/null

URL="https://github.com/$GH_REPO/releases/download/$REL/manifest.json"
WANT="$(shasum -a 256 < "$OUT/manifest.json" | cut -d' ' -f1)"
OK=0
for i in $(seq 1 12); do
  GOT="$(curl -sfL "$URL?t=$(date +%s)" | shasum -a 256 | cut -d' ' -f1 || true)"
  [ "$GOT" = "$WANT" ] && { OK=1; echo "El manifest público es el nuevo ($REL v$VERSION)"; break; }
  sleep 5
done
[ $OK -eq 1 ] || { echo "ATENCIÓN: $URL todavía devuelve otro manifest; revisar en la web. No se borra nada."; exit 1; }

# Limpieza: en el release quedan solo manifest.json, el catálogo actual y covers.zip
for a in $(assets "$REL"); do
  case "$a" in
    manifest.json|covers.zip|"$CATALOG_FILE") ;;
    *) gh release delete-asset "$REL" "$a" --repo "$GH_REPO" -y >/dev/null && echo "borrado $a" ;;
  esac
done
# Un solo release: cualquier otro (formatos anteriores: cat-YYYYMMDDHHMM, catalogo-beta) se borra
for t in $(gh release list --repo "$GH_REPO" --json tagName --jq '.[].tagName'); do
  case "$t" in
    "$REL") ;;
    cat-*|catalogo-beta) gh release delete "$t" --repo "$GH_REPO" --cleanup-tag -y && echo "release $t borrado" ;;
  esac
done
echo "Listo. Archivos en ${OUT#$PKG/}"
