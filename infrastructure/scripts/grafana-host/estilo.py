#!/usr/bin/env python3
"""Cabeceras y secciones comunes de los dashboards que no se generan enteros.

    python3 infrastructure/scripts/grafana-host/estilo.py

Solo cambia disposición y formato (no consultas), y se puede repetir. Reglas: el color queda para el
estado; los totales van en neutro; lo que cambia en vivo lleva su curva; los porcentajes, medidor.
Los paneles se buscan por su título.
"""
import json
import pathlib

DIR = pathlib.Path(__file__).resolve().parents[2] / "ansible/roles/grafana/files/dashboards"


def pasos(*p):
    return {"mode": "absolute", "steps": [{"color": c, "value": v} for v, c in p]}


AZUL = pasos((None, "blue"))
OK = pasos((None, "green"))
MALO = pasos((None, "green"), (1, "red"))
OJO = pasos((None, "green"), (1, "orange"))
TEMPERATURA = pasos((None, "green"), (70, "orange"), (85, "red"))
CARGA = pasos((None, "green"), (70, "orange"), (90, "red"))


# ── Formatos ────────────────────────────────────────────────────────────────────
def _stat(p, pasos_, **opciones):
    d = p["fieldConfig"]["defaults"]
    d["thresholds"] = pasos_
    d["color"] = {"mode": "thresholds"}
    p["type"] = "stat"
    p["fieldConfig"]["overrides"] = []
    antes = p.get("options", {})
    # textMode y los campos elegidos dicen qué se enseña (p. ej. la versión, que va en una etiqueta)
    p["options"] = {"reduceOptions": antes.get("reduceOptions") or {"calcs": ["lastNotNull"]},
                    **({"textMode": antes["textMode"]} if "textMode" in antes else {}),
                    "justifyMode": "center", **opciones}
    # Un tamaño de texto puesto a mano en el JSON (las cifras de los dos PBS, #224) se respeta
    if "text" in antes:
        p["options"]["text"] = antes["text"]


def _rango(p, si):
    for t in p["targets"]:
        t.update(instant=not si, range=si)


def cifra(p, color="text"):
    _stat(p, pasos((None, color)), colorMode="value", graphMode="none")


def curva(p, color="green"):
    _stat(p, pasos((None, color)), colorMode="value", graphMode="area")
    _rango(p, True)


def estado(p, pasos_=OK):
    _stat(p, pasos_, colorMode="background", graphMode="none", text={"valueSize": 34})


def semaforo(pasos_):
    def f(p):
        _stat(p, pasos_, colorMode="value", graphMode="none")
    return f


def medidor(pasos_=CARGA, maximo=None):
    def f(p):
        d = p["fieldConfig"]["defaults"]
        _stat(p, pasos_, showThresholdMarkers=True)
        p["type"] = "gauge"
        d["min"] = 0
        d["max"] = maximo or (1 if d.get("unit") == "percentunit" else 100)
        _rango(p, False)
    return f


# ── Disposición ─────────────────────────────────────────────────────────────────
def pisa(a, b):
    return a["x"] < b["x"] + b["w"] and b["x"] < a["x"] + a["w"]


def disponer(d, cabecera, secciones):
    """cabecera: {título: (x, y, w, h, formato)}. secciones: {título del primer panel: nombre}."""
    paneles = [p for p in d["panels"] if not (p["type"] == "row" and p["title"] in secciones.values())]
    por_titulo = {p["title"]: p for p in paneles}
    arriba = []
    for titulo, (x, y, w, h, formato) in cabecera.items():
        p = por_titulo[titulo]
        p["gridPos"] = {"x": x, "y": y, "w": w, "h": h}
        formato(p)
        arriba.append(p)
    fondo = max(p["gridPos"]["y"] + p["gridPos"]["h"] for p in arriba)
    # El resto sube o baja hasta apoyarse en lo que tiene encima, sin cambiar de columna
    puestos = []
    for p in sorted((p for p in paneles if p not in arriba), key=lambda p: (p["gridPos"]["y"], p["gridPos"]["x"])):
        g = p["gridPos"]
        g["y"] = max([fondo] + [q["y"] + q["h"] for q in puestos if pisa(q, g)])
        puestos.append(g)
    paneles.sort(key=lambda p: (p["gridPos"]["y"], p["gridPos"]["x"]))
    for titulo, nombre in secciones.items():
        y = por_titulo[titulo]["gridPos"]["y"]
        for p in paneles:
            if p["gridPos"]["y"] >= y:
                p["gridPos"]["y"] += 1
        paneles.append({"type": "row", "title": nombre, "collapsed": False, "panels": [],
                        "gridPos": {"x": 0, "y": y, "w": 24, "h": 1}})
    paneles.sort(key=lambda p: (p["gridPos"]["y"], p["gridPos"]["x"]))
    usados = {p["id"] for p in paneles if "id" in p}
    libre = max(usados, default=0)
    for p in paneles:
        if "id" not in p:
            libre += 1
            p["id"] = libre
    d["panels"] = paneles
    return d


