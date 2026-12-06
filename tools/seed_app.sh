#!/bin/bash
# Copia el catálogo publicado (release "catalogo" de jpuv-package) como semilla del APK:
# app/src/main/assets/catalog/seed.pkg (el catalog.json.gz tal cual, sin la extensión .gz). Correrlo antes de compilar un release de la app, así una
# instalación nueva arranca con el catálogo al día aunque no tenga internet.
#
#   tools/seed_app.sh [ruta/a/JPUV-Android]     (o JPUV_APP=ruta; por defecto ~/Documents/GitHub/JPUV-Android)
set -euo pipefail
APP="${1:-${JPUV_APP:-$HOME/Documents/GitHub/JPUV-Android}}"
DEST="$APP/app/src/main/assets/catalog/seed.pkg"   # no .gz: el build de Android lo descomprimiría y renombraría
BASE="https://github.com/luzardothomas/jpuv-package/releases/download/catalogo"
TMP="$(mktemp -d)"; trap 'rm -rf "$TMP"' EXIT
curl -sfL "$BASE/manifest.json" -o "$TMP/manifest.json"
URL="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["catalog"]["url"])' "$TMP/manifest.json")"
SHA="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["catalog"]["sha256"])' "$TMP/manifest.json")"
curl -sfL "$URL" -o "$TMP/catalog.json.gz"
[ "$(shasum -a 256 < "$TMP/catalog.json.gz" | cut -d' ' -f1)" = "$SHA" ] || { echo "sha256 distinto"; exit 1; }
mkdir -p "$(dirname "$DEST")"
cp "$TMP/catalog.json.gz" "$DEST"
echo "Semilla actualizada: $DEST ($(python3 -c 'import json,sys; m=json.load(open(sys.argv[1])); print(m["catalogVersion"], "-", m["catalog"]["items"], "títulos")' "$TMP/manifest.json"))"
