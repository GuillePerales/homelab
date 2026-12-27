#!/usr/bin/env python3
"""Aplica en este host los cambios de main del repo del homelab (rol despliegue_local).

Si main ha avanzado en services/ o infrastructure/, lanza monitoring.yml contra este host, una
etiqueta permitida cada vez, y avisa a ntfy de lo que haya cambiado o fallado. Un fallo no se
reintenta: el siguiente intento es con el siguiente commit, o borrando el fichero `aplicado`.

Con --deriva no aplica nada: pasa las etiquetas de `deriva` en modo --check y avisa de las que
cambiarían algo, es decir, lo que el host tiene distinto de main.
"""

import fcntl
import json
import os
import re
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

base = Path(sys.argv[1])
conf = json.loads((base / "config.json").read_text())
repo = base / "homelab"
LIMITE = 600  # segundos por etiqueta; el servicio entero se corta a los 30 min sin llegar a avisar


def git(*args):
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True).stdout.strip()


def avisar(titulo, texto, prioridad):
    pet = urllib.request.Request(conf["ntfy"], data=texto.encode(), headers={"Title": titulo, "Priority": str(prioridad)})
    try:
        urllib.request.urlopen(pet, timeout=15).close()
    except OSError as e:
        print(f"ntfy: {e}", file=sys.stderr)


def metricas(fallos):
    destino = Path(conf["textfile"]) / "despliegue_local.prom"
    tmp = destino.with_suffix(".tmp")
    tmp.write_text(
        f"despliegue_local_ultima_pasada_timestamp_seconds {int(time.time())}\n"
        f"despliegue_local_etiquetas_fallidas {len(fallos)}\n"
    )
    tmp.chmod(0o644)
    tmp.replace(destino)


def aplicar(etiqueta, *extra):
    orden = [
        "ansible-playbook", "-i", "inventory/hosts.yml", "playbooks/monitoring.yml",
        "--limit", conf["host"], "--tags", etiqueta, "-e", "ansible_connection=local", *extra,
    ]
    try:
        r = subprocess.run(orden, cwd=repo / "infrastructure/ansible", capture_output=True, text=True, timeout=LIMITE)
    except subprocess.TimeoutExpired:
        print(f"{etiqueta}: sin terminar en {LIMITE} s", file=sys.stderr)
        return False, False
    print(r.stdout, r.stderr, sep="\n")
    cambios = re.search(rf"^{re.escape(conf['host'])}\s*:.*?changed=(\d+)", r.stdout, re.M)
    return r.returncode == 0 and cambios is not None, bool(cambios and int(cambios.group(1)))


def deriva():
    distintas, sin_comprobar = [], []
    for etiqueta in conf.get("deriva", []):
        bien, cambio = aplicar(etiqueta, "--check")
        if not bien:
            sin_comprobar.append(etiqueta)
        elif cambio:
            distintas.append(etiqueta)
    destino = Path(conf["textfile"]) / "despliegue_local_deriva.prom"
    tmp = destino.with_suffix(".tmp")
    tmp.write_text(f"despliegue_local_deriva_etiquetas {len(distintas)}\n")
    tmp.chmod(0o644)
    tmp.replace(destino)
    if distintas or sin_comprobar:
        partes = [f"Distinto de main: {', '.join(distintas)}"] if distintas else []
        partes += [f"Sin comprobar: {', '.join(sin_comprobar)}"] if sin_comprobar else []
        avisar(f"Deriva en {conf['host']}", ". ".join(partes), 3)
    return 0


def main():
    cerrojo = open(base / "cerrojo", "w")
    if "--deriva" in sys.argv:
        fcntl.flock(cerrojo, fcntl.LOCK_EX)  # espera a que termine el despliegue en curso
        return deriva()
    try:
        fcntl.flock(cerrojo, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return 0
    estado, fallidas = base / "aplicado", base / "fallidas.json"
    git("fetch", "--quiet", "origin", "main")
    nuevo = git("rev-parse", "origin/main")
    anterior = estado.read_text().strip() if estado.exists() else ""
    if nuevo == anterior or (anterior and not git("diff", "--name-only", anterior, nuevo, "--", "services", "infrastructure")):
        estado.write_text(nuevo + "\n")
        metricas(json.loads(fallidas.read_text()) if fallidas.exists() else [])
        return 0

    git("checkout", "--quiet", "--force", "--detach", nuevo)
    cambiadas, fallos = [], []
    for etiqueta in conf["etiquetas"]:
        bien, cambio = aplicar(etiqueta)
        if not bien:
            fallos.append(etiqueta)
        elif cambio:
            cambiadas.append(etiqueta)

    estado.write_text(nuevo + "\n")
    fallidas.write_text(json.dumps(fallos))
    metricas(fallos)
    host, corto = conf["host"], nuevo[:7]
    if fallos:
        avisar(f"Despliegue fallido en {host}", f"{corto}: {', '.join(fallos)}. journalctl -u despliegue-local", 4)
    if cambiadas:
        avisar(f"Desplegado en {host}", f"{corto}: {', '.join(cambiadas)}", 2)
    return 1 if fallos else 0


if __name__ == "__main__":
    os.umask(0o022)
    sys.exit(main())
