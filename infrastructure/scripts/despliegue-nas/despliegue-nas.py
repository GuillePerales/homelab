#!/usr/bin/env python3
"""Aplica en nas-01 los compose de main para una lista corta de servicios. Ver README.md.

Uso: despliegue-nas.py <carpeta de trabajo> [--simular | --deriva]
"""

import fcntl
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

# servicio (carpeta en apps y proyecto de compose): ruta en el repo y datos que copiar antes de cambiar de imagen
SERVICIOS = {
    # Sin base de datos propia
    "cadvisor": {"ruta": "monitoring/cadvisor", "datos": []},
    "node-exporter": {"ruta": "monitoring/node-exporter-nas", "datos": []},
    "smartctl-exporter": {"ruta": "monitoring/smartctl-exporter/nas-01", "datos": []},
    "socket-proxy": {"ruta": "monitoring/socket-proxy", "datos": []},
    "dozzle-agent": {"ruta": "monitoring/dozzle-agent", "datos": []},
    "diun": {"ruta": "monitoring/diun", "datos": []},  # su base es solo caché de versiones vistas
    "cross-seed": {"ruta": "media/cross-seed", "datos": []},
    "playlog": {"ruta": "gaming/playlog", "datos": []},  # su base sale de los ficheros
    # Con base de datos: se copia antes de cambiar de imagen
    "calibre-web-automated": {"ruta": "media/calibre-web-automated", "datos": ["data/app.db*", "data/cwa.db*"]},
    "shelfmark": {"ruta": "media/shelfmark", "datos": ["data/users.db*"]},
    "jellyfin": {"ruta": "media/jellyfin", "datos": ["data/data/data/jellyfin.db*"]},
    "sonarr": {"ruta": "media/sonarr", "datos": ["data/sonarr.db*", "data/config.xml"]},
    "radarr": {"ruta": "media/radarr", "datos": ["data/radarr.db*", "data/config.xml"]},
    "lidarr": {"ruta": "media/lidarr", "datos": ["data/lidarr.db*", "data/config.xml"]},
    "prowlarr": {"ruta": "media/prowlarr", "datos": ["data/prowlarr.db*", "data/config.xml"]},
    "bazarr": {"ruta": "media/bazarr", "datos": ["data/db/bazarr.db*", "data/config/config.y*ml"]},
}
# Los que se despliegan a mano: solo se comparan con main (--deriva). (ruta en el repo, carpeta en apps[, .env si está fuera])
# Fuera jdownloader (parado) y beszel-agent (secretos cifrados)
MANUALES = {
    "immich": ("storage/immich", "immich"),
    "syncthing": ("storage/syncthing", "syncthing"),
    "qbittorrent": ("media/qbittorrent", "qbittorrent"),
    "mularr": ("media/mularr", "mularr"),
    "tareas": ("cloud/tareas", "tareas"),
    "romm": ("gaming/romm", "romm/compose", "romm/.env"),
    "pbs": ("devops/pbs", "pbs"),
    "portainer-agent": ("devops/portainer/docker-nas", "portainer-agent"),
}
REPO = os.environ.get("DESPLIEGUE_REPO", "https://github.com/GuillePerales/homelab.git")
APPS = Path(os.environ.get("DESPLIEGUE_APPS", "/mnt/vault/apps"))
METRICAS = Path(os.environ.get("DESPLIEGUE_METRICAS", "/mnt/vault/cache/qbit-vigia/metrics"))
NTFY = os.environ.get("DESPLIEGUE_NTFY", "http://10.0.30.31/homelab-actualizaciones")
ESPERA = 300  # segundos para que arranque
ESTABLE = int(os.environ.get("DESPLIEGUE_ESTABLE", "20"))  # segundos sin reinicios para darlo por bueno
COPIAS = 2


def ejecutar(*orden, limite=600):
    r = subprocess.run(orden, capture_output=True, text=True, timeout=limite)
    if r.returncode:
        raise RuntimeError(f"{' '.join(orden)}: {r.stderr.strip()[-500:]}")
    return r


def compose(nombre, fichero, *args):
    return ejecutar("docker", "compose", "-p", nombre, "--project-directory", str(APPS / nombre), "-f", str(fichero), *args)


