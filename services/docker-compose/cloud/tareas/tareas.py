#!/usr/bin/env python3
"""Sirve por HTTP las tareas abiertas con fecha de un vault de Obsidian (solo lectura).

  GET /health · GET /tareas?dias=14 · GET /azar

/azar propone para hoy una receta (notas de `050 Cocina/Recetas`) y una película y una
serie de las tablas de la watchlist que ya estén en el homelab (columna Homelab con ✅).

Lee dos formatos: líneas `- [ ] #task … 📅 AAAA-MM-DD` (plugin Tasks) y notas con el
tag `tarea` (TaskNotes: seguimiento, fecha-limite o scheduled, prioridad).
Variables: VAULT (carpeta), OBSIDIAN_VAULT (nombre para los enlaces), PUERTO, HOST.
"""
import datetime as dt
import json
import os
import random
import re
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urlparse
from zoneinfo import ZoneInfo

TZ = ZoneInfo(os.environ.get("TZ", "Europe/Madrid"))
VAULT = Path(os.environ.get("VAULT", "/vault"))
NOMBRE = os.environ.get("OBSIDIAN_VAULT", "vault")
FUERA = {"900 Dev", "999 Archivo", "_Archivo", "Plantillas", "Claude"}

LINEA = re.compile(r"^\s*[-*] \[[ /]\] (.*#task\b.*)$")
FECHA = re.compile(r"📅\s*(\d{4}-\d{2}-\d{2})")


def limpiar(texto):
    """Deja el título legible: sin etiquetas, metadatos de Tasks ni sintaxis de enlaces."""
    texto = re.split(r"\s*(?:📅|⏳|🛫|🔁|➕|✅|❌|🆔|⛔|🏁)", texto)[0]
    texto = re.sub(r"[🔺⏫🔼🔽⏬]|#[\w/-]+|\*\*|`", "", texto)
    texto = re.sub(r"\[\[([^\]|]*\|)?([^\]]*)\]\]", r"\2", texto)
    texto = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", texto)
    return " ".join(texto.split())


def campo(cabecera, nombre):
    m = re.search(rf"^{nombre}:[ \t]*[\"']?([^\"'\n]*)", cabecera, re.M)
    return m.group(1).strip() if m else ""


def es_tarea(cabecera):
    m = re.search(r"^tags:(.*(?:\n[ \t]*-.*)*)", cabecera, re.M)
    return bool(m) and "tarea" in re.findall(r"[\w/-]+", m.group(1))


def enlace(ruta):
    return f"obsidian://open?vault={quote(NOMBRE)}&file={quote(ruta.with_suffix('').as_posix())}"


def tareas_de(texto, ruta):
    """(fecha, prioridad, título) de cada tarea abierta y con fecha de una nota."""
    partes = texto.split("\n---", 1)
    if texto.startswith("---") and len(partes) == 2 and es_tarea(partes[0]):
        cab = partes[0]
        fecha = (campo(cab, "fecha-limite") or campo(cab, "scheduled"))[:10]
        if fecha and campo(cab, "seguimiento") != "completado":
            yield fecha, campo(cab, "prioridad") or "P3", ruta.stem
    codigo = False
    for linea in texto.splitlines():
        if linea.lstrip().startswith("```"):
            codigo = not codigo
        m = None if codigo else LINEA.match(linea)
        f = m and FECHA.search(m.group(1))
        if f:
            p = re.search(r"#task/(P[1-3])", m.group(1))
            yield f.group(1), p.group(1) if p else "P3", limpiar(m.group(1))


