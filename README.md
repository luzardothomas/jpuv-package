# jpuv-package

Catálogo de JPUV: títulos, alias, temporadas, tiempos para saltar la intro y portadas.
Las apps lo bajan de los **Releases** de este repo y lo guardan en su base SQLite local. Así funcionan
sin internet, y el catálogo se actualiza sin publicar una versión nueva de la app.

## Qué hay acá

| Dónde | Qué |
|---|---|
| `catalog/index.json` | Fuente del catálogo. Se edita a mano o con `tools/index_tool.py` |
| `catalog/covers.lock.json` | Qué portada es cada ruta (ruta → hash) y el sha256 de `covers.zip`. Lo escribe `tools/package.py` |
| `tools/` | Todas las herramientas: `publish.sh`, `package.py`, portadas, auditoría del NAS... Ver [tools/README.md](tools/README.md) |
| `work/` | Carpeta de trabajo de las herramientas, **fuera del git**: portadas fuente, staging, builds, backups, `nas.conf` |
| `.github/workflows/validate.yml` | Valida `catalog/` en cada push |
| `.github/workflows/publish.yml` | Publica solo cada cambio de `catalog/index.json` en `main` (sin portadas nuevas) |
| Release `catalogo` | El paquete que bajan las apps. Es **uno solo** y se pisa en cada publicación |

Las portadas **no están en el git**: solo viajan como adjuntos del release `catalogo`. La fuente está en
`work/covers/` (ignorada por git). Si se pierde, o en otra Mac, se reconstruye con `tools/covers_restore.py`.

## Contenido del release

- **`manifest.json`**: lo primero que lee la app, desde
  `https://github.com/luzardothomas/jpuv-package/releases/download/catalogo/manifest.json`. Trae:
  - `formatVersion`, `catalogVersion` y `minAppVersionCode`;
  - `catalog`: `url`, `sha256`, `size` e `items`;
  - `coverPacks`: `[{id, url, sha256, size, count}]`, con un solo elemento: `covers.zip`.
- **`catalog-<versión>-<sha>.json.gz`**: el nombre lleva el sha del contenido, así dos publicaciones en el mismo minuto no comparten URL (GitHub cachea un rato cada URL). `{formatVersion, catalogVersion, notFoundCover, items: [...]}`. Cada item tiene los
  mismos campos que `index.json`, más:
  - `cover`: `"<hash>.webp"`, para una película o para la portada única de una serie;
  - `seasonCovers`: `{"1": "<hash>.webp", ...}`, para una serie con portada por temporada.
- **`covers.zip`**: **todas** las portadas en uso, como `<hash>.webp` (WebP 400x600), sin comprimir.
  - Es siempre un solo archivo, que se reemplaza cuando cambia alguna portada. Es determinístico: si
    no cambió ninguna, sale idéntico y `publish.sh` no lo vuelve a subir.
  - La app **no lo baja entero** salvo la primera vez: lee su índice (al final del zip) y pide con
    HTTP Range solo las portadas que le faltan. Cada una se verifica con su nombre, que es el hash de
    su contenido.

## Publicar

**Skips, alias, títulos, temporadas (sin portadas nuevas):** editar `catalog/index.json`, commitear y
hacer push a `main`, desde la Mac o desde la web de GitHub. La Action `publish.yml` lo valida y lo
publica sola, y en unos minutos llega a las apps. Usa los hashes de `covers.lock.json` y el `covers.zip`
ya publicado. Si `index.json` usa una portada que no está publicada, la Action falla y no publica nada.

**Portadas nuevas o reemplazadas:** desde la Mac con `tools/publish.sh`, porque las portadas fuente
están en `work/covers/`. Sus commits dicen "Publicado desde la Mac" y la Action no los vuelve a publicar.
`publish.sh` también commitea y pushea `catalog/index.json` si lo editaste a mano.

```bash
tools/covers.py ddg "Titulo 2024 movie poster" peliculas/<dir>   # portada -> work/staging/
tools/publish.sh changes/<fecha>.json -m "feat(catalog): ..." --dry-run
tools/publish.sh changes/<fecha>.json -m "feat(catalog): ..."
```

Cada publicación reemplaza los archivos de `catalogo`: primero `covers.zip` (si cambió), después el
catálogo (con otro nombre, así no pisa al que está en uso) y al final el manifest. Recién entonces borra
el catálogo anterior.

**Volver al catálogo anterior:** `git revert` del commit y push (si solo cambió `index.json`, la Action
lo publica sola), o volver a publicar desde la Mac. Las apps comparan por
sha256, así que lo aplican aunque la versión sea más nueva.

## Reglas de compatibilidad

- **Cambios aditivos** (campos opcionales nuevos): no suben `formatVersion`. Las apps viejas los ignoran.
- **Cambios incompatibles**: suben `formatVersion`. Durante la transición se publica también un
  `manifest-v<N>.json`, así las apps viejas siguen recibiendo datos.
- **El repo es público**: nunca se suben IPs, nombres de shares, usuarios, contraseñas ni rutas reales.
  `package.py validate` lo controla.
