#!/usr/bin/env python3
"""Genera «Homelab · Visión global» (resumen de todos los equipos) y «Homelab · Host» (detalle
del equipo elegido en el desplegable).

    python3 infrastructure/scripts/grafana-host/generar.py

De «Visión global» conserva la fila «Mapa», que genera grafana-mapa/generar.py; todo lo demás de
esos dos JSON sale de aquí. En «Red» reescribe la zona de velocidad y en «Contenedores», la tabla;
en «PC · Gaming», «Esperas del sistema», las zonas de los juegos y las secciones «Partidas» y «Límite de la GPU». Se despliega con el rol grafana
(ansible-playbook playbooks/monitoring.yml --tags grafana).
"""
import copy
import json
import pathlib

import estilo

DIR = pathlib.Path(__file__).resolve().parents[2] / "ansible/roles/grafana/files/dashboards"
DS = {"type": "prometheus", "uid": "prometheus"}

FS = ('fstype!~"tmpfs|overlay|squashfs|devtmpfs|ramfs|fuse.*|nullfs|msdosfs|devfs|nfs.*|cifs",'
      'mountpoint!~"/(audit|conf|data|etc|home|opt|root|usr|var|boot|zroot|run|sys|proc|dev)(/.*)?'
      '|/mnt/.ix-apps(/.*)?|/mnt"')
NIC = 'device!~"lo.*|veth.*|docker.*|br-.*|fwbr.*|fwpr.*|fwln.*|tap.*|cni.*|flannel.*|pflog.*|enc.*"'


# ── Consultas por host; {h} es el selector de la etiqueta host ──────────────────
# Las variantes «or» cubren el firewall, que es FreeBSD y llama distinto a la memoria.
def cpu(h):
    return f'100 * (1 - avg by (host) (rate(node_cpu_seconds_total{{mode="idle",{h}}}[$__rate_interval])))'


def ram_total(h):
    return f'(node_memory_MemTotal_bytes{{{h}}} or node_memory_size_bytes{{{h}}})'


def ram_usada(h):
    return (f'((node_memory_MemTotal_bytes{{{h}}} - node_memory_MemAvailable_bytes{{{h}}}) or '
            f'(node_memory_size_bytes{{{h}}} - node_memory_free_bytes{{{h}}} - node_memory_inactive_bytes{{{h}}}'
            f' - node_memory_cache_bytes{{{h}}}))')


def ram_pct(h):
    return f'100 * {ram_usada(h)} / {ram_total(h)}'


def swap_total(h):
    return f'(node_memory_SwapTotal_bytes{{{h}}} or node_memory_swap_size_bytes{{{h}}})'


def swap_usada(h):
    return (f'((node_memory_SwapTotal_bytes{{{h}}} - node_memory_SwapFree_bytes{{{h}}}) or '
            f'node_memory_swap_used_bytes{{{h}}})')


def disco_pct(extra):
    sel = f'{extra},{FS}'
    pct = f'100 * (1 - node_filesystem_avail_bytes{{{sel}}} / node_filesystem_size_bytes{{{sel}}})'
    # /srv repite / cuando es un subvolumen btrfs del mismo disco
    return (
        f'{pct} unless on (host, device, mountpoint) (node_filesystem_size_bytes{{{extra},mountpoint="/srv"}} '
        f'and on (host, device) node_filesystem_size_bytes{{{extra},mountpoint="/"}})')


def nucleos(h):
    return f'count by (host) (node_cpu_seconds_total{{mode="idle",{h}}})'


def uptime(h):
    return f'time() - node_boot_time_seconds{{{h}}}'


def carga_pct(n, h):
    return f'100 * sum by (host) (node_load{n}{{{h}}}) / {nucleos(h)}'


def temp(h):
    return (f'max by (host) (node_hwmon_temp_celsius{{chip=~".*coretemp.*|pci0000:00_0000:00:18_3",{h}}})')


# ── Paneles ─────────────────────────────────────────────────────────────────────
def pasos(*p):
    return {"mode": "absolute", "steps": [{"color": c, "value": v} for v, c in p]}


SEMAFORO = pasos((None, "green"), (70, "orange"), (90, "red"))
AZUL = pasos((None, "blue"))


def consulta(expr, leyenda="", ref="A", instant=False, tabla=False):
    t = {"datasource": DS, "expr": expr, "refId": ref, "legendFormat": leyenda or "__auto"}
    if instant or tabla:
        t.update(instant=True, range=False)
    if tabla:
        t["format"] = "table"
    return t


def panel(tipo, titulo, targets, x, y, w, h, unit=None, desc=None, defaults=None, **extra):
    d = dict(defaults or {})
    if unit:
        d["unit"] = unit
    p = {"type": tipo, "title": titulo, "datasource": DS, "gridPos": {"x": x, "y": y, "w": w, "h": h},
         "targets": targets, "fieldConfig": {"defaults": d, "overrides": []}, **extra}
    if desc:
        p["description"] = desc
    return p


def stat(titulo, expr, x, y, w, h, unit=None, color=AZUL, desc=None, sin_dato="–"):
    return panel("stat", titulo, [consulta(expr, instant=True)], x, y, w, h, unit, desc,
                 {"thresholds": color, "noValue": sin_dato, "decimals": 0 if unit in (None, "short") else 1},
                 options={"reduceOptions": {"calcs": ["lastNotNull"]}, "colorMode": "value", "graphMode": "none",
                          "text": {"valueSize": 30}})


def medidor(titulo, expr, x, y, w=4, h=6, desc=None):
    return panel("gauge", titulo, [consulta(expr, instant=True)], x, y, w, h, "percent", desc,
                 {"min": 0, "max": 100, "decimals": 1, "thresholds": SEMAFORO, "noValue": "–",
                  "color": {"mode": "thresholds"}},
                 options={"reduceOptions": {"calcs": ["lastNotNull"], "fields": "", "values": False},
                          "textMode": "auto", "justifyMode": "center", "showThresholdMarkers": True})


def serie(titulo, targets, x, y, w, h, unit=None, desc=None, apilado=False, relleno=10, maximo=None, overrides=None):
    custom = {"fillOpacity": relleno, "lineWidth": 1, "showPoints": "never"}
    if apilado:
        custom["stacking"] = {"mode": "normal"}
    d = {"custom": custom, "min": 0}
    if unit == "Bps":
        del d["min"]  # la subida se pinta en negativo
    if maximo:
        d["max"] = maximo
    p = panel("timeseries", titulo, targets, x, y, w, h, unit, desc, d,
              options={"legend": {"displayMode": "list", "placement": "bottom"},
                       "tooltip": {"mode": "multi", "sort": "desc"}})
    p["fieldConfig"]["overrides"] = overrides or []
    return p


def barras(titulo, targets, x, y, w, h, unit="percent", maximo=100, color=SEMAFORO, desc=None, nombre=None):
    d = {"min": 0, "thresholds": color}
    if nombre:
        d["displayName"] = nombre  # con una sola barra Grafana oculta la leyenda
    if maximo:
        d["max"] = maximo
    return panel("bargauge", titulo, targets, x, y, w, h, unit, desc, d,
                 options={"orientation": "horizontal", "displayMode": "lcd", "showUnfilled": True,
                          "reduceOptions": {"calcs": ["lastNotNull"]}})


def por_nombre(nombre, **props):
    return {"matcher": {"id": "byName", "options": nombre},
            "properties": [{"id": k.replace("__", "."), "value": v} for k, v in props.items()]}


def tabla(titulo, columnas, x, y, w, h, clave, desc=None, orden=None, enlace=None):
    """columnas: (nombre, expr, propiedades). Cada expr debe agrupar solo por `clave`."""
    targets = [consulta(e, ref=chr(65 + i), tabla=True) for i, (_, e, _) in enumerate(columnas)]
    nombres = {f"Value #{chr(65 + i)}": n for i, (n, _, _) in enumerate(columnas)}
    overrides = [por_nombre(n, **p) for n, _, p in columnas if p]
    if enlace:
        overrides.append(por_nombre(clave[0], links=[enlace]))
    p = panel("table", titulo, targets, x, y, w, h, None, desc, {"custom": {"align": "auto"}},
              transformations=[
                  {"id": "merge", "options": {}},
                  {"id": "organize", "options": {
                      "excludeByName": {"Time": True},
                      "indexByName": {n: i for i, n in enumerate(clave + list(nombres))},
                      "renameByName": nombres}},
              ],
              options={"showHeader": True, "cellHeight": "sm",
                       **({"sortBy": [{"displayName": orden, "desc": False}]} if orden else {})})
    p["fieldConfig"]["overrides"] = overrides
    if clave == ["device"]:
        overrides.append(por_nombre("device", displayName="Disco"))
    return p


