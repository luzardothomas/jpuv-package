# jpuv-package

Catálogo de JPUV: títulos, alias, temporadas, tiempos para saltar la intro y portadas.
Las apps lo bajan de los **Releases** de este repo y lo guardan en su base SQLite local. Así funcionan
sin internet, y el catálogo se actualiza sin publicar una versión nueva de la app.

## Qué hay acá

| Dónde | Qué |
|---|---|
| `catalog/index.json` | Fuente del catálogo, editada con `catalog_sync/index_tool.py` |
| `catalog/covers.lock.json` | Qué portada (ruta → hash) está en qué pack. Lo escribe `tools/package.py` |
| `tools/package.py` | Valida y arma los paquetes |
| `.github/workflows/validate.yml` | Valida `catalog/` en cada push. **No publica** |
| Release `catalogo` | El paquete que bajan las apps. Es **uno solo** y se pisa en cada publicación |
| Release `catalogo-beta` | Pre-release para probar en la TV con "Canal beta". Solo existe mientras hay algo en prueba |

Las portadas **no están en el git**: solo viajan como adjuntos del release `catalogo`. La fuente está en la Mac,
en `catalog_sync/covers/`. Si se pierde, se reconstruye con `covers_restore.py`.

## Contenido del release

- **`manifest.json`**: lo primero que lee la app, desde
  `https://github.com/luzardothomas/jpuv-package/releases/download/catalogo/manifest.json`. Trae:
  - `formatVersion`, `catalogVersion` y `minAppVersionCode`;
  - `catalog`: `url`, `sha256`, `size` e `items`;
  - `coverPacks`: lista de `{id, url, sha256, size, count}` con **todos** los packs necesarios para tener
    todas las portadas en uso.
- **`catalog-<versión>.json.gz`**: `{formatVersion, catalogVersion, notFoundCover, items: [...]}`. Cada item tiene los
  mismos campos que `index.json`, más:
  - `cover`: `"<hash>.webp"`, para una película o para la portada única de una serie;
  - `seasonCovers`: `{"1": "<hash>.webp", ...}`, para una serie con portada por temporada.
- **`covers-NNNN.zip`**: solo las portadas que no estaban en ningún pack anterior, como
  `<hash>.webp` (WebP 400x600). Los packs son inmutables.
  - La app baja solo los que le faltan.
  - `--compact` arma un pack base nuevo y borra los viejos.
  - Viven siempre en `catalogo`, aunque se publique en beta.

## Publicar

Desde la Mac, en `~/Desktop/bucket/catalog_sync`:

```bash
./covers.py ddg "Titulo 2024 movie poster" peliculas/<dir>   # portada -> staging/
./publish.sh changes/<fecha>.json -m "feat(catalog): ..." --dry-run
./publish.sh changes/<fecha>.json -m "feat(catalog): ..."     # --beta para probar primero en la TV
```

Cada publicación reemplaza los archivos de `catalogo`: primero sube los packs nuevos, después el
catálogo (con otro nombre, así no pisa al que está en uso) y al final el manifest. Recién entonces borra
el catálogo anterior. Publicar el estable también borra `catalogo-beta`.

**Volver al catálogo anterior:** `git revert` del commit y volver a publicar. Las apps comparan por
sha256, así que lo aplican aunque la versión sea más nueva.

## Reglas de compatibilidad

- **Cambios aditivos** (campos opcionales nuevos): no suben `formatVersion`. Las apps viejas los ignoran.
- **Cambios incompatibles**: suben `formatVersion`. Durante la transición se publica también un
  `manifest-v<N>.json`, así las apps viejas siguen recibiendo datos.
- **El repo es público**: nunca se suben IPs, nombres de shares, usuarios, contraseñas ni rutas reales.
  `package.py validate` lo controla.
