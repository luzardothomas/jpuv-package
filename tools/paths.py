"""Rutas de las herramientas de catálogo.

PKG:  el clon de jpuv-package (la carpeta de arriba de tools/).
WORK: la carpeta de trabajo, que NO va al git (está en .gitignore): portadas fuente (covers/), staging/,
      backups, builds, archivos de cambios, logs de renombrados y la configuración del NAS (nas.conf).
      Por defecto <PKG>/work; se puede cambiar con JPUV_WORK.
"""
import os

TOOLS = os.path.dirname(os.path.abspath(__file__))
PKG = os.environ.get("JPUV_PKG") or os.path.dirname(TOOLS)
WORK = os.environ.get("JPUV_WORK") or os.path.join(PKG, "work")
