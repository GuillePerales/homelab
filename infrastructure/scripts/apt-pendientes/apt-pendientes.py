#!/usr/bin/env python3
"""Métricas de paquetes del SO pendientes y de reinicio pendiente, para el collector textfile.

Actualiza las listas (apt-get update) y simula el dist-upgrade: no instala nada. Guarda desde
cuándo hay algo pendiente, para que las alertas no dependan de cuánto lleve vivo Prometheus.

Uso: apt-pendientes.py [--textfile DIR] [--estado FICHERO] [--seco]
  --seco  no actualiza las listas ni escribe nada: imprime las métricas (no necesita root)
"""

import argparse
import glob
import json
import os
import platform
import re
import subprocess
import sys
import tempfile
import time

# Inst paquete [versión instalada] (versión nueva origen:suite [arquitectura], ...)
LINEA = re.compile(r"^Inst (\S+) (?:\[[^\]]*\] )?\(\S+ (.*?) \[[^\]]+\]\)")


def pendientes(simulacion):
    """Devuelve (todos, de_seguridad) a partir de la salida de apt-get -s dist-upgrade."""
    todos, seguridad = [], []
    for linea in simulacion.splitlines():
        m = LINEA.match(linea)
        if not m:
            continue
        nombre, origenes = m.groups()
        todos.append(nombre)
        if "-security" in origenes.lower():
            seguridad.append(nombre)
    return todos, seguridad


def clave_version(version):
    return [(0, int(t)) if t.isdigit() else (1, t) for t in re.split(r"(\d+)", version) if t]


def kernel_nuevo(en_marcha, instalados):
    """Hay un kernel instalado posterior al que corre, del mismo sabor (pve, amd64...)."""
    sabor = en_marcha.rsplit("-", 1)[-1]
    mismos = [k for k in instalados if k.rsplit("-", 1)[-1] == sabor]
    return any(clave_version(k) > clave_version(en_marcha) for k in mismos)


def reinicio_pendiente():
    if os.path.exists("/var/run/reboot-required"):
        return True
    # En un LXC no hay /boot/vmlinuz-*: el kernel es el del nodo
    instalados = [p.split("vmlinuz-", 1)[1] for p in glob.glob("/boot/vmlinuz-*")]
    return kernel_nuevo(platform.release(), instalados)


def desde(estado, clave, activo, ahora):
    """Marca de tiempo desde la que algo lleva pendiente; 0 si no lo está."""
    estado[clave] = (estado.get(clave) or ahora) if activo else 0
    return estado[clave]


def metricas(todos, seguridad, reinicio, estado, ahora):
    valores = [
        ("apt_pendientes_paquetes", "Paquetes que instalaría un dist-upgrade", len(todos)),
        ("apt_pendientes_seguridad", "De ellos, los del repositorio de seguridad", len(seguridad)),
        ("apt_pendientes_seguridad_desde_timestamp_seconds",
         "Desde cuándo hay parches de seguridad pendientes (0 si no hay)",
         desde(estado, "seguridad", bool(seguridad), ahora)),
        ("apt_pendientes_reinicio", "1 si hace falta reiniciar", int(reinicio)),
        ("apt_pendientes_reinicio_desde_timestamp_seconds",
         "Desde cuándo hace falta reiniciar (0 si no)", desde(estado, "reinicio", reinicio, ahora)),
        ("apt_pendientes_ultima_ejecucion_timestamp_seconds", "Última pasada correcta", ahora),
    ]
    return "".join(f"# HELP {n} {a}\n# TYPE {n} gauge\n{n} {v}\n" for n, a, v in valores)


def escribir(ruta, texto):
    """Escritura atómica: node_exporter no debe leer un fichero a medias."""
    os.makedirs(os.path.dirname(ruta), exist_ok=True)
    fd, temporal = tempfile.mkstemp(dir=os.path.dirname(ruta), prefix=".apt-pendientes.")
    with os.fdopen(fd, "w") as f:
        f.write(texto)
    os.chmod(temporal, 0o644)
    os.replace(temporal, ruta)


def apt(*args):
    return subprocess.run(["apt-get", *args], check=True, capture_output=True, text=True,
                          env={**os.environ, "LC_ALL": "C"}, timeout=900).stdout


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--textfile", default="/var/lib/node_exporter/textfile")
    p.add_argument("--estado", default="/var/lib/apt-pendientes/estado.json")
    p.add_argument("--seco", action="store_true")
    a = p.parse_args()

    if not a.seco:
        # Error-Mode=any: sin él, un repositorio inaccesible no hace fallar el update
        apt("-q", "update", "-o", "APT::Update::Error-Mode=any")
    todos, seguridad = pendientes(apt("-s", "-o", "Debug::NoLocking=true", "dist-upgrade"))

    try:
        with open(a.estado) as f:
            estado = json.load(f)
    except (OSError, ValueError):
        estado = {}
    texto = metricas(todos, seguridad, reinicio_pendiente(), estado, int(time.time()))

    if a.seco:
        print(texto, end="")
        print("seguridad:", " ".join(seguridad) or "-", file=sys.stderr)
        return
    escribir(a.estado, json.dumps(estado))
    escribir(os.path.join(a.textfile, "apt_pendientes.prom"), texto)


if __name__ == "__main__":
    main()
