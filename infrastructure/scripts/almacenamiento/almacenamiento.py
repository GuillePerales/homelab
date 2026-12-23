#!/usr/bin/env python3
"""Métricas de pools y volúmenes (ZFS y LVM) para el collector textfile de node_exporter.

Solo lee. Uso: almacenamiento.py <fichero.prom>. En los nodos Proxmox lo lanza el rol
storage_metrics con un temporizador; en nas-01, una tarea cron de TrueNAS.
"""
import json
import os
import re
import shutil
import subprocess
import sys


def run(*cmd):
    return subprocess.run(cmd, capture_output=True, text=True, check=True).stdout


def discos(dispositivos):
    """Discos físicos que hay debajo de unas particiones o volúmenes."""
    nombres = set()
    for dispositivo in dispositivos:
        salida = run("lsblk", "-snlo", "NAME,TYPE", os.path.realpath(dispositivo))
        nombres.update(n for n, tipo in (linea.split() for linea in salida.splitlines()) if tipo == "disk")
    return " ".join(sorted(nombres))


def zfs(pools, volumenes):
    if not shutil.which("zpool"):
        return
    for pool in run("zpool", "list", "-Ho", "name").split():
        miembros = [c for c in run("zpool", "list", "-vHP", pool).split() if c.startswith("/dev/")]
        datos = run("zfs", "list", "-Hpr", "-o", "name,used,available,usedbychildren", pool)
        filas = [linea.split("\t") for linea in datos.splitlines()]
        # Capacidad útil (ya sin la redundancia): lo usado más lo disponible del dataset raíz
        usado, libre = int(filas[0][1]), int(filas[0][2])
        pools.append((pool, "ZFS", discos(miembros), usado + libre, usado))
        for nombre, total, _, hijos in filas:
            # Lo propio del dataset, con sus snapshots y sin sus hijos
            volumenes.append((pool, nombre, int(total) - int(hijos)))


def nombres_invitados():
    nombres = {}
    for carpeta in ("/etc/pve/qemu-server", "/etc/pve/lxc"):
        if not os.path.isdir(carpeta):
            continue
        for fichero in os.listdir(carpeta):
            with open(os.path.join(carpeta, fichero), encoding="utf-8") as conf:
                nombre = re.search(r"^(?:name|hostname): (\S+)", conf.read(), re.MULTILINE)
            if nombre:
                nombres[fichero.split(".")[0]] = nombre[1]
    return nombres


def sistema_de_ficheros(punto):
    s = os.statvfs(punto)
    usado = (s.f_blocks - s.f_bfree) * s.f_frsize
    return usado + s.f_bavail * s.f_frsize, usado


def lvm(pools, volumenes):
    if not shutil.which("lvs"):
        return
    opciones = ("--reportformat", "json", "--units", "b", "--nosuffix")
    lvs = json.loads(run("lvs", *opciones, "-o", "lv_name,vg_name,lv_size,data_percent,pool_lv,lv_attr"))
    pvs = json.loads(run("pvs", *opciones, "-o", "pv_name,vg_name"))["report"][0]["pv"]
    lvs = lvs["report"][0]["lv"]
    invitados = nombres_invitados()
    for lv in lvs:
        if not lv["lv_attr"].startswith("t"):
            continue
        debajo = discos(p["pv_name"] for p in pvs if p["vg_name"] == lv["vg_name"])
        tam = int(lv["lv_size"])
        nombre = f"{lv['vg_name']}/{lv['lv_name']}"
        pools.append((nombre, "LVM thin", debajo, tam, int(tam * float(lv["data_percent"] or 0) / 100)))
        for v in lvs:
            if v["pool_lv"] == lv["lv_name"] and v["vg_name"] == lv["vg_name"] and v["data_percent"]:
                vmid = re.search(r"-(\d+)-", v["lv_name"])
                invitado = invitados.get(vmid[1]) if vmid else None
                etiqueta = f"{invitado} ({v['lv_name']})" if invitado else v["lv_name"]
                volumenes.append((nombre, etiqueta, int(int(v["lv_size"]) * float(v["data_percent"]) / 100)))


def montajes(pools, volumenes):
    """Raíz y discos de datos locales de los nodos (en TrueNAS ya salen como ZFS)."""
    if not os.path.isdir("/etc/pve"):
        return
    # Si hay varios montajes en un mismo punto, solo se ve el último
    visibles = {}
    with open("/proc/mounts", encoding="utf-8") as tabla:
        for origen, punto, tipo, opciones, *_ in (linea.split() for linea in tabla):
            visibles[punto] = (origen, tipo, opciones.split(","))
    for punto, (origen, tipo, opciones) in visibles.items():
        if tipo not in ("ext4", "xfs", "btrfs"):
            continue
        # Un disco desenchufado sin desmontar deja el montaje colgado, sin dispositivo detrás
        if "shutdown" in opciones or not os.path.exists(origen):
            continue
        tam, usado = sistema_de_ficheros(punto)
        pools.append((punto, tipo, discos([origen]), tam, usado))
        volumenes.append((punto, "sistema" if punto == "/" else punto, usado))


def etiquetas(**valores):
    return ",".join(f'{k}="{v}"' for k, v in valores.items())


def main(destino):
    pools, volumenes = [], []
    zfs(pools, volumenes)
    lvm(pools, volumenes)
    montajes(pools, volumenes)
    lineas = []
    for pool, tipo, debajo, tam, usado in pools:
        e = etiquetas(pool=pool, type=tipo, disks=debajo)
        lineas += [f"homelab_storage_pool_size_bytes{{{e}}} {tam}",
                   f"homelab_storage_pool_used_bytes{{{e}}} {usado}"]
    for pool, volumen, usado in volumenes:
        lineas.append(f"homelab_storage_volume_used_bytes{{{etiquetas(pool=pool, volume=volumen)}}} {usado}")
    temporal = destino + ".tmp"
    with open(temporal, "w", encoding="utf-8") as salida:
        salida.write("\n".join(sorted(lineas)) + "\n")
    os.chmod(temporal, 0o644)
    os.replace(temporal, destino)


if __name__ == "__main__":
    main(sys.argv[1])
