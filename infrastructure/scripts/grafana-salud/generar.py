#!/usr/bin/env python3
"""Genera los dashboards de Grafana «Salud · Body Ops» y «Salud · Sesión» con las métricas del Garmin.

Los datos los sirve el servicio salud (GET /grafana/TABLA) y Grafana los lee con el plugin Infinity.
Diseño inspirado en Body Ops, de Marrow Health (MIT):
https://github.com/MarrowHealth/built-with-marrow/tree/main/projects/body-ops

Uso: python3 infrastructure/scripts/grafana-salud/generar.py
Después, relanzar el rol grafana (los dashboards no se editan en la interfaz).
"""
import json
from pathlib import Path

CARPETA = Path(__file__).resolve().parents[2] / "ansible/roles/grafana/files/dashboards"
DS = {"type": "yesoreyeram-infinity-datasource", "uid": "salud"}
VIOLETA, AZUL, TURQUESA, AMBAR, CORAL, VERDE, GRIS = (
    "#7c5cff", "#3b82f6", "#22c3b5", "#f5a524", "#ff5d73", "#4ade80", "#8b93a7")
ANIO = "365d"

paneles = []
y = 0


def color(c):
    return {"mode": "fixed", "fixedColor": c}


def consulta(tabla, campos, texto=False):
    """campos: {columna de la tabla: nombre de la serie}."""
    return [{
        "refId": "A", "datasource": DS, "type": "json", "source": "url", "parser": "backend", "format": "table",
        "url": f"/grafana/{tabla}?desde=${{__from}}&hasta=${{__to}}", "url_options": {"method": "GET"},
        "root_selector": "", "filters": [],
        "columns": [{"selector": "t", "text": "Hora", "type": "timestamp_epoch"}]
                   + [{"selector": k, "text": v, "type": "string" if texto else "number"} for k, v in campos.items()],
    }]


def anadir(p, x, w, h, desde=None):
    p["id"] = len(paneles) + 1
    p.setdefault("datasource", DS)
    p["gridPos"] = {"x": x, "y": y, "w": w, "h": h}
    if desde:
        p["timeFrom"] = desde
    p.setdefault("fieldConfig", {"defaults": {}, "overrides": []})["defaults"].setdefault("noValue", "Sin datos")
    paneles.append(p)


def bajar(h):
    global y
    y += h


def fila(titulo):
    paneles.append({"type": "row", "title": titulo, "id": len(paneles) + 1, "collapsed": False, "panels": [],
                    "gridPos": {"x": 0, "y": y, "w": 24, "h": 1}})
    bajar(1)


def cifra(titulo, campo, unidad, c, x, desc, decimales=0):
    anadir({"type": "stat", "title": titulo, "description": desc, "hideTimeOverride": True, "targets": consulta("dias", {campo: titulo}),
            "fieldConfig": {"defaults": {"unit": unidad, "decimals": decimales, "color": color(c)}, "overrides": []},
            "options": {"reduceOptions": {"calcs": ["lastNotNull"], "fields": "", "values": False},
                        "graphMode": "area", "colorMode": "value", "textMode": "value", "justifyMode": "center",
                        "wideLayout": True}}, x, 4, 5, "30d")


def series(titulo, tabla, campos, x, w, h, unidad="none", dibujo="line", apilar=False, relleno=0, desde=ANIO,
           desc="", leyenda=True, extra=None, defecto=None, decimales=None, puntos="never"):
    """campos: {columna: (nombre, color)}; extra: {nombre: [propiedades]} para ajustes de una serie."""
    d = {"unit": unidad, "custom": {
        "drawStyle": dibujo, "fillOpacity": relleno, "lineWidth": 0 if dibujo == "bars" else 2,
        "showPoints": puntos, "pointSize": 5, "spanNulls": False, "barAlignment": 1 if dibujo == "bars" else 0,
        "stacking": {"mode": "normal" if apilar else "none", "group": "A"},
        "gradientMode": "opacity" if relleno and dibujo == "line" else "none"}, **(defecto or {})}
    if decimales is not None:
        d["decimals"] = decimales
    anadir({"type": "timeseries", "title": titulo, "description": desc,
            "targets": consulta(tabla, {k: n for k, (n, _) in campos.items()}),
            # Infinity devuelve las columnas por orden alfabético: aquí recuperan el orden de campos (apilado y leyenda)
            "transformations": [{"id": "organize", "options": {"indexByName": {
                n: i for i, n in enumerate(["Hora", *(n for n, _ in campos.values())])}}}],
            "fieldConfig": {"defaults": d, "overrides": [
                {"matcher": {"id": "byName", "options": n},
                 "properties": [{"id": "color", "value": color(c)}, *(extra or {}).get(n, [])]}
                for n, c in campos.values()]},
            "options": {"legend": {"showLegend": leyenda, "displayMode": "list", "placement": "bottom"},
                        "tooltip": {"mode": "multi", "sort": "none"}}}, x, w, h, desde)