def fila(titulo, y, plegada=False, paneles=None):
    return {"type": "row", "title": titulo, "gridPos": {"x": 0, "y": y, "w": 24, "h": 1},
            "collapsed": plegada, "panels": paneles or []}


def celda_pct():
    return {"unit": "percent", "decimals": 1, "min": 0, "max": 100, "thresholds": SEMAFORO,
            "custom__cellOptions": {"type": "gauge", "mode": "basic", "valueDisplayMode": "text"}}


def celda_estado(si="OK", no="Caído"):
    return {"mappings": [{"type": "value", "options": {
        "1": {"text": si, "color": "green"}, "0": {"text": no, "color": "red"}}}],
        "custom__cellOptions": {"type": "color-text"}}


def numerar(paneles):
    n = 1
    for p in paneles:
        for q in [p] + p.get("panels", []):
            if q.get("type") != "canvas":
                q["id"] = n
            n += 1
    # El mapa conserva su id: los demás lo saltan
    usados = {q["id"] for p in paneles for q in p.get("panels", []) if q.get("type") == "canvas"}
    for p in paneles:
        for q in [p] + p.get("panels", []):
            if q.get("type") != "canvas" and q["id"] in usados:
                n += 1
                q["id"] = n
    return paneles


def dashboard(uid, titulo, tags, variables, paneles, desde="now-24h"):
    return {"uid": uid, "title": titulo, "tags": tags, "timezone": "browser", "schemaVersion": 39,
            "version": 1, "refresh": "30s", "time": {"from": desde, "to": "now"},
            "templating": {"list": variables}, "editable": False, "graphTooltip": 1,
            "links": [{"type": "dashboards", "tags": ["homelab"], "asDropdown": True, "title": "Homelab",
                       "includeVars": False, "keepTime": True}],
            "panels": numerar(paneles)}


# ── Visión global ───────────────────────────────────────────────────────────────
# Para los totales solo cuentan las máquinas físicas: la RAM de las VM y LXC ya está en su Proxmox.
FISICOS = 'host=~"pve-.*|nas-.*|wks-.*"'
WAN = 'host="fw-01",device="vtnet0"'
LCD = {"type": "gauge", "mode": "lcd", "valueDisplayMode": "text"}


def de_otro(fichero, titulo):
    """Panel de otro dashboard, para que las cifras y el formato sean los mismos."""
    d = json.loads((DIR / fichero).read_text())
    p = next(q for x in d["panels"] for q in [x] + x.get("panels", []) if q.get("title") == titulo)
    p = copy.deepcopy(p)
    for t in p["targets"]:
        t["expr"] = t["expr"].replace("$host", ".+").replace("$cluster", ".*")
    return p


def colocar(p, x, y, w, h, titulo=None):
    p.pop("id", None)
    p["gridPos"] = {"x": x, "y": y, "w": w, "h": h}
    if titulo:
        p["title"] = titulo
    return p


def fondo(pasos_):
    return {"thresholds": pasos_, "custom__cellOptions": {"type": "color-background", "mode": "basic"}}


def pct_lcd():
    return {**celda_pct(), "custom__cellOptions": LCD, "custom__minWidth": 190}


# Nombre de cada regla de Prometheus en castellano; una regla sin traducir sale con su nombre.
PROBLEMAS = {
    "NodeDown": "Equipo sin respuesta", "HighCPU": "CPU alta", "HighMemory": "RAM alta",
    "DiskAlmostFull": "Disco casi lleno", "DiskFull": "Disco lleno",
    "SmartHealthFailed": "SMART en fallo", "SmartSelfTestFailed": "Autotest SMART con errores",
    "SmartAttributeFailing": "Atributo SMART bajo su umbral", "SmartSectorsBad": "Sectores dañados",
    "SmartErrorsGrowing": "Errores de disco en aumento", "SmartNvmeCriticalWarning": "Aviso crítico del NVMe",
    "SmartNvmeSpareLow": "NVMe sin reserva", "SmartNvmeWear": "NVMe desgastado",
    "SmartHddTempHigh": "HDD caliente", "SmartHddTempCritical": "HDD muy caliente",
    "SmartSsdTempHigh": "SSD caliente", "SmartSsdTempCritical": "SSD muy caliente",
    "HttpLatencyHigh": "Web lenta", "HttpCertExpiringSoon": "Certificado a punto de caducar",
    "K3sApiserverDown": "API de K3s caída", "K3sScrapeDown": "Sin métricas de K3s",
    "K3sNodeNotReady": "Nodo de K3s no listo", "K3sPodCrashLooping": "Pod reiniciándose en bucle",
    "K3sPodNotReady": "Pod parado", "K3sDeploymentReplicasMismatch": "Faltan réplicas",
    "GrafanaDown": "Grafana no responde", "AlertmanagerNotificationsFailing": "No salen los avisos",
    "InventarioMediosSinActualizar": "Inventario de medios sin actualizar",
    "ExportacionPaperlessAtrasada": "Exportación de Paperless atrasada",
    "PveClusterNotQuorate": "Proxmox sin quórum", "PveStorageAlmostFull": "Almacén de Proxmox casi lleno",
    "PveExporterDown": "Sin métricas de Proxmox", "OpnsenseGatewayLoss": "Pérdida de paquetes",
    "OpnsensePfStatesHigh": "Tabla de estados del firewall llena", "OpnsenseInterfaceErrors": "Errores de red",
    "OpnsenseServiceStopped": "Servicio parado en OPNsense", "OpnsenseExporterDown": "Sin métricas de OPNsense",
    "PbsBackupOld": "Copia de seguridad atrasada", "PbsDatastoreAlmostFull": "Almacén de copias casi lleno",
    "PbsExporterDown": "Sin métricas de PBS", "QbittorrentNotConnectable": "qBittorrent no es conectable",
    "QbittorrentTorrentsQueued": "Torrents en cola", "QbittorrentExporterDown": "Sin métricas de qBittorrent",
    "GluetunReinicioBucle": "VPN reiniciándose en bucle", "QbitVigiaSinMetricas": "Vigía de la VPN parado",
}


def alertas(y):
    """Las que están sonando y las resueltas de los últimos 7 días, las activas primero."""
    claves = "alertname, severity, host, objeto"

    def con_objeto(expr):
        return (f'label_join({expr}, "objeto", " ", "service", "device", "container", "name", "id", '
                '"datastore", "vm_name", "interface")')

    sonaron = 'last_over_time(ALERTS{alertstate="firing"}[7d])'
    estado = (f'group by ({claves}) ({con_objeto(chr(65) + "LERTS_ACTIVA")}) or '
              f'0 * group by ({claves}) ({con_objeto(sonaron)})').replace(
                  "ALERTS_ACTIVA", 'ALERTS{alertstate="firing"}')
    inicio = (f'max by ({claves}) ({con_objeto("last_over_time(ALERTS_FOR_STATE[7d])")}) '
              f'and group by ({claves}) ({con_objeto(sonaron)})')
    p = panel("table", "Alertas (activas y de los últimos 7 días)", [
        consulta(estado, ref="A", tabla=True),
        consulta(f"time() - ({inicio})", ref="B", tabla=True),
        consulta(f"1000 * ({inicio})", ref="C", tabla=True),
    ], 0, y, 24, 10, None, "Antigüedad y fecha cuentan desde que empezó a cumplirse la condición.",
        {"custom": {"align": "auto"}, "noValue": "–"},
        transformations=[
            {"id": "merge", "options": {}},
            {"id": "organize", "options": {
                "excludeByName": {"Time": True},
                "indexByName": {"severity": 0, "Value #A": 1, "alertname": 2, "host": 3, "objeto": 4,
                                "Value #B": 5, "Value #C": 6},
                "renameByName": {"severity": "Gravedad", "Value #A": "Estado", "alertname": "Problema",
                                 "host": "Equipo", "objeto": "Sobre qué", "Value #B": "Antigüedad",
                                 "Value #C": "Desde"}}},
            {"id": "sortBy", "options": {"sort": [{"field": "Antigüedad"}]}},
            {"id": "sortBy", "options": {"sort": [{"field": "Estado", "desc": True}]}},
        ],
        options={"showHeader": True, "cellHeight": "md"})
    p["fieldConfig"]["overrides"] = [
        por_nombre("Gravedad", custom__width=120, custom__align="center",
                   custom__cellOptions={"type": "color-background", "mode": "basic"},
                   mappings=[{"type": "value", "options": {
                       "critical": {"text": "Crítica", "color": "red"},
                       "warning": {"text": "Aviso", "color": "orange"},
                       "info": {"text": "Info", "color": "blue"}}}]),
        por_nombre("Estado", custom__width=130, mappings=[{"type": "value", "options": {
            "1": {"text": "Activa", "color": "red"}, "0": {"text": "Resuelta", "color": "green"}}}],
                   custom__cellOptions={"type": "color-background", "mode": "basic"}, custom__align="center"),
        por_nombre("Problema", mappings=[{"type": "value", "options": {
            k: {"text": v} for k, v in PROBLEMAS.items()}}]),
        por_nombre("Antigüedad", unit="s", decimals=0, custom__width=130),
        por_nombre("Desde", unit="dateTimeAsLocal", custom__width=190),
    ]
    return p