def leer(dias, hoy=None):
    hoy = hoy or dt.datetime.now(TZ).date()
    grupos = {"vencidas": [], "hoy": [], "proximas": []}
    for fichero in VAULT.rglob("*.md"):
        ruta = fichero.relative_to(VAULT)
        if any(p in FUERA or p.startswith(".") for p in ruta.parts[:-1]):
            continue
        for fecha, prioridad, titulo in tareas_de(fichero.read_text(encoding="utf8", errors="replace"), ruta):
            try:
                quedan = (dt.date.fromisoformat(fecha) - hoy).days
            except ValueError:
                continue
            if quedan > dias:
                continue
            grupo = "vencidas" if quedan < 0 else "hoy" if quedan == 0 else "proximas"
            grupos[grupo].append({"titulo": titulo, "fecha": fecha, "prioridad": prioridad, "url": enlace(ruta)})
    for lista in grupos.values():
        lista.sort(key=lambda t: (t["fecha"], t["prioridad"], t["titulo"]))
    return grupos


# familias de receta que sirven como comida (fuera cócteles, bases, postres y acompañamientos)
COMIDAS = ("arroz", "guiso", "pasta", "plato", "proteina", "saludable")
TABLAS = {"pelicula": "120 Ocio/Peliculas/Peliculas.md", "serie": "120 Ocio/Series/Series.md"}


def en_homelab(texto):
    """Filas `| [Título](url) | año | … |` cuya columna Homelab lleva ✅."""
    columna = None
    for linea in texto.splitlines():
        celdas = [x.strip() for x in linea.strip().strip("|").split("|")]
        if not linea.startswith("|"):
            columna = None
        elif "Homelab" in celdas:
            columna = celdas.index("Homelab")
        elif columna is not None and len(celdas) > columna and "✅" in celdas[columna]:
            m = re.match(r"\[(.+?)\]\((https?://[^)]+)\)", celdas[0])
            yield {"titulo": m.group(1) if m else limpiar(celdas[0]), "url": m.group(2) if m else "",
                   "detalle": celdas[1]}


def azar(hoy=None):
    """Una propuesta de cada tipo; la semilla es la fecha, así no cambia en todo el día."""
    dado = random.Random((hoy or dt.datetime.now(TZ).date()).isoformat())
    recetas = [{"titulo": f.stem, "url": enlace(f.relative_to(VAULT)), "detalle": familia}
               for familia in COMIDAS
               for f in sorted((VAULT / "050 Cocina/Recetas" / familia).glob("*.md"))]
    grupos = {"receta": recetas}
    for tipo, ruta in TABLAS.items():
        nota = VAULT / ruta
        grupos[tipo] = list(en_homelab(nota.read_text(encoding="utf8"))) if nota.is_file() else []
    return {tipo: dado.choice(lista) if lista else None for tipo, lista in grupos.items()}


class Handler(BaseHTTPRequestHandler):
    def _json(self, codigo, cuerpo):
        datos = json.dumps(cuerpo, ensure_ascii=False).encode("utf8")
        self.send_response(codigo)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(datos)))
        self.end_headers()
        self.wfile.write(datos)

    def do_GET(self):
        url = urlparse(self.path)
        if url.path == "/health":
            ok = VAULT.is_dir()
            self._json(200 if ok else 500, {"ok": ok})
        elif url.path == "/azar":
            try:
                self._json(200, azar())
            except Exception as e:  # noqa: BLE001 — devolver un motivo genérico al cliente
                print(f"error: {e!r}", file=sys.stderr, flush=True)
                self._json(500, {"error": "fallo al leer el vault, ver el log"})
        elif url.path == "/tareas":
            try:
                dias = int(parse_qs(url.query).get("dias", ["14"])[0])
                self._json(200, leer(max(0, min(dias, 60))))
            except Exception as e:  # noqa: BLE001 — devolver un motivo genérico al cliente
                print(f"error: {e!r}", file=sys.stderr, flush=True)
                self._json(500, {"error": "fallo al leer las tareas, ver el log"})
        else:
            self._json(404, {"error": "no existe"})

    def log_message(self, fmt, *args):
        print("http", fmt % args, flush=True)


if __name__ == "__main__":
    ThreadingHTTPServer((os.environ.get("HOST", "0.0.0.0"), int(os.environ.get("PUERTO", "8080"))), Handler).serve_forever()