# ── Cabecera ──────────────────────────────────────────────────────────────────

anadir({"type": "text", "title": "", "transparent": True, "datasource": None, "options": {
    "mode": "markdown", "content": "# Body Ops\nCorazón, sueño, movimiento y entrenamiento con los datos del Garmin. "
    "Los huecos son días sin reloj."}}, 0, 18, 4)
anadir({"type": "stat", "title": "Último día con datos", "transparent": True, "targets": [{
    **consulta("dias", {})[0], "url": "/estado",
    "columns": [{"selector": "ultimo_dia", "text": "Último día", "type": "string"}]}],
    "fieldConfig": {"defaults": {"color": color(GRIS)}, "overrides": []},
    "options": {"reduceOptions": {"calcs": ["lastNotNull"], "fields": "/.*/", "values": False}, "graphMode": "none",
                "colorMode": "value", "textMode": "value", "justifyMode": "center", "text": {"valueSize": 28}}},
       18, 6, 4)
bajar(4)

# ── Cifras ────────────────────────────────────────────────────────────────────

fila("Último dato, con los 30 días anteriores")
ULT = "Último valor disponible en los 30 días anteriores: puede no ser de hoy (ver «Último día con datos»)."
cifra("Sueño", "sueno_h", "suffix: h", VIOLETA, 0, ULT, 1)
cifra("HRV", "hrv", "suffix: ms", TURQUESA, 4, ULT)
cifra("FC en reposo", "fc_reposo", "suffix: ppm", CORAL, 8, ULT)
cifra("Pasos", "pasos", "none", AZUL, 12, ULT)
cifra("Body Battery máximo", "body_battery_max", "none", VERDE, 16, ULT)
cifra("Estrés medio", "estres", "none", AMBAR, 20, ULT)
bajar(5)

# ── Detalle: sigue el selector de tiempo del dashboard (48 h por defecto) ─────

fila("Detalle del periodo elegido arriba (48 horas por defecto)")
series("Frecuencia cardiaca", "fc", {"fc": ("FC", CORAL)}, 0, 24, 8, "suffix: ppm", relleno=15, desde=None,
       leyenda=False, desc="Una lectura cada 2 minutos; en periodos de más de 8 días, la media de cada hora.")
bajar(8)
TRAMOS = {"Sueño": VIOLETA, "Correr": CORAL, "Fuerza": AMBAR, "Bici": AZUL, "Caminar": VERDE, "Otros": GRIS}
anadir({"type": "state-timeline", "title": "Sueño y entrenamientos", "targets":
        consulta("tramos", {"sueno": "Sueño", "entreno": "Entreno"}, texto=True),
        "fieldConfig": {"defaults": {"color": color(GRIS), "custom": {"fillOpacity": 85, "lineWidth": 0, "spanNulls": False},
                                     "mappings": [{"type": "value", "options": {
                                         k: {"color": c, "index": i, "text": k} for i, (k, c) in enumerate(TRAMOS.items())}}]},
                        "overrides": []},
        "options": {"showValue": "auto", "mergeValues": True, "rowHeight": 0.8, "legend": {"showLegend": False},
                    "tooltip": {"mode": "single"}}}, 0, 24, 5)
bajar(5)

# ── El año ────────────────────────────────────────────────────────────────────