def cifra(titulo, expr, x, y, w, h, unit=None, color="text", curva=False, decimales=1, desc=None):
    """Número grande; con curva, la evolución del periodo debajo."""
    return panel("stat", titulo, [consulta(expr, instant=not curva)], x, y, w, h, unit, desc,
                 {"thresholds": pasos((None, color)), "decimals": decimales, "noValue": "–"},
                 options={"reduceOptions": {"calcs": ["lastNotNull"]}, "colorMode": "value",
                          "graphMode": "area" if curva else "none", "justifyMode": "center"})


def aviso(titulo, expr, x, y, pasos_, desc=None):
    """Contador de la franja de estado: el fondo cambia de color."""
    p = stat(titulo, expr, x, y, 4, 3, color=pasos_, desc=desc)
    p["options"].update(colorMode="background", text={"valueSize": 34})
    return p


def velocidad(titulo, expr, x, y, w, h, unit, color):
    p = panel("stat", titulo, [consulta(expr)], x, y, w, h, unit, "Speedtest Tracker, un test cada 6 h.",
              {"thresholds": pasos((None, color)), "decimals": 1},
              options={"reduceOptions": {"calcs": ["lastNotNull"]}, "colorMode": "background",
                       "graphMode": "area", "textMode": "value", "justifyMode": "center"})
    p.update(timeFrom="24h", hideTimeOverride=True, interval="30m")
    return p


def velocidades(y, huecos=((0, 8), (8, 8), (16, 8))):
    (xb, wb), (xs, ws), (xl, wl) = huecos
    return [velocidad("Speed Test: bajada", "max(speedtest_tracker_download_bits)", xb, y, wb, 5, "bps", "green"),
            velocidad("Speed Test: subida", "max(speedtest_tracker_upload_bits)", xs, y, ws, 5, "bps", "green"),
            velocidad("Latencia", "max(speedtest_tracker_ping_ms)", xl, y, wl, 5, "ms", "blue")]


def dns(y):
    estado_ = panel("stat", "DNS", [consulta(
        "(max(adguard_running) * max(adguard_protection_enabled)) and on() "
        "(sum(increase(adguard_scrape_errors_total[5m])) == 0) or vector(0)", instant=True)], 16, y, 4, 5,
        defaults={"thresholds": pasos((None, "red"), (1, "green")), "noValue": "–",
                  "mappings": [{"type": "value", "options": {"0": {"text": "Fallo", "color": "red"},
                                                             "1": {"text": "Activo", "color": "green"}}}]},
        options={"reduceOptions": {"calcs": ["lastNotNull"]}, "colorMode": "background", "graphMode": "none",
                 "textMode": "value", "justifyMode": "center"})
    estado_["description"] = "AdGuard Home en marcha y con la protección activada."
    bloqueado = panel("stat", "DNS bloqueado",
                      [consulta("100 * sum(adguard_queries_blocked) / sum(adguard_queries)")], 20, y, 4, 5,
                      defaults={"thresholds": pasos((None, "orange")), "noValue": "–", "unit": "percent",
                                "decimals": 1},
                      options={"reduceOptions": {"calcs": ["lastNotNull"]}, "colorMode": "background",
                               "graphMode": "area", "textMode": "value", "justifyMode": "center"})
    bloqueado["description"] = "Porcentaje de consultas bloqueadas, últimas 24 h."
    estado_["id"], bloqueado["id"] = 39, 40
    return [estado_, bloqueado]


def speedtest(x, y, w, h):
    p = panel("timeseries", "Speed test (últimas 24 h)", [
        consulta("max(speedtest_tracker_download_bits)", "Bajada"),
        consulta("max(speedtest_tracker_upload_bits)", "Subida", "B")], x, y, w, h, "bps", None,
        {"min": 0, "custom": {"fillOpacity": 10, "gradientMode": "opacity", "lineWidth": 2,
                              "showPoints": "always", "pointSize": 7, "spanNulls": True}},
        options={"legend": {"displayMode": "table", "placement": "bottom",
                            "calcs": ["min", "max", "mean", "lastNotNull"]},
                 "tooltip": {"mode": "multi"}})
    p["fieldConfig"]["overrides"] = [
        por_nombre("Bajada", color={"mode": "fixed", "fixedColor": "green"}),
        por_nombre("Subida", color={"mode": "fixed", "fixedColor": "yellow"})]
    p.update(timeFrom="24h", interval="1h")
    return p


def libre_nas(pool, x, y):
    """Medidor con el espacio libre de un pool; el máximo es su tamaño."""
    sel = f'host="nas-01",pool="{pool}"'
    return panel("gauge", f"Libre en {pool}", [
        consulta(f"max(homelab_storage_pool_size_bytes{{{sel}}}) - max(homelab_storage_pool_used_bytes{{{sel}}})",
                 pool, instant=True),
        consulta(f"max(homelab_storage_pool_size_bytes{{{sel}}})", "tamaño", "B", instant=True)],
        x, y, 3, 7, "bytes", None,
        {"min": 0, "decimals": 1, "color": {"mode": "thresholds"}, "thresholds": {"mode": "percentage", "steps": [
            {"color": "red", "value": None}, {"color": "orange", "value": 10}, {"color": "green", "value": 25}]}},
        transformations=[{"id": "configFromData", "options": {
            "configRefId": "B", "mappings": [{"fieldName": "tamaño", "handlerKey": "max"}]}}],
        options={"reduceOptions": {"calcs": ["lastNotNull"], "fields": "", "values": False},
                 "justifyMode": "center", "showThresholdMarkers": True})


def cabecera(equipos):
    fis = FISICOS
    rojo_si_hay = pasos((None, "green"), (1, "red"))
    total = de_otro("homelab-discos.json", "Capacidad útil total")["targets"][0]["expr"]
    usado = de_otro("homelab-discos.json", "Ocupado")["targets"][0]["expr"]
    pct = next(t["expr"] for t in de_otro("homelab-discos.json", "Pools y discos de datos")["targets"]
               if t["refId"] == "D")
    pools = barras("Almacenamiento", [consulta(f'sort_desc({pct} and on (host, pool) '
                   f'homelab_storage_pool_size_bytes{{pool!="boot-pool",pool!="/"}})', "{{host}} · {{pool}}",
                   instant=True)], 16, 0, 8, 8)
    pools["options"]["displayMode"] = "basic"
    lcd = barras("Pools del NAS", [consulta(
        'max by (pool) (100 * homelab_storage_pool_used_bytes{host="nas-01"} / '
        'homelab_storage_pool_size_bytes{host="nas-01"})', "{{pool}}", instant=True)], 0, 11, 6, 7)
    lcd["options"]["orientation"] = "horizontal"
    lcd["options"]["namePlacement"] = "top"
    disco_nas = serie("NAS: lectura (+) y escritura (−)", [
        consulta('sum(rate(node_disk_read_bytes_total{host="nas-01",device=~"sd."}[$__rate_interval]))', "Lectura"),
        consulta('-sum(rate(node_disk_written_bytes_total{host="nas-01",device=~"sd."}[$__rate_interval]))',
                 "Escritura", "B")], 12, 11, 12, 7, "Bps", relleno=30)
    return [
        cifra("CPU del homelab", f'100 * (1 - avg(rate(node_cpu_seconds_total{{mode="idle",{fis}}}[5m])))',
              0, 0, 4, 8, "percent", "green", True, desc="Media de las máquinas físicas."),
        cifra("Núcleos", f'count(node_cpu_seconds_total{{mode="idle",{fis}}})', 4, 0, 4, 4, decimales=0,
              desc="Máquinas físicas encendidas."),
        cifra("Memoria total", f'sum({ram_total(fis)})', 8, 0, 4, 4, "bytes",
              desc="Máquinas físicas encendidas."),
        cifra("Disco total", total, 12, 0, 4, 4, "bytes",
              desc="Capacidad útil de los pools y discos de datos, como en Homelab · Discos."),
        cifra("Vatios de CPU", 'sum(sum by (host) (rate(node_rapl_package_joules_total[5m])))', 4, 4, 4, 4,
              "watt", "green", True, desc="RAPL: solo el paquete de CPU, no el consumo en el enchufe."),
        cifra("Memoria en uso", f'sum({ram_usada(fis)})', 8, 4, 4, 4, "bytes", "green", True),
        cifra("Disco usado", usado, 12, 4, 4, 4, "bytes", "green"),
        pools,
        aviso("Equipos OK", f'count({equipos} == 1) or vector(0)', 0, 8, pasos((None, "green"))),
        aviso("Caídos", f'count({equipos} == 0) or vector(0)', 4, 8, rojo_si_hay,
              "Incluye el PC de gaming cuando está apagado."),
        aviso("Alertas", 'count(ALERTS{alertstate="firing"}) or vector(0)', 8, 8,
              pasos((None, "green"), (1, "orange"))),
        aviso("Webs caídas", 'count(probe_success == 0) or vector(0)', 12, 8, rojo_si_hay),
        aviso("VM y LXC", 'count((pve_up == 1) and on (id) pve_guest_info{template="0"}) or vector(0)',
              16, 8, AZUL),
        aviso("Contenedores", 'count(time() - container_last_seen{name!="",host!="k3s-01"} < 90)', 20, 8, AZUL),
        lcd,
        libre_nas("tank", 6, 11),
        libre_nas("vault", 9, 11),
        disco_nas,
        *velocidades(18, ((0, 6), (6, 6), (12, 4))),
    ]


