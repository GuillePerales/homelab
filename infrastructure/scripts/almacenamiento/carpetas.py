#!/usr/bin/env python3
"""Cuánto ocupa cada categoría y cada título de la biblioteca, para el collector textfile.

Solo lee. Uso: carpetas.py <fichero.prom>. En nas-01 lo lanza una tarea cron diaria de TrueNAS.
"""
import os
import subprocess
import sys

BASE = "/mnt/tank"
# El orden importa: du cuenta una sola vez un fichero enlazado, en la primera categoría donde sale
CATEGORIAS = [
    ("Películas", "data/media/movies"),
    ("Series", "data/media/tv"),
    ("Música", "data/media/music"),
    ("Literatura", "media/literature"),
    ("Emulación", "media/games/emulation"),
    ("Juegos", "media/games"),
    ("Vídeos", "media/videos"),
    ("Fotos", "media/photos"),
    ("Torrents (fuera de la biblioteca)", "data/torrents"),
]
TITULOS = ("Películas", "Series")
MAXIMO = 20


def du(*argumentos):
    salida = subprocess.run(["du", "-B1", *argumentos], capture_output=True, check=True)
    lineas = salida.stdout.decode("utf-8", "replace").splitlines()
    return {ruta: int(tam) for tam, ruta in (linea.split("\t", 1) for linea in lineas)}


def escapar(texto):
    return texto.replace("\\", "\\\\").replace('"', '\\"')


def main(destino):
    presentes = [(n, os.path.join(BASE, r)) for n, r in CATEGORIAS if os.path.isdir(os.path.join(BASE, r))]
    totales = du("-s", *(ruta for _, ruta in presentes))
    lineas = [f'homelab_library_category_bytes{{category="{n}"}} {totales[r]}' for n, r in presentes if r in totales]
    titulos = []
    for nombre, ruta in presentes:
        if nombre in TITULOS:
            titulos += [(t, nombre, os.path.basename(c)) for c, t in du("-d1", ruta).items() if c != ruta]
    for tam, categoria, titulo in sorted(titulos, reverse=True)[:MAXIMO]:
        lineas.append(f'homelab_library_title_bytes{{category="{categoria}",title="{escapar(titulo)}"}} {tam}')
    temporal = destino + ".tmp"
    with open(temporal, "w", encoding="utf-8") as salida:
        salida.write("\n".join(lineas) + "\n")
    os.chmod(temporal, 0o644)
    os.replace(temporal, destino)


if __name__ == "__main__":
    main(sys.argv[1])