fila("El año")
anadir({"type": "heatmap", "title": "FC por hora del día", "targets":
        consulta("fc_horas", {f"h{h:02d}": f"{h:02d}" for h in range(24)}),
        "description": "Cada columna es un día y cada fila una hora (medianoche abajo). Más claro, más pulsaciones.",
        "fieldConfig": {"defaults": {"unit": "suffix: ppm"}, "overrides": []},
        "options": {"calculate": False, "rowsFrame": {"layout": "unknown"}, "cellGap": 0,
                    "yAxis": {"axisPlacement": "left", "reverse": False, "axisLabel": "Hora"},
                    "cellValues": {"unit": "suffix: ppm", "decimals": 0},
                    "color": {"mode": "scheme", "scheme": "Magma", "steps": 64, "exponent": 0.5, "reverse": False,
                              "min": 45, "max": 120},
                    "legend": {"show": True}, "tooltip": {"mode": "single", "yHistogram": False}}}, 0, 24, 10, ANIO)
bajar(10)
series("Fases del sueño por noche", "dias", {
    "profundo_h": ("Profundo", VIOLETA), "ligero_h": ("Ligero", AZUL), "rem_h": ("REM", TURQUESA),
    "despierto_h": ("Despierto", AMBAR)}, 0, 12, 9, "suffix: h", "bars", True, 85, decimales=1)
# Horas en una escala corrida (23,5 = 23:30; 31 = 07:00): con unidades de tiempo, Grafana las movería de zona
RELOJ = [{"type": "range", "options": {"from": h + m / 60, "to": h + (m + 5) / 60 - 0.0001,
                                       "result": {"text": f"{h % 24:02d}:{m:02d}"}}}
         for h in range(12, 48) for m in range(0, 60, 5)]
series("Cuándo me dormí y me desperté", "dias", {"despertar": ("Despertar", AMBAR), "dormir": ("Dormir", VIOLETA)},
       12, 12, 9, dibujo="points", puntos="always", defecto={"mappings": RELOJ}, decimales=1)
bajar(9)
series("FC en reposo y HRV, media de 7 días", "dias", {
    "fc_reposo_7d": ("FC en reposo (ppm)", CORAL), "hrv_7d": ("HRV (ms)", TURQUESA)}, 0, 12, 8,
       extra={"HRV (ms)": [{"id": "custom.axisPlacement", "value": "right"}]},
       desc="Media de los días con datos; hacen falta al menos 3 de los 7.")
BARRAS = [{"id": "custom.drawStyle", "value": "bars"}, {"id": "custom.lineWidth", "value": 0},
          {"id": "custom.fillOpacity", "value": 55}, {"id": "custom.barAlignment", "value": 1}]
series("Pasos por día", "dias", {"pasos": ("Pasos", AZUL), "pasos_7d": ("Media de 7 días", AMBAR)}, 12, 12, 8,
       extra={"Pasos": BARRAS})
bajar(8)
series("Minutos de ejercicio por día", "dias", {"ejercicio_min": ("Ejercicio", VERDE)}, 0, 8, 8, "suffix: min", "bars",
       relleno=70, leyenda=False, desc="Duración de las actividades grabadas con el reloj.")
series("Kcal activas por día", "dias", {"kcal_activas": ("Kcal activas", CORAL)}, 8, 8, 8, "suffix: kcal", "bars",
       relleno=70, leyenda=False)
series("Body Battery y estrés, media de 7 días", "dias", {
    "body_battery_max_7d": ("Body Battery máximo", VERDE), "body_battery_min_7d": ("Body Battery mínimo", AZUL),
    "estres_7d": ("Estrés medio", AMBAR)}, 16, 8, 8, defecto={"min": 0, "max": 100})
bajar(8)

# ── Entrenamiento ─────────────────────────────────────────────────────────────

fila("Entrenamiento por semana")
series("Minutos por tipo", "semanas", {
    "min_correr": ("Correr", CORAL), "min_fuerza": ("Fuerza", AMBAR), "min_bici": ("Bici", AZUL),
    "min_caminar": ("Caminar", VERDE), "min_otros": ("Otros", GRIS)}, 0, 12, 8, "suffix: min", "bars", True, 85)