def red_dashboard():
    """En «Red y OPNsense» cambia la zona de velocidad; el resto del dashboard se conserva."""
    d = json.loads((DIR / "homelab-red.json").read_text())
    por_titulo = {p["title"]: p for p in d["panels"]}
    nuevos = velocidades(0) + [speedtest(0, 0, 24, 9)]
    viejos = [("Último test: bajada", "Speed Test: bajada"), ("Último test: subida", "Speed Test: subida"),
              ("Último test: latencia", "Latencia"),
              ("Speedtest: velocidad de la línea (un test cada 6 h)", "Speed test (últimas 24 h)")]
    hechos = []
    for (viejo, titulo), nuevo in zip(viejos, nuevos):
        p = por_titulo.get(viejo) or por_titulo[titulo]
        nuevo["id"] = p["id"]
        d["panels"][d["panels"].index(p)] = nuevo
        hechos.append(nuevo)
    wan = por_titulo["WAN en tiempo real (bytes/s)"]
    colocar_con_id = [(wan, 0, 5, 20, 9), (por_titulo["Bajada ahora"], 20, 5, 4, 4),
                      (por_titulo["Subida ahora"], 20, 9, 4, 5)]
    for p, x, y, w, h in colocar_con_id:
        p["gridPos"] = {"x": x, "y": y, "w": w, "h": h}
        hechos.append(p)
    hechos[3]["gridPos"] = {"x": 0, "y": 14, "w": 24, "h": 9}
    resto = [p for p in d["panels"] if p not in hechos]
    salto = 23 - min(p["gridPos"]["y"] for p in resto)
    for p in resto:
        p["gridPos"]["y"] += salto
    d["panels"].sort(key=lambda p: (p["gridPos"]["y"], p["gridPos"]["x"]))
    return d


def contenedores_dashboard():
    """La tabla de «Contenedores»: sin columna de stack y con el estado junto al nombre."""
    d = json.loads((DIR / "homelab-contenedores.json").read_text())
    p = next(p for p in d["panels"] if p.get("title") == "Uso y límites por contenedor")
    base = 'job="cadvisor",host=~"$host",container_label_com_docker_compose_project=~"$stack"'
    targets = [t for t in p["targets"] if t["refId"] != "H"]
    for t in targets:
        t["expr"] = t["expr"].replace("by (name, host, container_label_com_docker_compose_project)",
                                      "by (name, host)")
    # Caído: visto en las últimas 24 h pero no en los últimos 90 s. Solo los de un compose: los sueltos
    # (docker run) y los de Woodpecker (wp_) son de un solo uso y saldrían siempre como caídos.
    compose = f'{base},container_label_com_docker_compose_project!="",name!="",name!~"wp_.*"'
    estado = (f'max by (name, host) ((time() - last_over_time(container_last_seen{{{compose}}}[24h])) < bool 90) '
              f'or (group by (name, host) (container_last_seen{{{base},name!=""}}))')
    targets.append(consulta(estado, ref="H", tabla=True))
    p["targets"] = targets
    organizar = next(t for t in p["transformations"] if t["id"] == "organize")["options"]
    organizar["indexByName"] = {n: i for i, n in enumerate(
        ["host", "name", "Value #H"] + [f"Value #{c}" for c in "ABCDEFG"])}
    organizar["renameByName"].pop("container_label_com_docker_compose_project", None)
    organizar["renameByName"]["Value #H"] = "Estado"
    over = [o for o in p["fieldConfig"]["overrides"] if o["matcher"]["options"] != "Estado"]
    over.append(por_nombre("Estado", custom__width=90, custom__align="center",
                           custom__cellOptions={"type": "color-background", "mode": "basic"},
                           mappings=[{"type": "value", "options": {
                               "1": {"text": "OK", "color": "green"}, "0": {"text": "Caído", "color": "red"}}}]))
    p["fieldConfig"]["overrides"] = over
    return d


def vision_global(mapa):
    equipos = 'up{job=~"node|workstation"}'
    paneles = []
    h = 'host=~".+"'

    def red(sentido):
        return f'sum by (host) (rate(node_network_{sentido}_bytes_total{{{NIC}}}[5m]))'

    temp_celda = {"unit": "celsius", "decimals": 0, "custom__width": 110,
                  **fondo(pasos((None, "green"), (70, "orange"), (85, "red"))),
                  "mappings": [{"type": "special", "options": {
                      "match": "null+nan", "result": {"text": "–", "color": "transparent"}}}]}
    estado = {**celda_estado(), "custom__cellOptions": {"type": "color-background", "mode": "basic"},
              "custom__width": 90, "custom__align": "center"}
    raiz = disco_pct('mountpoint="/"')
    equipos_tabla = tabla("Equipos (clic en el nombre para ver el detalle)", [
        ("Estado", f'max by (host) ({equipos})', estado),
        ("Encendido", f'max by (host) ({uptime(h)})', {"unit": "s", "decimals": 0, "custom__width": 110}),
        ("Núcleos", nucleos(h), {"decimals": 0, "custom__width": 80, "custom__align": "center"}),
        ("CPU", '100 * (1 - avg by (host) (rate(node_cpu_seconds_total{mode="idle"}[5m])))', pct_lcd()),
        ("RAM", f'max by (host) ({ram_pct(h)})', pct_lcd()),
        ("RAM total", f'max by (host) ({ram_total(h)})', {"unit": "bytes", "decimals": 0, "custom__width": 100}),
        ("Disco /", f'max by (host) ({raiz})', pct_lcd()),
        ("↓ Bajada", red("receive"), {"unit": "Bps", "decimals": 1, "custom__width": 110}),
        ("↑ Subida", red("transmit"), {"unit": "Bps", "decimals": 1, "custom__width": 110}),
        ("Temp.", temp(h), temp_celda),
    ], 0, 12, 24, 11, ["host"], orden="host",
        enlace={"title": "Ver detalle de ${__value.text}",
                "url": "/d/homelab-host?var-host=${__value.text}&${__url_time_range}"})
    equipos_tabla["fieldConfig"]["defaults"]["noValue"] = "–"
    equipos_tabla["fieldConfig"]["overrides"].append(por_nombre("host", displayName="Equipo", custom__width=140))
    paneles.append(equipos_tabla)

    almacenes = colocar(de_otro("homelab-proxmox.json", "Almacenamientos"), 0, 46, 24, 11, "Almacenes de Proxmox")
    for t in almacenes["targets"]:  # los de PBS también los comparten los nodos
        t["expr"] = t["expr"].replace('"nas-.*"', '"(nas|pbs)-.*"').replace('"NAS (compartido)"', '"Compartido"')
    paneles += [
        fila("Alertas", 23),
        alertas(24),
        fila("Almacenamiento", 34),
        colocar(de_otro("homelab-discos.json", "Pools y discos de datos"), 0, 35, 24, 11),
        almacenes,
        fila("Red e internet", 57),
        colocar(de_otro("homelab-red.json", "WAN en tiempo real (bytes/s)"), 0, 58, 12, 10,
                "Internet en tiempo real (bytes/s)"),
        speedtest(12, 58, 12, 10),
        serie("Bajada por equipo", [consulta(red("receive"), "{{host}}")], 0, 68, 12, 8, "Bps"),
        serie("Subida por equipo", [consulta(red("transmit"), "{{host}}")], 12, 68, 12, 8, "Bps"),
        fila("Comparativa entre equipos", 76),
        serie("CPU (%)", [consulta(cpu(h), "{{host}}")], 0, 77, 12, 8, "percent", maximo=100, relleno=0),
        serie("RAM usada (%)", [consulta(ram_pct(h), "{{host}}")], 12, 77, 12, 8, "percent", maximo=100, relleno=0),
        serie("Temperatura de CPU", [consulta(temp(h), "{{host}}")], 0, 85, 12, 8, "celsius", relleno=0),
        serie("Consumo de CPU por equipo (RAPL)",
              [consulta('sum by (host) (rate(node_rapl_package_joules_total[$__rate_interval]))', "{{host}}")],
              12, 85, 12, 8, "watt"),
    ]
    mapa["gridPos"] = {"x": 0, "y": 93, "w": 24, "h": 1}
    paneles.append(mapa)
    for p in paneles:
        p["gridPos"]["y"] += 11
    paneles = cabecera(equipos) + paneles
    for p in paneles:
        if p["type"] == "timeseries":
            p["options"]["legend"] = leyenda_tabla("lastNotNull")
    d = dashboard("homelab-vision-global", "Homelab · Visión global", ["homelab", "nodos"], [], paneles, "now-6h")
    # DNS va junto a la latencia con ids propios, para no renumerar el resto
    i = next(n for n, p in enumerate(d["panels"]) if p["title"] == "Latencia") + 1
    d["panels"][i:i] = dns(18)
    return d


