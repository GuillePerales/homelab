#!/usr/bin/env python3
"""Etiqueta los libros nuevos de Calibre-Web NextGen. Corre en el host, como root.

Uso: calibre-etiquetas.py CARPETA_DE_ESTADO [--sembrar | --simular]

Comprueba que se pueda escribir, lanza dentro.py en el contenedor y guarda el estado.
"""
import datetime
import fcntl
import json
import os
import shutil
import subprocess
import sys
import urllib.request
from pathlib import Path

CONTENEDOR = os.environ.get("ETIQUETAS_CONTENEDOR", "calibre-web-automated")
BIBLIOTECA = Path(os.environ.get("ETIQUETAS_BIBLIOTECA", "/mnt/tank/media/ebooks"))
NTFY = os.environ.get("ETIQUETAS_NTFY", "http://10.0.30.31/homelab-actualizaciones")
DENTRO = "/tmp/etiquetas"
AQUI = Path(__file__).resolve().parent
COPIAS = 7


def docker(*args):
    return subprocess.run(["docker", *args], check=True, capture_output=True, text=True, timeout=900).stdout


def motivo_para_esperar():
    estado = docker("inspect", "-f", "{{.State.Status}} {{if .State.Health}}{{.State.Health.Status}}{{end}}", CONTENEDOR)
    if estado.split() != ["running", "healthy"]:
        return f"el contenedor está {estado.strip()}"
    ingesta = BIBLIOTECA / "ingest"
    if ingesta.is_dir() and any(f.is_file() and not f.name.startswith(".") for f in ingesta.rglob("*")):
        return "hay ficheros en la carpeta de ingesta"
    return None


def avisar(titulo, texto, prioridad=3):
    pet = urllib.request.Request(NTFY, data=texto.encode(), headers={"Title": titulo, "Priority": str(prioridad)})
    try:
        urllib.request.urlopen(pet, timeout=15)
    except OSError as e:
        print(f"ntfy: {e}", file=sys.stderr)


def ejecutar(estado_dir, modo):
    estado = estado_dir / "estado.json"
    if not estado.exists():
        if modo != "sembrar":
            raise RuntimeError(f"no existe {estado}: ejecutar antes con --sembrar")
        estado.write_text("[]", encoding="utf-8")
    dueno = os.stat(BIBLIOTECA / "metadata.db")
    usuario = f"{dueno.st_uid}:{dueno.st_gid}"

    docker("exec", CONTENEDOR, "rm", "-rf", DENTRO)
    docker("exec", "-u", usuario, CONTENEDOR, "mkdir", "-p", f"{DENTRO}/config")
    for origen in (AQUI / "dentro.py", AQUI / "vocabulario.json", estado):
        docker("cp", str(origen), f"{CONTENEDOR}:{DENTRO}/{origen.name}")
    docker("exec", CONTENEDOR, "sh", "-c", f"chmod 644 {DENTRO}/*.py {DENTRO}/*.json")
    print(docker("exec", "-u", usuario, "-e", "HOME=/tmp", "-e", f"CALIBRE_CONFIG_DIRECTORY={DENTRO}/config",
                 CONTENEDOR, "calibre-debug", "-e", f"{DENTRO}/dentro.py", "--",
                 DENTRO, "/calibre-library", modo), end="")
    salida = estado_dir / "salida.json"
    docker("cp", f"{CONTENEDOR}:{DENTRO}/salida.json", str(salida))
    resultado = json.loads(salida.read_text(encoding="utf-8"))
    salida.unlink()

    cambios = resultado["cambios"]
    for c in cambios:
        print(f"{c['id']} {c['titulo']}: {', '.join(c['antes']) or '-'} -> {', '.join(c['ahora'])}")
    if modo == "simular":
        print(f"simulación: {len(cambios)} libros nuevos, nada escrito")
        return
    ahora = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    if cambios:
        copias = estado_dir / "copias"
        copias.mkdir(exist_ok=True)
        docker("cp", f"{CONTENEDOR}:{DENTRO}/copia.db", str(copias / f"metadata-{ahora}.db"))
        for vieja in sorted(copias.glob("metadata-*.db"))[:-COPIAS]:
            vieja.unlink()
        with open(estado_dir / "registro.jsonl", "a", encoding="utf-8") as f:
            for c in cambios:
                f.write(json.dumps({"cuando": ahora, **c}, ensure_ascii=False) + "\n")
    nuevo = estado_dir / "estado.tmp"
    nuevo.write_text(json.dumps(resultado["procesados"]), encoding="utf-8")
    shutil.move(nuevo, estado)
    if modo == "sembrar":
        print(f"sembrado: {len(resultado['procesados'])} libros dados por procesados")
    elif cambios:
        dudosos = sum("Por revisar" in c["ahora"] for c in cambios)
        lineas = [f"- {c['titulo']}: {', '.join(c['ahora'])}" for c in cambios[:15]]
        avisar(f"Calibre: {len(cambios)} libros etiquetados ({dudosos} por revisar)", "\n".join(lineas))


def main(argv):
    opciones = {"--sembrar": "sembrar", "--simular": "simular"}
    if len(argv) not in (1, 2) or (len(argv) == 2 and argv[1] not in opciones):
        print(__doc__, file=sys.stderr)
        return 2
    estado_dir = Path(argv[0])
    estado_dir.mkdir(parents=True, exist_ok=True)
    modo = opciones[argv[1]] if len(argv) == 2 else "aplicar"
    with open(estado_dir / "bloqueo", "w") as cerrojo:
        try:
            fcntl.flock(cerrojo, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return 0
        try:
            motivo = motivo_para_esperar()
            if motivo:
                print(f"se deja para la próxima: {motivo}")
                return 0
            ejecutar(estado_dir, modo)
        except (subprocess.SubprocessError, OSError, RuntimeError, ValueError) as e:
            detalle = getattr(e, "stderr", None) or str(e)
            print(detalle, file=sys.stderr)
            avisar("Calibre: fallo al etiquetar", detalle[-800:], 4)
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