series("Minutos por zona de FC", "semanas", {
    "z1": ("Z1", GRIS), "z2": ("Z2", AZUL), "z3": ("Z3", VERDE), "z4": ("Z4", AMBAR), "z5": ("Z5", CORAL)},
       12, 12, 8, "suffix: min", "bars", True, 85)
bajar(8)
series("Kilómetros corriendo", "semanas", {"km_correr": ("Km", CORAL)}, 0, 12, 8, "suffix: km", "bars", relleno=85,
       leyenda=False)
series("Carga de entrenamiento", "semanas", {"carga": ("Carga", VIOLETA)}, 12, 12, 8, dibujo="bars", relleno=85,
       leyenda=False, desc="Suma de la carga que calcula Garmin para cada actividad.")
bajar(8)

# ── Sesiones ──────────────────────────────────────────────────────────────────

RITMO = "time:m:ss"  # los ritmos llegan en milisegundos por km
CAMPOS_SESION = [  # columna, título, unidad, ancho
    ("tipo", "Tipo", None, 120), ("nombre", "Sesión", None, None), ("duracion_s", "Duración", "dthms", 100), ("km", "Km", None, 70),
    ("ritmo_ms", "Ritmo /km", RITMO, 100), ("fc_media", "FC media", None, 90), ("fc_max", "FC máx.", None, 90),
    ("kcal", "Kcal", None, 80), ("carga", "Carga", None, 80), ("aerobico", "Aeróbico", None, 95),
    ("anaerobico", "Anaeróbico", None, 110), ("efecto", "Efecto", None, 130)]
TEXTO = ("id", "tipo", "nombre", "efecto")
DECIMALES = {"Km": 2, "Carga": 0, "Aeróbico": 1, "Anaeróbico": 1}


def ajuste(nombre, **props):
    return {"matcher": {"id": "byName", "options": nombre},
            "properties": [{"id": k.replace("__", "."), "value": v} for k, v in props.items() if v is not None]}


def orden(nombres):
    return [{"id": "organize", "options": {"indexByName": {n: i for i, n in enumerate(nombres)}}}]


fila("Sesiones")
sesiones = consulta("sesiones", {})
sesiones[0]["columns"] += [{"selector": k, "text": n, "type": "string" if k in TEXTO else "number"}
                           for k, n in (("id", "id"), *((c[0], c[1]) for c in CAMPOS_SESION))]
anadir({"type": "table", "title": "Todas las sesiones", "targets": sesiones,
        "description": "Pulsa el nombre de una sesión para abrir su detalle. Cada columna se puede ordenar y filtrar.",
        "transformations": orden(["Hora", *(c[1] for c in CAMPOS_SESION), "id"]),
        "fieldConfig": {"defaults": {"noValue": "—", "custom": {"filterable": True, "align": "left"}}, "overrides": [
            ajuste("Hora", unit="time:YYYY-MM-DD HH:mm", custom__width=150),
            *(ajuste(n, unit=u, custom__width=w) for _, n, u, w in CAMPOS_SESION if u or w),
            ajuste("Sesión", links=[{"title": "Ver la sesión", "url": "/d/salud-sesion?var-id=${__data.fields.id}"}]),
            *(ajuste(n, decimals=d) for n, d in DECIMALES.items()),
            ajuste("id", custom__hideFrom__viz=True)]},
        "options": {"showHeader": True, "cellHeight": "sm", "sortBy": [{"displayName": "Hora", "desc": True}]}},
       0, 24, 11, ANIO)
bajar(11)

fila("Progreso corriendo")


def carreras(titulo, campos, x, w, desc, **k):
    """Solo carreras de 1 km o más: quita el resto de filas."""
    series(titulo, "sesiones", campos, x, w, 8, desc=desc, dibujo="points", puntos="always", **k)
    p = paneles[-1]
    p["targets"][0]["columns"] += [{"selector": "familia", "text": "familia", "type": "string"},
                                   {"selector": "km", "text": "km_total", "type": "number"}]
    p["transformations"] = [
        {"id": "filterByValue", "options": {"type": "include", "match": "all", "filters": [
            {"fieldName": "familia", "config": {"id": "equal", "options": {"value": "correr"}}},
            {"fieldName": "km_total", "config": {"id": "greaterOrEqual", "options": {"value": 1}}}]}},
        {"id": "organize", "options": {"excludeByName": {"familia": True, "km_total": True}}}, *p["transformations"]]