# ── Host ────────────────────────────────────────────────────────────────────────
def caja(titulo, expr, x, w, unit=None, color="text", fondo_=None, decimales=0):
    """Cifra grande de la fila de arriba del detalle de un equipo."""
    d = {"thresholds": pasos((None, fondo_ or color)), "noValue": "–", "decimals": decimales}
    return panel("stat", titulo, [consulta(expr, instant=True)], x, 1, w, 4, unit, None, d,
                 options={"reduceOptions": {"calcs": ["lastNotNull"]}, "graphMode": "none",
                          "colorMode": "background" if fondo_ else "value", "justifyMode": "center",
                          "text": {"valueSize": 34 if fondo_ else 44}})


def temperatura_cpu(h, x, y, w, ht):
    p = medidor("Temp. CPU", temp(h), x, y, w, ht)
    p["fieldConfig"]["defaults"].update(unit="celsius", decimals=0,
                                        thresholds=pasos((None, "green"), (70, "orange"), (85, "red")))
    return p


def vm_tabla(x, y, w, ht):
    def de(metrica):
        return f'max by (name) ({metrica} * on (id) group_left (name) pve_guest_info{{template="0",node="$host"}})'

    p = tabla("VM y LXC", [
        ("Encendida", de("pve_uptime_seconds"), {"unit": "s", "decimals": 0}),
        ("CPU", de("100 * pve_cpu_usage_ratio"), {"unit": "percent", "decimals": 1}),
        ("RAM usada", de("pve_memory_usage_bytes"), {"unit": "bytes", "decimals": 1}),
        ("RAM asignada", de("pve_memory_size_bytes"), {"unit": "bytes", "decimals": 1}),
        ("Estado", de("pve_up"), {**celda_estado("En marcha", "Parada"),
                                  "custom__cellOptions": {"type": "color-background", "mode": "basic"}}),
    ], x, y, w, ht, ["name"], orden="name")
    p["fieldConfig"]["defaults"]["noValue"] = "Este equipo no aloja VM ni LXC"
    p["fieldConfig"]["defaults"]["custom"]["minWidth"] = 80
    p["fieldConfig"]["overrides"].append(por_nombre("name", displayName="Nombre"))
    return p


def almacenamiento(h, x, y, w, ht):
    """Pools si el equipo los publica; si no, sus sistemas de ficheros."""
    expr = (f'100 * homelab_storage_pool_used_bytes{{{h}}} / homelab_storage_pool_size_bytes{{{h}}} or '
            f'(label_replace({disco_pct(h)}, "pool", "$1", "mountpoint", "(.*)") '
            f'unless on (host) homelab_storage_pool_size_bytes{{{h}}})')
    p = barras("Almacenamiento", [consulta(expr, "{{pool}}", instant=True)], x, y, w, ht,
               nombre="${__field.labels.pool}")
    p["options"].update(namePlacement="top", orientation="horizontal", text={"titleSize": 16, "valueSize": 26})
    return p


# Sensor (chip_name de hwmon) → nombre que se lee
SENSORES = [("amdgpu", "Gráfica integrada"), ("nvme", "SSD NVMe"), ("prom21.*", "Chipset (USB)"),
            ("pch.*", "Chipset"), ("r8169.*|i350.*|e1000.*|igb.*|atlantic.*", "Tarjeta de red"),
            ("iwlwifi.*", "Wifi"), ("acpitz", "Placa (ACPI)"), ("gigabyte_wmi|hp.*", "Placa base"),
            ("jc42", "Memoria RAM")]
CPU_CHIP = 'chip=~".*coretemp.*|pci0000:00_0000:00:18_3"'


def lcd_temp(titulo, targets, x, y, maximo, umbrales, nombre=None, desc=None):
    p = barras(titulo, targets, x, y, 8, 10, "celsius", maximo, umbrales, desc, nombre)
    p["fieldConfig"]["defaults"].update(decimals=0, noValue="Sin sensores")
    p["options"].update(orientation="horizontal", namePlacement="left", text={"titleSize": 13, "valueSize": 16})
    return p


def temperaturas(h, y):
    normal = pasos((None, "green"), (70, "orange"), (85, "red"))
    otros = (f'label_replace(node_hwmon_temp_celsius{{{h},chip!~".*coretemp.*|pci0000:00_0000:00:18_3"}} '
             f'* on (host, chip) group_left (chip_name) node_hwmon_chip_names, "nombre", "$1", "chip_name", "(.*)")')
    for patron, nombre in SENSORES:
        otros = f'label_replace({otros}, "nombre", "{nombre}", "chip_name", "{patron}")'
    placa = lcd_temp("CPU, placa y componentes", [
        consulta(f'max(node_hwmon_temp_celsius{{{h},{CPU_CHIP},sensor="temp1"}})', "Procesador", "A", instant=True),
        consulta(f"max by (nombre) ({otros})", "{{nombre}}", "B", instant=True),
        consulta(f"max(nvidia_smi_temperature_gpu{{{h}}})", "Gráfica NVIDIA", "C", instant=True),
    ], 0, y, 100, normal)

    por_nucleo = (f'node_hwmon_temp_celsius{{{h}}} * on (host, chip, sensor) group_left (label) '
                  f'node_hwmon_sensor_label{{label=~"Core.*"}}')
    uso = (f'label_replace(label_replace(100 * (1 - sum by (host, cpu) '
           f'(rate(node_cpu_seconds_total{{mode="idle",{h}}}[5m]))), "label", "CPU $1", "cpu", "(.*)"), '
           f'"label", "CPU 0$1", "cpu", "([0-9])")')
    sin_sensor = f'unless on (host) node_hwmon_sensor_label{{{h},label=~"Core.*"}}'
    nucleos_ = lcd_temp("Núcleos", [
        consulta(f'({por_nucleo}) or ({uso} and on (cpu) node_cpu_seconds_total{{mode="idle",cpu=~"[0-9]",{h}}} '
                 f'{sin_sensor})', "{{label}}", "A", instant=True),
        consulta(f'{uso} and on (cpu) node_cpu_seconds_total{{mode="idle",cpu=~"[0-9]{{2,}}",{h}}} {sin_sensor}',
                 "{{label}}", "B", instant=True)], 8, y, 100, normal, "${__field.labels.label}",
        "Temperatura de cada núcleo. Si el equipo no la publica (el Ryzen del PC, el firewall), su uso en %.")
    nucleos_["fieldConfig"]["overrides"] = [{"matcher": {"id": "byRegexp", "options": "CPU .*"},
                                             "properties": [{"id": "unit", "value": "percent"}]}]
    discos = lcd_temp("Discos", [consulta(
        f'max by (device, model_name) (smartctl_device_temperature{{{h},temperature_type="current"}} '
        f'* on (host, device) group_left (model_name) smartctl_device)', "{{device}} · {{model_name}}",
        instant=True)], 16, y, 70, pasos((None, "green"), (45, "orange"), (55, "red")),
        "${__field.labels.device} · ${__field.labels.model_name}",
        "Vacío en VM y LXC: los discos los ve su Proxmox.")
    historial = serie("Historial de temperaturas", [
        consulta(t["expr"], t["legendFormat"], t["refId"]) for t in placa["targets"]],
        0, y + 10, 24, 9, "celsius", relleno=0)
    del historial["fieldConfig"]["defaults"]["min"]
    historial["options"]["legend"] = leyenda_tabla("min", "max", "mean", "lastNotNull")
    return [placa, nucleos_, discos, historial]