def franja(titulos_formatos, y=0, h=3):
    """Reparte contadores de estado en una fila."""
    w = 24 // len(titulos_formatos)
    return {t: (i * w, y, w, h, f) for i, (t, f) in enumerate(titulos_formatos)}


def fila_de(titulos_formatos, y, h, x=0, ancho=24):
    w = ancho // len(titulos_formatos)
    return {t: (x + i * w, y, w, h, f) for i, (t, f) in enumerate(titulos_formatos)}


# Paneles que cambian de formato sin moverse de su sitio
EN_SITIO = {
    "claude-code": {t: cifra for t in ("Líneas de código (rango)", "Commits (rango)", "Pull requests (rango)",
                                       "Ediciones aceptadas (rango)")},
    "homelab-proxmox": {"PBS responde": lambda p: estado(p, pasos((None, "red"), (1, "green"))),
                        "Datastore usado": medidor(), "Copias guardadas": cifra,
                        "Espacio libre en PBS": cifra, "Versión de PBS": cifra},
    "pc-gaming": {"Estado SMART": lambda p: estado(p, pasos((None, "red"), (1, "green"))),
                  "Tiempo encendido (días)": cifra, "Espacio libre total": cifra},
}


# ── Cada dashboard ──────────────────────────────────────────────────────────────
DASHBOARDS = {
    "claude-code": ({
        "Coste estimado (rango)": (0, 0, 5, 8, lambda p: cifra(p, "green")),
        "Tokens gastados (rango)": (5, 0, 5, 4, cifra),
        "Tiempo activo (rango)": (10, 0, 5, 4, cifra),
        "Sesiones en el rango": (15, 0, 5, 4, cifra),
        "Sesiones activas (últimos 5 min)": (20, 0, 4, 4, lambda p: estado(p, AZUL)),
        **fila_de([("Entrada nueva (rango)", cifra), ("Salida (rango)", cifra), ("Caché leída (rango)", cifra),
                   ("Caché escrita (rango)", cifra)], 4, 4, 5, 16),
        "Caché leída sobre la entrada total": (21, 4, 3, 4, medidor(pasos((None, "blue")))),
    }, {"Sesiones a lo largo del tiempo": "Sesiones", "Tokens por minuto y tipo": "Tokens y coste",
        "Sesiones del rango (acumulado de cada una)": "Detalle"}),
    "homelab-contenedores": ({
        **franja([("Contenedores", lambda p: estado(p, AZUL)),
                  ("Arrancados en la última hora", lambda p: estado(p, OJO)),
                  ("OOM kills en el periodo", lambda p: estado(p, MALO))]),
        **fila_de([("RAM total", curva), ("CPU total (núcleos)", curva), ("Escritura a disco", curva)], 3, 5),
        **fila_de([("RAM del host", cifra), ("Núcleos del host", cifra), ("Suma de límites de RAM", cifra),
                   ("Disco de los contenedores", cifra)], 8, 4),
    }, {"CPU por contenedor (núcleos, top 10)": "Consumo", "Uso y límites por contenedor": "Detalle"}),
    "homelab-proxmox": ({
        **franja([("Quórum del clúster", estado), ("Nodos arriba", lambda p: estado(p, AZUL)),
                  ("VM y CT en marcha", lambda p: estado(p, AZUL)),
                  ("VM y CT parados", lambda p: estado(p, AZUL)),
                  ("Sin tarea de copia", lambda p: estado(p, OJO)),
                  ("Versión de Proxmox", lambda p: estado(p, AZUL))]),
        "Disco local ocupado": (0, 3, 4, 6, medidor()),
        **fila_de([("RAM del clúster", cifra), ("RAM en uso", curva), ("RAM asignada a VM y CT", cifra),
                   ("Disco local total", cifra), ("Disco local usado", curva)], 3, 6, 4, 20),
    }, {"VM y CT": "VM y CT", "Almacenamientos": "Almacenamiento",
        "CPU de cada nodo según Proxmox (%)": "Nodos", "PBS responde": "Copias de seguridad (PBS)"}),
    "homelab-http": ({
        **fila_de([("Servicios sondeados", lambda p: estado(p, AZUL)), ("Respondiendo", estado),
                   ("Sin respuesta", lambda p: estado(p, MALO))], 0, 5, 0, 12),
        **fila_de([("Latencia mediana", curva), ("Latencia máxima", lambda p: curva(p, "blue")),
                   ("Certificado más próximo a caducar",
                    semaforo(pasos((None, "red"), (14, "orange"), (30, "green"))))], 0, 5, 12, 12),
    }, {"Estado de cada servicio": "Estado", "Latencia por servicio": "Latencia y certificados"}),
    "homelab-torrents": ({
        **franja([("Torrents", lambda p: estado(p, AZUL)), ("Compartiendo", lambda p: estado(p, AZUL)),
                  ("En cola para subir", lambda p: estado(p, OJO)),
                  ("Conectable", lambda p: estado(p, pasos((None, "red"), (1, "green")))),
                  ("Current Seeders", lambda p: estado(p, AZUL)),
                  ("Current Leechers", lambda p: estado(p, AZUL))]),
        "Velocidad de bajada": (0, 3, 6, 5, curva),
        "Velocidad de subida": (6, 3, 6, 5, lambda p: curva(p, "blue")),
        **fila_de([("Ratio global", cifra), ("Descarga total", cifra), ("Subida total", cifra)], 3, 5, 12, 12),
    }, {"Por tracker": "Trackers y torrents", "Velocidad global": "Evolución",
        "Reinicios de VPN de Gluetun por hora": "VPN"}),
    "pc-gaming": ({
        "GPU uso": (0, 0, 4, 6, medidor()),
        "VRAM usada": (4, 0, 4, 6, medidor()),
        "CPU uso": (8, 0, 4, 6, medidor()),
        "GPU temperatura": (12, 0, 4, 6, medidor(TEMPERATURA, 100)),
        "CPU temperatura (Tctl)": (16, 0, 4, 6, medidor(TEMPERATURA, 100)),
        "GPU consumo": (20, 0, 4, 6, curva),
    }, {"FPS del juego": "Juego", "Última partida cerrada": "Partidas", "Consumo sobre el límite": "Límite de la GPU",
        "GPU: uso y memoria": "GPU y CPU", "Red: tráfico total": "Red y disco",
        "NVMe temperatura (SMART)": "Estado del NVMe"}),
    "homelab-vulnerabilidades": ({
        "CRITICAL con arreglo": (0, 0, 6, 6, lambda p: estado(p, MALO)),
        "HIGH con arreglo": (6, 0, 6, 6, lambda p: estado(p, OJO)),
        "Imágenes escaneadas": (12, 0, 6, 3, cifra),
        "Sin escanear": (18, 0, 6, 3, semaforo(OJO)),
        "Hosts sin datos": (12, 3, 6, 3, semaforo(MALO)),
        "Último escaneo": (18, 3, 6, 3, semaforo(pasos((None, "green"), (691200, "orange")))),
    }, {"Imágenes con más CRITICAL": "Peores imágenes", "Evolución de CRITICAL": "Evolución",
        "Todas las imágenes": "Detalle"}),
}


def aplicar():
    for nombre, (cabecera, secciones) in DASHBOARDS.items():
        ruta = DIR / f"{nombre}.json"
        d = json.loads(ruta.read_text())
        # «Sin escanear» es a la vez una cifra y una tabla: la cabecera es la cifra
        tablas = [p for p in d["panels"] if p["type"] == "table" and p["title"] == "Sin escanear"]
        for p in tablas:
            p["title"] = "Imágenes sin escanear"
        disponer(d, cabecera, secciones)
        for p in d["panels"]:
            if p["title"] in EN_SITIO.get(nombre, {}):
                EN_SITIO[nombre][p["title"]](p)
        ruta.write_text(json.dumps(d, indent=2, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    aplicar()