carreras("Ritmo y FC media por carrera", {"ritmo_ms": ("Ritmo (min/km)", CORAL), "fc_media": ("FC media (ppm)", AZUL)}, 0, 12,
         "Ritmo medio de toda la sesión, con los tramos andando incluidos. En el ritmo, más abajo es más rápido.",
         extra={"Ritmo (min/km)": [{"id": "unit", "value": RITMO}],
                "FC media (ppm)": [{"id": "custom.axisPlacement", "value": "right"}]})
carreras("Metros por latido", {"m_latido": ("Metros por latido", TURQUESA)}, 12, 6, leyenda=False, decimales=2,
         desc="Distancia entre el total de pulsaciones de la carrera. Si sube, avanzas más con el mismo esfuerzo; "
              "también influyen el calor, las cuestas y los tramos andando.")
carreras("Distancia por carrera", {"km": ("Km", VIOLETA)}, 18, 6, "", leyenda=False, unidad="suffix: km",
         defecto={"min": 0})
bajar(8)


# ── Escritura ─────────────────────────────────────────────────────────────────

def guardar(uid, titulo, variables=(), **extra):
    """Escribe el dashboard con los paneles acumulados y empieza otro."""
    global y
    ruta = CARPETA / f"{uid}.json"
    ruta.write_text(json.dumps({
        "uid": uid, "title": titulo, "tags": ["salud"], "timezone": "browser", "editable": False,
        "graphTooltip": 1, "schemaVersion": 41, "version": 1, "time": {"from": "now-48h", "to": "now"},
        "panels": paneles, "templating": {"list": list(variables)}, "annotations": {"list": []}, **extra,
    }, ensure_ascii=False, indent=1) + "\n", encoding="utf8")
    print(f"{ruta.name}: {len(paneles)} paneles")
    paneles.clear()
    y = 0


guardar("salud-body-ops", "Salud · Body Ops", refresh="15m")

# ── Segundo dashboard: una sesión ─────────────────────────────────────────────
# No depende del selector de tiempo: los gráficos van por minuto de sesión (panel «trend»).


def de_sesion(parte, campos):
    """campos: {columna: título}; parte: lista dentro de la respuesta de /grafana/sesion."""
    return [{**consulta("sesion", {})[0], "url": "/grafana/sesion?id=${id}", "root_selector": parte, "columns": [
        {"selector": k, "text": n, "type": "string" if k in TEXTO else "number"} for k, n in campos.items()]}]


resumen = {c[0]: c[1] for c in CAMPOS_SESION if c[0] not in TEXTO}
anadir({"type": "stat", "title": "${id:text}", "targets": de_sesion("resumen", resumen),
        "transformations": orden(resumen.values()),
        "fieldConfig": {"defaults": {"noValue": "—", "color": color(AZUL)}, "overrides": [
            *(ajuste(n, decimals=d) for n, d in DECIMALES.items()),
            ajuste("Duración", unit="dthms", color=color(VERDE)), ajuste("Km", color=color(VERDE)),
            ajuste("Ritmo /km", unit=RITMO, color=color(TURQUESA)),
            ajuste("FC media", unit="suffix: ppm", color=color(CORAL)), ajuste("FC máx.", unit="suffix: ppm", color=color(CORAL)),
            ajuste("Kcal", color=color(AMBAR)), ajuste("Carga", color=color(VIOLETA)),
            ajuste("Aeróbico", color=color(AZUL)), ajuste("Anaeróbico", color=color(AZUL))]},
        "options": {"reduceOptions": {"calcs": ["lastNotNull"], "fields": "", "values": False}, "graphMode": "none",
                    "colorMode": "value", "textMode": "value_and_name", "justifyMode": "center",
                    "orientation": "vertical"}}, 0, 24, 5)