def leyenda_tabla(*calcs, donde="right"):
    return {"displayMode": "table", "placement": donde, "calcs": list(calcs)}


def trafico(titulo, sentido, h, x, y):
    """Entrada o salida desglosada según lo que tenga el equipo."""
    ebpf = f'ebpf_exporter_app_network_bytes_total{{{h},direction="{"rx" if sentido == "receive" else "tx"}"}}'
    vms = 'pve_guest_info{template="0",node="$host"}'
    # Los contenedores con la red del host dan el tráfico de todo el equipo: fuera
    red_host = (f'group by (host, name) (container_network_{sentido}_bytes_total'
                f'{{{h},interface=~"br-.*|docker.*|macvlan.*|vlan.*|en.*"}})')
    interfaces = (
        f'(rate(node_network_{sentido}_bytes_total{{{h},host!~"wks-.*",{NIC}}}[$__rate_interval]) > 0) unless on (host) '
        f'(group by (host) (last_over_time(container_last_seen{{{h}}}[7d])) or '
        f'group by (host) (last_over_time({ebpf}[7d])) or '
        f'group by (host) (label_replace(last_over_time({vms}[1h]), "host", "$1", "node", "(.*)")))')
    p = serie(titulo, [
        consulta(f'topk(10, sum by (comm) (rate({ebpf}[$__rate_interval])))', "{{comm}}", "A"),
        consulta(f'sum by (name) (rate(container_network_{sentido}_bytes_total{{{h},name!="",interface=~"eth.*"}}'
                 f'[$__rate_interval]) unless on (host, name) {red_host}) > 0', "{{name}}", "B"),
        consulta(f'sum by (name) (rate(pve_network_{sentido}_bytes_total[5m]) * on (id) group_left (name) {vms}) > 0',
                 "{{name}}", "C"),
        consulta(interfaces, "{{device}}", "D"),
    ], x, y, 12, 10, "Bps", "Por proceso en el PC, por contenedor en los hosts con Docker, por VM o LXC en "
                            "Proxmox y por interfaz en el resto. Los contenedores con la red del host no salen: su cifra "
                            "es la de todo el equipo.", relleno=30)
    p["fieldConfig"]["defaults"]["custom"]["gradientMode"] = "opacity"
    p["options"]["legend"] = {**leyenda_tabla("mean", "lastNotNull"), "sortBy": "Mean", "sortDesc": True}
    return p


def donut(h, y):
    """Un donut por pool o punto de montaje; Grafana lo repite con la variable «almacen»."""
    usado = (f'max(homelab_storage_pool_used_bytes{{{h},pool="$almacen"}}) or '
             f'max(node_filesystem_size_bytes{{{h},mountpoint="$almacen"}} - '
             f'node_filesystem_avail_bytes{{{h},mountpoint="$almacen"}})')
    libre = (f'max(homelab_storage_pool_size_bytes{{{h},pool="$almacen"}} - '
             f'homelab_storage_pool_used_bytes{{{h},pool="$almacen"}}) or '
             f'max(node_filesystem_avail_bytes{{{h},mountpoint="$almacen"}})')
    p = panel("piechart", "${almacen:text}", [consulta(libre, "Libre", "A", instant=True),
                                       consulta(usado, "Usado", "B", instant=True)],
              0, y, 6, 8, "bytes", None, {"decimals": 1},
              options={"pieType": "donut", "reduceOptions": {"calcs": ["lastNotNull"]},
                       "legend": {"displayMode": "table", "placement": "bottom", "values": ["value", "percent"]}})
    p["fieldConfig"]["overrides"] = [por_nombre("Libre", color={"mode": "fixed", "fixedColor": "green"}),
                                     por_nombre("Usado", color={"mode": "fixed", "fixedColor": "red"})]
    p.update(repeat="almacen", repeatDirection="h", maxPerRow=4)
    return p


def disco_es(titulo, verbo, h, x, y):
    bsd = "read" if verbo == "read" else "write"
    nombre = "read" if verbo == "read" else "written"
    p = serie(titulo, [consulta(
        f'rate(node_disk_{nombre}_bytes_total{{{h},device!~"loop.*|ram.*|dm-.*|zd.*"}}[$__rate_interval]) or '
        f'rate(node_devstat_bytes_total{{{h},type="{bsd}"}}[$__rate_interval])', "{{device}}")],
        x, y, 12, 8, "Bps", relleno=15)
    p["options"]["legend"] = leyenda_tabla("max", "mean", "lastNotNull", donde="bottom")
    return p