def validar(nombre, fichero):
    # Compose deja vacía una variable sin definir y sale con 0: el aviso cuenta como fallo
    if "variable is not set" in compose(nombre, fichero, "config", "--quiet").stderr:
        raise RuntimeError(f"faltan variables en {APPS / nombre / '.env'}")


def imagenes(nombre, fichero):
    """(imagen en marcha, imagen del compose nuevo). La primera vacía si no hay contenedor."""
    nueva = compose(nombre, fichero, "config", "--images").stdout.strip()
    r = subprocess.run(["docker", "inspect", "-f", "{{.Config.Image}}", nombre], capture_output=True, text=True)
    return r.stdout.strip() if r.returncode == 0 else "", nueva


def copiar_datos(nombre, patrones):
    destino = APPS / nombre / "copias" / time.strftime("%Y%m%d-%H%M%S")
    destino.mkdir(parents=True)
    ficheros = [f for p in patrones for f in (APPS / nombre).glob(p)]
    if not ficheros:
        raise RuntimeError(f"no hay nada que copiar en {APPS / nombre}: {patrones}")
    for f in ficheros:
        shutil.copy2(f, destino / f.name)
    for vieja in sorted(destino.parent.iterdir())[:-COPIAS]:
        shutil.rmtree(vieja)


def aplicar(nombre, datos, origen):
    carpeta = APPS / nombre
    nuevo = carpeta / "docker-compose.nuevo.yml"
    shutil.copyfile(origen, nuevo)
    nuevo.chmod(0o644)
    validar(nombre, nuevo)
    actual, siguiente = imagenes(nombre, nuevo)
    compose(nombre, nuevo, "pull", "--quiet")
    # Las bases de datos se copian con el servicio parado
    if datos and actual != siguiente:
        ejecutar("docker", "stop", nombre)
        try:
            copiar_datos(nombre, datos)
        except Exception:
            ejecutar("docker", "start", nombre)
            raise
    # Sustituye el enlace al clon del NAS (o el compose anterior) por un fichero normal
    final = carpeta / "docker-compose.yml"
    os.replace(nuevo, final)
    compose(nombre, final, "up", "-d", "--wait", "--wait-timeout", str(ESPERA))
    time.sleep(ESTABLE)
    estado = ejecutar("docker", "inspect", "-f", "{{.State.Status}} {{.RestartCount}}", nombre).stdout.strip()
    if estado != "running 0":
        raise RuntimeError(f"se reinicia o está parado ({estado}): mira docker logs {nombre}")


def avisar(titulo, texto, prioridad):
    pet = urllib.request.Request(NTFY, data=texto.encode(), headers={"Title": titulo, "Priority": str(prioridad)})
    try:
        urllib.request.urlopen(pet, timeout=15).close()
    except OSError as e:
        print(f"ntfy: {e}", file=sys.stderr)


def metricas(fallidos):
    # Mismos nombres que despliegue_local: las alertas de Prometheus valen también para el NAS
    destino = METRICAS / "despliegue_local.prom"
    tmp = destino.with_suffix(".tmp")
    tmp.write_text(
        f"despliegue_local_ultima_pasada_timestamp_seconds {int(time.time())}\n"
        f"despliegue_local_etiquetas_fallidas {fallidos}\n"
    )
    tmp.chmod(0o644)
    tmp.replace(destino)


def actualizar_clon(repo):
    if not repo.exists():
        ejecutar("git", "clone", "--quiet", "--branch", "main", REPO, str(repo))
    ejecutar("git", "-C", str(repo), "fetch", "--quiet", "origin", "main")
    ejecutar("git", "-C", str(repo), "checkout", "--quiet", "--force", "--detach", "origin/main")
    return ejecutar("git", "-C", str(repo), "rev-parse", "--short", "HEAD").stdout.strip()


def simular(base, repo):
    fallos = 0
    for nombre, s in SERVICIOS.items():
        origen = repo / "services/docker-compose" / s["ruta"] / "docker-compose.yml"
        try:
            validar(nombre, origen)
            actual, siguiente = imagenes(nombre, origen)
            print(f"== {nombre}\n  en marcha: {actual or 'sin contenedor'}\n  main:      {siguiente}")
            if s["datos"] and actual != siguiente:
                print(f"  copiaría:  {[f.name for p in s['datos'] for f in (APPS / nombre).glob(p)]}")
            r = compose(nombre, origen, "up", "-d", "--dry-run", "--pull", "never")
            print(r.stdout + r.stderr)
        except (RuntimeError, subprocess.TimeoutExpired) as e:
            fallos += 1
            print(f"== {nombre}: {e}")
    return 1 if fallos else 0