bajar(5)


def curva(titulo, campo, nombre, c, x, w, h, unidad, desc="", relleno=15):
    anadir({"type": "trend", "title": titulo, "description": desc, "targets": de_sesion("puntos", {"min": "Minuto", campo: nombre}),
            "transformations": orden(["Minuto", nombre]),
            "fieldConfig": {"defaults": {"unit": unidad, "color": color(c), "custom": {
                "drawStyle": "line", "lineWidth": 2, "fillOpacity": relleno, "gradientMode": "opacity",
                "showPoints": "never", "spanNulls": False}}, "overrides": [ajuste("Minuto", unit="suffix: min", decimals=0)]},
            "options": {"xField": "Minuto", "legend": {"showLegend": False, "displayMode": "list", "placement": "bottom"},
                        "tooltip": {"mode": "multi", "sort": "none"}}}, x, w, h)


curva("Frecuencia cardiaca", "fc", "FC", CORAL, 0, 16, 9, "suffix: ppm")
ZONAS = {"z1": ("Z1", GRIS), "z2": ("Z2", AZUL), "z3": ("Z3", VERDE), "z4": ("Z4", AMBAR), "z5": ("Z5", CORAL)}
anadir({"type": "bargauge", "title": "Minutos por zona de FC", "targets":
        de_sesion("zonas", {k: n for k, (n, _) in ZONAS.items()}),
        "transformations": orden(n for n, _ in ZONAS.values()),
        "fieldConfig": {"defaults": {"unit": "suffix: min", "decimals": 1, "min": 0},
                        "overrides": [ajuste(n, color=color(c)) for n, c in ZONAS.values()]},
        "options": {"orientation": "horizontal", "displayMode": "basic", "showUnfilled": True, "valueMode": "color",
                    "namePlacement": "left", "reduceOptions": {"calcs": ["lastNotNull"], "fields": "", "values": False}}},
       16, 8, 9)
bajar(9)
EXTERIOR = "Solo en las actividades en las que el reloj lo mide."
curva("Ritmo", "ritmo_ms", "Ritmo /km", TURQUESA, 0, 8, 8, RITMO, f"Más abajo es más rápido. {EXTERIOR}", 0)
curva("Cadencia", "cadencia", "Cadencia", VIOLETA, 8, 8, 8, "suffix: p/min", f"Pasos por minuto a pie. {EXTERIOR}", 0)
curva("Altitud", "altitud", "Altitud", VERDE, 16, 8, 8, "suffix: m", EXTERIOR)
bajar(8)
vueltas = {"n": "Vuelta", "km": "Km", "duracion_s": "Duración", "ritmo_ms": "Ritmo /km", "fc_media": "FC media",
           "fc_max": "FC máx.", "cadencia": "Cadencia", "subida": "Subida", "bajada": "Bajada"}
anadir({"type": "table", "title": "Vueltas", "targets": de_sesion("vueltas", vueltas),
        "transformations": orden(vueltas.values()),
        "fieldConfig": {"defaults": {"noValue": "—", "custom": {"align": "left"}}, "overrides": [
            ajuste("Duración", unit="dthms"), ajuste("Ritmo /km", unit=RITMO), ajuste("Km", decimals=2),
            ajuste("Subida", unit="suffix: m"), ajuste("Bajada", unit="suffix: m")]},
        "options": {"showHeader": True, "cellHeight": "sm"}}, 0, 24, 9)

lista = {**consulta("sesiones", {})[0], "url": "/grafana/sesiones", "columns": [
    {"selector": "etiqueta", "text": "__text", "type": "string"}, {"selector": "id", "text": "__value", "type": "string"}]}
guardar("salud-sesion", "Salud · Sesión", [{
    "name": "id", "label": "Sesión", "type": "query", "datasource": DS, "refresh": 1, "sort": 2, "multi": False,
    "includeAll": False, "query": {"queryType": "infinity", "refId": "variable", "infinityQuery": lista}}],
    timepicker={"hidden": True},
    links=[{"type": "link", "title": "Salud · Body Ops", "url": "/d/salud-body-ops", "icon": "arrow-left"}])