def host():
    h = 'host="$host"'
    variable = {"name": "host", "label": "Equipo", "type": "query", "datasource": DS,
                "query": {"query": "label_values(node_uname_info, host)", "refId": "v"},
                "definition": "label_values(node_uname_info, host)", "refresh": 2, "sort": 1,
                "current": {"selected": True, "text": "pve-main", "value": "pve-main"}}

    # Cada opción lleva el nombre y, como texto, el nombre con su tamaño total (título del donut)
    total = ('homelab_storage_pool_size_bytes{host="$host"} or '
             f'(label_replace(node_filesystem_size_bytes{{host="$host",{FS}}}, "pool", "$1", "mountpoint", "(.*)") '
             f'and on (host, mountpoint) {disco_pct(h)} '
             'unless on (host) homelab_storage_pool_size_bytes{host="$host"})')

    def con_tamano(filtro, divisor, unidad):
        return (f'label_join(label_replace(count_values by (pool) ("n", round((max by (pool) ({total}) '
                f'{filtro}) / {divisor}, 0.1)), "n", "$1 {unidad}", "n", "(.*)"), "titulo", " · ", "pool", "n")')

    consulta_almacen = (f'query_result({con_tamano(">= 1099511627776", 1099511627776, "TiB")} or '
                        f'{con_tamano("< 1099511627776", 1073741824, "GiB")})')
    almacen = {"name": "almacen", "type": "query", "datasource": DS, "hide": 2, "refresh": 2, "sort": 1,
               "query": {"query": consulta_almacen, "refId": "v"}, "definition": consulta_almacen,
               "regex": '/pool="(?<value>[^"]+)".*titulo="(?<text>[^"]+)"/', "multi": True, "includeAll": True,
               "current": {"selected": True, "text": "All", "value": "$__all"}}

    def modo(nombre, modos, color):
        expr = (f'100 * sum(rate(node_cpu_seconds_total{{mode=~"{modos}",{h}}}[$__rate_interval])) / '
                f'scalar(count(node_cpu_seconds_total{{mode="idle",{h}}}))')
        return (nombre, expr, color)

    modos = [modo("Sistema", "system", "yellow"), modo("Usuario", "user|nice", "blue"),
             modo("Iowait", "iowait", "red"), modo("IRQ", "irq|softirq|interrupt", "orange"),
             modo("Otros", "steal", "purple"), modo("Libre", "idle", "green")]

    def colores(pares):
        return [por_nombre(n, color={"mode": "fixed", "fixedColor": c}) for n, c in pares]

    paneles = [
        fila("Resumen de CPU, memoria y disco", 0),
        caja("Encendido", uptime(h), 0, 9, "dtdurations", fondo_="orange", decimales=2),
        caja("Núcleos", nucleos(h), 9, 3, color="green"),
        caja("RAM total", ram_total(h), 12, 4, "bytes"),
        caja("Swap total", swap_total(h), 16, 4, "bytes"),
        caja("Disco raíz total", f'node_filesystem_size_bytes{{{h},mountpoint="/"}}', 20, 4, "bytes"),
        medidor("CPU ocupada", cpu(h), 0, 5, 4, 6,
                desc="En los LXC (docker-main, docker-aux) CPU, carga, disco y temperaturas son los de su Proxmox."),
        medidor("RAM usada", ram_pct(h), 4, 5, 4, 6),
        temperatura_cpu(h, 8, 5, 4, 6),
        medidor("Carga 5 min", carga_pct(5, h), 12, 5, 3, 6, desc="Carga entre número de núcleos."),
        medidor("Carga 15 min", carga_pct(15, h), 15, 5, 3, 6, desc="Carga entre número de núcleos."),
        medidor("Swap usada", f'100 * {swap_usada(h)} / ({swap_total(h)} > 0)', 18, 5, 3, 6,
                desc="«–» si el equipo no tiene swap."),
        medidor("Disco raíz", disco_pct(f'{h},mountpoint="/"'), 21, 5, 3, 6),
        vm_tabla(0, 11, 14, 8),
        almacenamiento(h, 14, 11, 10, 8),

        fila("Temperaturas", 19),
        *temperaturas(h, 20),

        fila("Red", 39),
        trafico("Tráfico de entrada", "receive", h, 0, 40),
        trafico("Tráfico de salida", "transmit", h, 12, 40),
        serie("Total por interfaz: recibido (+) y enviado (−)", [
            consulta(f'rate(node_network_receive_bytes_total{{{h},{NIC}}}[$__rate_interval])', "↓ {{device}}"),
            consulta(f'-rate(node_network_transmit_bytes_total{{{h},{NIC}}}[$__rate_interval])', "↑ {{device}}", "B")],
            0, 50, 24, 8, "Bps", relleno=30),

        fila("Discos", 58),
        donut(h, 59),
        disco_es("Lectura por disco", "read", h, 0, 67),
        disco_es("Escritura por disco", "write", h, 12, 67),

        fila("CPU y memoria", 75),
        serie("CPU", [consulta(e, n, chr(65 + i)) for i, (n, e, _) in enumerate(modos)], 0, 76, 12, 8, "percent",
              apilado=True, relleno=40, maximo=100, overrides=colores([(n, c) for n, _, c in modos])),
        serie("Memoria", [
            consulta(ram_usada(h), "Usada", "A"),
            consulta(f'(node_memory_MemAvailable_bytes{{{h}}} - node_memory_MemFree_bytes{{{h}}}) or '
                     f'(node_memory_inactive_bytes{{{h}}} + node_memory_cache_bytes{{{h}}})', "Caché y buffers", "B"),
            consulta(f'node_memory_MemFree_bytes{{{h}}} or node_memory_free_bytes{{{h}}}', "Libre", "C"),
            consulta(swap_usada(h), "Swap usada", "D"),
            consulta(ram_total(h), "Total", "E"),
        ], 12, 76, 12, 8, "bytes", relleno=40, overrides=colores(
            [("Usada", "yellow"), ("Caché y buffers", "blue"), ("Libre", "green"), ("Swap usada", "red")]) + [
            por_nombre(n, custom__stacking={"mode": "normal"}) for n in ("Usada", "Caché y buffers", "Libre")] + [
            por_nombre("Total", custom__fillOpacity=0, color={"mode": "fixed", "fixedColor": "text"})]),
        serie("Espacio usado", [consulta(disco_pct(h), "{{mountpoint}}")], 0, 84, 24, 8, "percent", maximo=100),

        fila("Discos físicos (SMART)", 92, True, [
            tabla("Estado SMART", [
                ("SMART", f'max by (device) (smartctl_device_smart_status{{{h}}})', celda_estado("Bien", "FALLO")),
                ("Temperatura", f'max by (device) (smartctl_device_temperature{{{h},temperature_type="current"}})',
                 {"unit": "celsius"}),
                ("Desgaste", f'max by (device) (smartctl_device_percentage_used{{{h}}})', {"unit": "percent"}),
            ], 0, 93, 24, 7, ["device"], "Vacío en VM y LXC: los discos los ve su Proxmox."),
        ]),
        fila("Contenedores (solo hosts con Docker)", 93, True, [
            serie("CPU por contenedor (% de un núcleo)", [consulta(
                f'100 * sum by (name) (rate(container_cpu_usage_seconds_total{{{h},name!=""}}[$__rate_interval]))',
                "{{name}}")], 0, 94, 12, 10, "percent", relleno=20, apilado=True),
            serie("RAM por contenedor", [consulta(
                f'sum by (name) (container_memory_working_set_bytes{{{h},name!=""}})', "{{name}}")],
                12, 94, 12, 10, "bytes", relleno=20, apilado=True),
        ]),
        fila("GPU (solo el PC)", 94, True, [
            medidor("Uso de GPU", f'100 * nvidia_smi_utilization_gpu_ratio{{{h}}}', 0, 95, 4, 7),
            medidor("VRAM usada", f'100 * nvidia_smi_memory_used_bytes{{{h}}} / nvidia_smi_memory_total_bytes{{{h}}}',
                    4, 95, 4, 7),
            serie("Temperatura de GPU", [consulta(f'nvidia_smi_temperature_gpu{{{h}}}', "GPU")],
                  8, 95, 8, 7, "celsius"),
            serie("Consumo de GPU", [consulta(f'nvidia_smi_power_draw_watts{{{h}}}', "GPU")], 16, 95, 8, 7, "watt"),
        ]),
    ]
    return dashboard("homelab-host", "Homelab · Host", ["homelab", "nodos"], [variable, almacen], paneles)


FPS = pasos((None, "red"), (30, "orange"), (60, "green"))
# Motivo de nvidia_smi_clocks_event_reasons_* → nombre y color. «reliability» no está: casi siempre
# vale 1 y solo dice que la GPU está en su tope de voltaje.
MOTIVOS_GPU = [("sw_power_cap", "Límite de potencia", "orange"),
               ("sw_thermal_slowdown", "Temperatura (driver)", "red"),
               ("hw_thermal_slowdown", "Temperatura (hardware)", "dark-red"),
               ("hw_slowdown", "Frenado por hardware", "purple"),
               ("hw_power_brake_slowdown", "Freno de la alimentación", "blue")]


def esperas():
    """Lo que hace esperar a los programas sin ser la GPU, para cruzarlo con los tirones."""
    def de(recurso):
        return f'100 * rate(node_pressure_{recurso}_waiting_seconds_total{{job="workstation"}}[30s])'

    swap = "Lectura de swap"
    p = serie("Esperas del sistema", [
        consulta(de("cpu"), "CPU", "A"), consulta(de("memory"), "Memoria", "B"), consulta(de("io"), "Disco", "C"),
        consulta('rate(node_vmstat_pswpin{job="workstation"}[30s]) * 4096', swap, "D")], 0, 0, 24, 8, "percent",
        "Parte del tiempo en que algún programa espera por CPU, memoria o disco. Si un tirón coincide con un pico "
        "de aquí, no viene de la GPU. Es de todo el equipo, no solo del juego.", relleno=30, overrides=[
            por_nombre(swap, unit="Bps", custom__axisPlacement="right", custom__fillOpacity=0,
                       color={"mode": "fixed", "fixedColor": "red"})])
    p["options"]["legend"] = leyenda_tabla("max", "mean", "lastNotNull")
    return p