def deriva(repo):
    """Qué contenedores recrearía un up con el compose de main. No cambia nada."""
    todos = {n: (s["ruta"], n) for n, s in SERVICIOS.items()} | MANUALES
    distintos, sin_comprobar = [], []
    for nombre, (ruta, carpeta, *entorno) in todos.items():
        origen = repo / "services/docker-compose" / ruta / "docker-compose.yml"
        orden = [
            "docker", "compose", "-p", nombre, "--project-directory", str(APPS / carpeta),
            *(["--env-file", str(APPS / entorno[0])] if entorno else []),
            "-f", str(origen), "up", "-d", "--dry-run", "--pull", "never",
        ]
        try:
            r = subprocess.run(orden, capture_output=True, text=True, timeout=120)
            salida = r.stdout + r.stderr
            if "variable is not set" in salida:
                raise RuntimeError("faltan variables en el .env")
            # Con red compartida (Gluetun) el dry-run falla después de anunciar que recrearía
            if re.search(r"\b(Recreate|Creating|Create)\b", salida):
                distintos.append(nombre)
            elif r.returncode:
                raise RuntimeError(salida.strip()[-300:])
        except (RuntimeError, subprocess.TimeoutExpired) as e:
            print(f"{time.strftime('%F %T')} deriva {nombre}: {e}", file=sys.stderr)
            sin_comprobar.append(nombre)
    destino = METRICAS / "despliegue_local_deriva.prom"
    tmp = destino.with_suffix(".tmp")
    tmp.write_text(f"despliegue_local_deriva_etiquetas {len(distintos)}\n")
    tmp.chmod(0o644)
    tmp.replace(destino)
    if distintos or sin_comprobar:
        partes = [f"Distinto de main: {', '.join(distintos)}"] if distintos else []
        partes += [f"Sin comprobar: {', '.join(sin_comprobar)}"] if sin_comprobar else []
        print(f"{time.strftime('%F %T')} deriva: {'. '.join(partes)}")
        avisar("Deriva en nas-01", ". ".join(partes), 3)
    return 0


def main():
    base = Path(sys.argv[1])
    base.mkdir(mode=0o700, parents=True, exist_ok=True)
    cerrojo = open(base / "cerrojo", "w")
    try:
        # La comprobación de deriva espera a la pasada en curso; un despliegue no se amontona
        fcntl.flock(cerrojo, fcntl.LOCK_EX if "--deriva" in sys.argv else fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return 0  # la pasada anterior sigue en marcha
    repo = base / "homelab"
    commit = actualizar_clon(repo)
    if "--simular" in sys.argv:
        return simular(base, repo)
    if "--deriva" in sys.argv:
        return deriva(repo)

    fichero = base / "estado.json"
    estado = json.loads(fichero.read_text()) if fichero.exists() else {}
    hechos, fallos = [], []
    for nombre, s in SERVICIOS.items():
        origen = repo / "services/docker-compose" / s["ruta"] / "docker-compose.yml"
        huella = hashlib.sha256(origen.read_bytes()).hexdigest()
        # Un fallo no se reintenta hasta que cambie el compose (o se borre estado.json)
        if estado.get(nombre, {}).get("huella") == huella:
            continue
        try:
            aplicar(nombre, s["datos"], origen)
            hechos.append(nombre)
            bien = True
        except Exception as e:
            print(f"{time.strftime('%F %T')} {nombre}: {e}", file=sys.stderr)
            fallos.append(nombre)
            bien = False
        estado[nombre] = {"huella": huella, "bien": bien}
        fichero.write_text(json.dumps(estado))

    metricas(sum(1 for e in estado.values() if not e["bien"]))
    if fallos:
        avisar("Despliegue fallido en nas-01", f"{commit}: {', '.join(fallos)}. Ver /var/log/despliegue-nas.log", 4)
    if hechos:
        print(f"{time.strftime('%F %T')} {commit} desplegado: {', '.join(hechos)}")
        avisar("Desplegado en nas-01", f"{commit}: {', '.join(hechos)}", 2)
    return 1 if fallos else 0


if __name__ == "__main__":
    os.umask(0o022)
    sys.exit(main())
