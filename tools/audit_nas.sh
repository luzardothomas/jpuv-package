#!/bin/bash
# Audita cómo ve la app cada video del NAS: monta los shares (si hace falta), lista los videos y
# corre audit.py. Deja work/audit.json con los problemas (SIN_INDEX, SIN_PORTADA,
# EPISODIO_SIN_NUMERO, TITULO_DUPLICADO...).
#
#   tools/audit_nas.sh
#
# Los datos del NAS NO van al repo (es público): están en work/nas.conf, que no está en git:
#   NAS_URL="smb://usuario@host"
#   SHARES="SHARE1 SHARE2"
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
WORK="${JPUV_WORK:-$(dirname "$HERE")/work}"
CONF="$WORK/nas.conf"
[ -f "$CONF" ] || { echo "Falta $CONF con NAS_URL=\"smb://usuario@host\" y SHARES=\"SHARE1 SHARE2\""; exit 1; }
# shellcheck disable=SC1090
. "$CONF"
ARGS=()
for s in $SHARES; do
  if [ ! -d "/Volumes/$s" ]; then
    open "$NAS_URL/$s"
    for _ in $(seq 1 30); do [ -d "/Volumes/$s" ] && break; sleep 1; done
  fi
  [ -d "/Volumes/$s" ] || { echo "No se montó /Volumes/$s"; exit 1; }
  (cd "/Volumes/$s" && find . -type f \( -iname '*.mkv' -o -iname '*.mp4' -o -iname '*.avi' \) \
    -not -path './#recycle/*' | sed 's|^\./||' | sort) > "$WORK/files_$s.txt"
  echo "$s: $(wc -l < "$WORK/files_$s.txt" | tr -d ' ') videos"
  ARGS+=("$s=$WORK/files_$s.txt")
done
python3 "$HERE/audit.py" --out "$WORK/audit.json" "${ARGS[@]}"
