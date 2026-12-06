#!/usr/bin/env python3
"""Renombra archivos en los shares SMB montados (/Volumes/<SHARE>) según un plan, con log para deshacer.

  rename.py plan.json            muestra lo que haría (no toca nada)
  rename.py plan.json --apply    renombra y guarda work/renames/log_<fecha>.json
  rename.py undo renames/log_X.json

plan.json: [{"share": "<SHARE>", "old": "CARPETA/viejo.mkv", "new": "CARPETA/nuevo.mkv"}, ...]
Los planes tienen nombres de shares: van en work/ (fuera del git), no en el repo.
Solo renombra dentro de la misma carpeta. Si el origen no existe o el destino ya existe, lo saltea.
La app (con "Actualización automática de shares") detecta el renombrado, corrige la ruta y
recalcula título y portada sin perder el progreso.
"""
import datetime
import json
import os
import sys
import unicodedata

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from paths import WORK  # noqa: E402

LOGS = os.path.join(WORK, "renames")


def vol(share, rel):
    return os.path.join("/Volumes", share, rel)


def find_real(share, rel):
    """Ruta real en disco (el NAS puede guardar el nombre en NFC y macOS mostrarlo en NFD)."""
    p = vol(share, rel)
    if os.path.exists(p):
        return p
    d, name = os.path.split(p)
    if not os.path.isdir(d):
        return None
    want = unicodedata.normalize("NFC", name)
    for n in os.listdir(d):
        if unicodedata.normalize("NFC", n) == want:
            return os.path.join(d, n)
    return None


def run(plan, apply):
    done, skipped = [], 0
    for r in plan:
        src = find_real(r["share"], r["old"])
        dst = vol(r["share"], r["new"])
        if os.path.dirname(r["old"]) != os.path.dirname(r["new"]):
            print("SALTEADO (cambia de carpeta):", r["old"])
            skipped += 1
            continue
        if src is None:
            print("SALTEADO (no existe):", r["share"], r["old"])
            skipped += 1
            continue
        if os.path.exists(dst) and os.path.normcase(src) != os.path.normcase(dst):
            print("SALTEADO (destino existe):", r["share"], r["new"])
            skipped += 1
            continue
        print(f"{r['share']}: {r['old']}\n   -> {r['new']}")
        if apply:
            os.rename(src, dst)
            done.append({"share": r["share"], "old": os.path.relpath(src, vol(r["share"], "")), "new": r["new"]})
    if apply and done:
        os.makedirs(LOGS, exist_ok=True)
        log = os.path.join(LOGS, "log_" + datetime.datetime.now().strftime("%Y%m%d_%H%M%S") + ".json")
        json.dump(done, open(log, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        print("log:", log)
    print(f"{'renombrados' if apply else 'a renombrar'}: {len(done) if apply else len(plan) - skipped}, salteados: {skipped}")


def undo(log):
    for r in reversed(json.load(open(log, encoding="utf-8"))):
        src, dst = vol(r["share"], r["new"]), vol(r["share"], r["old"])
        if os.path.exists(src) and not os.path.exists(dst):
            os.rename(src, dst)
            print("restaurado:", r["old"])
        else:
            print("no se pudo restaurar:", r["old"])


if __name__ == "__main__":
    a = sys.argv[1:]
    if not a:
        raise SystemExit(__doc__)
    if a[0] == "undo":
        undo(a[1])
    else:
        run(json.load(open(a[0], encoding="utf-8")), "--apply" in a)
