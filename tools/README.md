# tools — herramientas del catálogo de JPUV

Todo se corre desde la raíz del clon de `jpuv-package`. Las herramientas trabajan sobre `work/`
(ver `paths.py`), que **no va al git** porque tiene las portadas fuente y datos locales:

| `work/...` | Qué |
|---|---|
| `covers/` | Portadas fuente en WebP 400x600: `peliculas/<dir>/cover.webp`, `series/<dir>/cover.webp` (única) o `series/<dir>/sNN/cover.webp`, `no_encontrada/cover.webp` |
| `staging/` | Portadas recién bajadas por `covers.py`, todavía sin publicar |
| `staging_publicado/`, `covers_backup/` | Lo que ya se publicó y las portadas reemplazadas o quitadas |
| `build/<versión>/` | Lo que se subió en cada publicación (se puede borrar) |
| `changes/` | Archivos de cambios del catálogo y planes de renombrado |
| `renames/` | Logs de `rename.py`, para deshacer |
| `nas.conf` | Datos del NAS para `audit_nas.sh`: `NAS_URL="smb://usuario@host"` y `SHARES="SHARE1 SHARE2"` |

**En otra Mac:** clonar el repo, `tools/covers_restore.py` (baja las portadas del release a
`work/covers/`) y crear `work/nas.conf` a mano.

**El repo es público:** IPs, usuarios, nombres de shares, rutas reales y planes de renombrado van solo en
`work/`. Nunca en `tools/` ni en `catalog/`.

## Cambiar un skip, un alias o un título

Editar `catalog/index.json`, commitear y hacer push: la Action `publish.yml` lo publica sola. O, sin
commitear, `./publish.sh` desde la raíz del repo: valida, commitea y pushea `index.json` y publica.

`./publish.sh` es un atajo de `tools/publish.sh`. Sin `-m`, el mensaje del commit se arma solo con lo que
cambió, por ejemplo `feat(catalog): Samurai Jack (skips); + Pelicula Nueva; - Otra (portadas)`.

## Títulos nuevos con portada

```bash
# 1. Auditar cómo ve la app cada video del NAS (monta los shares de work/nas.conf)
tools/audit_nas.sh
#    -> work/audit.json con los problemas (SIN_INDEX, SIN_PORTADA, EPISODIO_SIN_NUMERO, TITULO_DUPLICADO...)

# 2. Portadas nuevas (quedan en work/staging/; publish.sh las pasa a work/covers/ en WebP)
tools/covers.py tvmaze <ID_TVMAZE> series/<dir> --seasons 1-6     # una por temporada
tools/covers.py tvmaze <ID_TVMAZE> series/<dir> --root            # portada única
tools/covers.py ddg "Titulo 2024 movie poster" peliculas/<dir>
tools/covers.py sheet                                             # revisar work/staging/_sheet.jpg

# 3. Cambios en work/changes/<fecha>.json (formato en tools/changes.example.json):
#      "upsert", "add_aliases", "remove", "dedupe"
#      "covers_remove": ["series/<dir>/cover.webp"]  saca portadas (quedan en work/covers_backup/)
#    Para reemplazar una portada alcanza con ponerla en work/staging/: la vieja va al backup.
tools/publish.sh changes/<fecha>.json --dry-run
tools/publish.sh changes/<fecha>.json -m "feat(catalog): ..."

# 4. (Opcional) renombrar archivos mal nombrados en el NAS (shares montados en /Volumes)
tools/rename.py work/changes/<fecha>_renames.json            # muestra el plan
tools/rename.py work/changes/<fecha>_renames.json --apply    # renombra y deja work/renames/log_*.json
tools/rename.py undo work/renames/log_<...>.json             # deshace
```

`publish.sh` frena si hay cambios sin commitear fuera de `catalog/index.json` (por ejemplo en `tools/`):
primero se commitean.

## Otras operaciones

```bash
# Volver al catálogo anterior (las apps comparan por sha256 y lo aplican)
git revert <commit> && tools/publish.sh -m "revert: ..."

# Semilla del APK: antes de compilar un release de la app (por defecto ~/Documents/GitHub/JPUV-Android)
tools/seed_app.sh [ruta/a/JPUV-Android]

# Reconstruir work/covers/ desde el covers.zip del release
tools/covers_restore.py
```

**Requisitos:** `gh` con sesión (`brew install gh && gh auth login`), Python 3 con Pillow y `rsync`.

## Archivos

| Archivo | Qué hace |
|---|---|
| `publish.sh` | Publica: portadas, cambios, paquete, commit + push y release `catalogo` |
| `package.py` | Valida y arma el paquete (lo usan `publish.sh` y la Action) |
| `index_tool.py` | Aplica archivos de cambios a `index.json` sin reformatearlo, y lo valida |
| `stage_covers.py`, `coverconv.py` | Pasan `work/staging/` a `work/covers/` en WebP |
| `covers.py` | Baja portadas (TVmaze, Jikan, DuckDuckGo, URL) a `work/staging/` |
| `covers_restore.py` | Reconstruye `work/covers/` desde el release |
| `audit_nas.sh`, `audit.py` | Auditan cómo ve la app cada video del NAS |
| `jpuv_parse.py` | Port exacto del parser de la app (`MediaNameParser.kt` + `ServerAutoImporter.kt`): si cambia uno, cambia el otro |
| `golden_resolver.py` | Regenera el fixture del test de regresión del resolver de la app (`catalog_golden.json.gz`) |
| `rename.py` | Renombra archivos en los shares montados, con log para deshacer |
| `seed_app.sh` | Copia el catálogo publicado como semilla del APK |
| `paths.py` | Dónde está el repo y la carpeta `work/` |