def partidas():
    def de(metrica):
        return (f'max by (game, start, settings, build) '
                f'(last_over_time(mangohud_session_{metrica}{{job="workstation_fps"}}[$__range]))')

    inicio = de("start_timestamp_seconds")

    def ultima(metrica):
        return f'{de(metrica)} and on (game, start) ({inicio} == scalar(max({inicio})))'

    titulo = caja("Última partida", ultima("start_timestamp_seconds"), 0, 9, fondo_="orange")
    titulo["description"] = ("Fechada por su inicio, aunque acabe pasada la medianoche. La partida en curso no sale "
                             "hasta que se cierra su registro de MangoHud.")
    titulo["fieldConfig"]["defaults"]["displayName"] = "${__field.labels.game} · ${__field.labels.start}"
    titulo["options"].update(textMode="name", text={"titleSize": 28})
    cajas = [titulo, caja("Duración", ultima("duration_seconds"), 9, 3, "dthms")]
    for i, (nombre, metrica) in enumerate([("FPS medio", "fps_avg"), ("1 % bajo", "fps_low_1"),
                                           ("0,1 % bajo", "fps_low_01")]):
        p = caja(nombre, ultima(metrica), 12 + 4 * i, 4)
        p["fieldConfig"]["defaults"]["thresholds"] = FPS
        cajas.append(p)
    celda = {"decimals": 0, "min": 0, "thresholds": FPS, "custom__cellOptions": LCD, "custom__minWidth": 130}
    t = tabla("Resumen por partida", [
        ("Duración", de("duration_seconds"), {"unit": "dthms", "decimals": 0}),
        ("FPS medio", de("fps_avg"), celda),
        ("1 % bajo", de("fps_low_1"), celda),
        ("0,1 % bajo", de("fps_low_01"), celda),
        ("Tirones/min", f'60 * {de("stutters")} / {de("duration_seconds")}', {"decimals": 1}),
        ("GPU a tope", f'100 * {de("gpu_busy_ratio")}', {"unit": "percent", "decimals": 0}),
        ("GPU máx.", de("gpu_temp_max_celsius"), {"unit": "celsius", "decimals": 0}),
        ("CPU máx.", de("cpu_temp_max_celsius"), {"unit": "celsius", "decimals": 0}),
        ("VRAM máx.", de("vram_max_bytes"), {"unit": "bytes", "decimals": 1}),
        ("Consumo máx.", de("gpu_power_max_watts"), {"unit": "watt", "decimals": 0}),
    ], 0, 0, 24, 8, ["start", "game", "settings", "build"],
        "Las últimas 20 partidas de 30 días, calculadas con los CSV de MangoHud al cerrarse el registro. Los "
        "registros del mismo juego con menos de un minuto entre ellos cuentan como una partida; las de menos de "
        "un minuto no salen. MangoHud toma una muestra cada 100 ms: los bajos son aproximados, sobre todo el "
        "0,1 % en partidas cortas, y puede haber más tirones de los que se ven. Tirón: una muestra que tarda más del "
        "doble que las de alrededor. GPU a tope: tiempo con la GPU al 95 % o más; si es bajo, frena otra cosa (CPU, "
        "límite de FPS o sincronización vertical). Ajustes y versión: los del juego al cerrarse el registro; en "
        "Kingdom Come los números del escalado son los del fichero del juego.")
    t["options"]["sortBy"] = [{"displayName": "Inicio", "desc": True}]
    t["fieldConfig"]["defaults"]["noValue"] = "Sin partidas registradas"
    t["fieldConfig"]["overrides"] += [por_nombre("start", displayName="Inicio"), por_nombre("game", displayName="Juego"),
                                     por_nombre("settings", displayName="Ajustes", custom__minWidth=260),
                                     por_nombre("build", displayName="Versión")]
    return [cajas, [t], [zonas()]]


ZONA = 'mangohud_zone{job="workstation_fps"}'


def zonas():
    """Lo que se vio en cada zona: FPS medios de 5 s mientras se estaba en ella."""
    fps = f'(mangohud_fps{{job="workstation_fps"}} * on (game) group_left (zone) {ZONA})[$__range:5s]'
    t = tabla("FPS por zona", [
        ("Tiempo", f"5 * sum by (game, zone) (count_over_time({fps}))", {"unit": "dthms", "decimals": 0}),
        ("FPS medio", f"avg by (game, zone) (avg_over_time({fps}))",
         {"decimals": 0, "min": 0, "thresholds": FPS, "custom__cellOptions": LCD, "custom__minWidth": 130}),
        ("Peor momento", f"min by (game, zone) (min_over_time({fps}))",
         {"decimals": 0, "thresholds": FPS, "custom__cellOptions": {"type": "color-text"}}),
    ], 0, 0, 24, 8, ["game", "zone"],
        "Zonas del periodo elegido, de los juegos que las publican (Path of Exile 2). «Peor momento»: la media de "
        "5 s más baja, no un fotograma suelto. Las mismas zonas salen como franjas en FPS, frametime y esperas.")
    t["options"]["sortBy"] = [{"displayName": "Tiempo", "desc": True}]
    t["fieldConfig"]["defaults"]["noValue"] = "Sin zonas en el periodo"
    t["fieldConfig"]["overrides"] += [por_nombre("game", displayName="Juego"), por_nombre("zone", displayName="Zona")]
    return t


def anotar_zonas():
    """Franja por zona en las gráficas de juego. Va después de estilo.py, que da los id de los paneles."""
    ruta = DIR / "pc-gaming.json"
    d = json.loads(ruta.read_text())
    ids = [p["id"] for p in d["panels"] if p["title"] in ("FPS del juego", "Frametime", "Esperas del sistema")]
    d["annotations"] = {"list": [{
        "name": "Zonas", "datasource": DS, "enable": True, "iconColor": "purple", "expr": ZONA, "step": "10s",
        "titleFormat": "{{zone}}", "textFormat": "", "tagKeys": "game", "useValueForTime": False,
        "filter": {"exclude": False, "ids": ids}}]}
    escribir("pc-gaming.json", d)


def limite_gpu():
    j = '{job="workstation_gpu"}'
    consumo, limite = f"nvidia_smi_power_draw_watts{j}", f"nvidia_smi_enforced_power_limit_watts{j}"
    motivo = "nvidia_smi_clocks_event_reasons_"
    tiempo = lcd_temp("Tiempo limitada, por motivo", [
        consulta(f"100 * avg_over_time({motivo}{m}{j}[$__range])", n, chr(65 + i), instant=True)
        for i, (m, n, _) in enumerate(MOTIVOS_GPU)], 4, 0, 100, pasos((None, "green"), (5, "orange"), (20, "red")),
        desc="Parte del periodo elegido en que el driver ha bajado los relojes por cada motivo. El tope de voltaje, "
             "que es lo normal, no cuenta.")
    tiempo["fieldConfig"]["defaults"].update(unit="percent", decimals=2, noValue="–")
    historial = serie("Consumo, límite y motivos", [
        consulta(consumo, "Consumo", "A"), consulta(limite, "Límite", "B"),
        *(consulta(f"max_over_time({motivo}{m}{j}[$__interval])", n, chr(67 + i))
          for i, (m, n, _) in enumerate(MOTIVOS_GPU))], 12, 0, 12, 10, "watt",
        "Una franja de color marca cuándo se limita la GPU y por qué. «Max» en Sí: ha pasado alguna vez en el periodo.",
        relleno=30, overrides=[
            por_nombre("Consumo", color={"mode": "fixed", "fixedColor": "green"}),
            por_nombre("Límite", color={"mode": "fixed", "fixedColor": "text"}, custom__fillOpacity=0)] + [
            por_nombre(n, color={"mode": "fixed", "fixedColor": c}, unit="none", min=0, max=1,
                       mappings=[{"type": "value", "options": {"0": {"text": "No"}, "1": {"text": "Sí"}}}],
                       custom__axisPlacement="hidden", custom__lineWidth=0, custom__fillOpacity=35,
                       custom__lineInterpolation="stepAfter") for _, n, c in MOTIVOS_GPU])
    historial["interval"] = "10s"  # dos lecturas por punto: el scrape es cada 5 s
    historial["options"]["legend"] = leyenda_tabla("max", "lastNotNull")
    return [[medidor("Consumo sobre el límite", f"100 * {consumo} / {limite}", 0, 0), tiempo, historial],
            [caja("Límite de potencia", limite, 0, 4, "watt")]]


def pc_gaming():
    """Cambia solo «Esperas del sistema» y las secciones «Partidas» y «Límite de la GPU», debajo de FPS y frametime."""
    d = json.loads((DIR / "pc-gaming.json").read_text())
    d["graphTooltip"] = 1  # el cursor se ve a la vez en todas las gráficas
    franjas = [[esperas()]] + partidas() + limite_gpu()
    propios = {p["title"] for f in franjas for p in f}
    d["panels"] = [p for p in d["panels"] if p["title"] not in propios]
    y = next(p for p in d["panels"] if p["title"] == "Frametime")["gridPos"]["y"]
    for i, franja in enumerate(franjas, 1):
        for p in franja:
            p["gridPos"]["y"] = y + i / 10  # solo da el orden: estilo.py apila los paneles
    d["panels"] += [p for f in franjas for p in f]
    return d


def escribir(nombre, d):
    (DIR / nombre).write_text(json.dumps(d, indent=2, ensure_ascii=False) + "\n")


def main():
    actual = json.loads((DIR / "homelab-vision-global.json").read_text())
    mapa = next(p for p in actual["panels"] if p["type"] == "row" and p["title"] == "Mapa")
    escribir("homelab-vision-global.json", vision_global(mapa))
    escribir("homelab-host.json", host())
    escribir("homelab-red.json", red_dashboard())
    escribir("homelab-contenedores.json", contenedores_dashboard())
    escribir("pc-gaming.json", pc_gaming())
    estilo.aplicar()
    anotar_zonas()


if __name__ == "__main__":
    main()
