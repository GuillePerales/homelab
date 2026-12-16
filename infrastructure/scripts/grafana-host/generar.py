#!/usr/bin/env python3
"""Genera «Homelab · Visión global» (resumen de todos los equipos) y «Homelab · Host» (detalle
del equipo elegido en el desplegable).

    python3 infrastructure/scripts/grafana-host/generar.py

De «Visión global» conserva la fila «Mapa», que genera grafana-mapa/generar.py. Todo lo demás
de los dos JSON sale de aquí; se despliega con el rol grafana
(ansible-playbook playbooks/monitoring.yml --tags grafana).
"""
import json
import pathlib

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
    return f'100 * (1 - node_filesystem_avail_bytes{{{sel}}} / node_filesystem_size_bytes{{{sel}}})'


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
                 {"min": 0, "max": 100, "decimals": 1, "thresholds": SEMAFORO, "noValue": "–"},
                 options={"reduceOptions": {"calcs": ["lastNotNull"]}, "showThresholdMarkers": True})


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
                 options={"orientation": "horizontal", "displayMode": "gradient", "showUnfilled": True,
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


def celda_estado(si="Arriba", no="Caído"):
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
def vision_global(mapa):
    t = 'host=~".+"'
    equipos = 'up{job=~"node|workstation"}'
    paneles = [
        stat("Arriba", f'count({equipos} == 1) or vector(0)', 0, 0, 3, 4, color=pasos((None, "green"))),
        stat("Caídos", f'count({equipos} == 0) or vector(0)', 3, 0, 3, 4,
             color=pasos((None, "green"), (1, "red")), desc="Incluye el PC de gaming cuando está apagado."),
        stat("Alertas", 'count(ALERTS{alertstate="firing"}) or vector(0)', 6, 0, 3, 4,
             color=pasos((None, "green"), (1, "red"))),
        stat("VM y LXC",
             'count((pve_up == 1) and on (id) pve_guest_info{template="0"}) or vector(0)', 9, 0, 3, 4),
        stat("Contenedores", 'count(time() - container_last_seen{name!="",host!="k3s-01"} < 90)', 12, 0, 3, 4),
        stat("Webs caídas", 'count(probe_success == 0) or vector(0)', 15, 0, 3, 4,
             color=pasos((None, "green"), (1, "red"))),
        stat("RAM global", f'100 * sum({ram_usada(t)}) / sum({ram_total(t)})', 18, 0, 3, 4, "percent",
             SEMAFORO, "Suma de todos los equipos; las VM y LXC cuentan también dentro de su Proxmox."),
        stat("Vatios CPU",
             'sum(sum by (host) (rate(node_rapl_package_joules_total[5m])))', 21, 0, 3, 4, "watt",
             desc="RAPL: solo el paquete de CPU de los equipos que lo exponen, no el consumo en el enchufe."),
    ]

    h = 'host=~".+"'
    paneles.append(tabla("Equipos (clic en el nombre para ver el detalle)", [
        ("Estado", f'max by (host) ({equipos})', celda_estado()),
        ("Encendido", f'max by (host) ({uptime(h)})', {"unit": "s", "decimals": 1}),
        ("Núcleos", nucleos(h), {"decimals": 0}),
        ("CPU", f'100 * (1 - avg by (host) (rate(node_cpu_seconds_total{{mode="idle"}}[5m])))', celda_pct()),
        ("Carga 5 min", carga_pct(5, h), celda_pct()),
        ("RAM total", f'max by (host) ({ram_total(h)})', {"unit": "bytes", "decimals": 0}),
        ("RAM", f'max by (host) ({ram_pct(h)})', celda_pct()),
        ("Disco /", f'max by (host) ({disco_pct('mountpoint="/"')})', celda_pct()),
        ("Temp. CPU", temp(h), {"unit": "celsius", "decimals": 0, "thresholds": pasos((None, "green"), (70, "orange"), (85, "red")),
                                "custom__cellOptions": {"type": "color-text"}}),
    ], 0, 4, 24, 11, ["host"], orden="host",
        enlace={"title": "Ver detalle de ${__value.text}",
                "url": "/d/homelab-host?var-host=${__value.text}&${__url_time_range}"}))
    paneles[-1]["fieldConfig"]["overrides"].append(por_nombre("host", displayName="Equipo"))
    paneles[-1]["transformations"][1]["options"]["indexByName"] = {
        n: i for i, n in enumerate(["host", "Estado", "Encendido", "Núcleos", "CPU", "Carga 5 min",
                                    "RAM total", "RAM", "Disco /", "Temp. CPU"])}

    pve = ('label_replace(label_replace({m}{{id=~"storage/.*"}}, "almacen", "$1 · $2", "id", "storage/([^/]+)/(.+)"),'
           ' "almacen", "$1 (compartido)", "id", "storage/[^/]+/((?:nas|pbs)-.+)")')
    paneles += [
        fila("Almacenamiento y alertas", 15),
        barras("NAS y discos de datos",
               [consulta(f'max by (host, mountpoint) ({disco_pct('host=~".+"')}'
                         ' and node_filesystem_size_bytes{mountpoint!="/"}) > 1', "{{host}} · {{mountpoint}}", instant=True)],
               0, 16, 8, 10, desc="Particiones y datasets aparte de la raíz; se omiten los que están por debajo del 1 %."),
        barras("Almacenes de Proxmox",
               [consulta(f'max by (almacen) (100 * {pve.format(m="pve_disk_usage_bytes")} / '
                         f'({pve.format(m="pve_disk_size_bytes")} > 0))', "{{almacen}}", instant=True)],
               8, 16, 8, 10),
        panel("table", "Alertas activas",
              [consulta('sum by (alertname, severity, host) (ALERTS{alertstate="firing"})', tabla=True)],
              16, 16, 8, 10, defaults={"noValue": "Sin alertas"},
              transformations=[{"id": "organize", "options": {
                  "excludeByName": {"Time": True, "Value": True},
                  "renameByName": {"alertname": "Alerta", "severity": "Gravedad", "host": "Equipo"}}}]),
        fila("Comparativa entre equipos", 26),
        serie("CPU (%)", [consulta(cpu('host=~".+"'), "{{host}}")], 0, 27, 12, 8, "percent", maximo=100, relleno=0),
        serie("RAM usada (%)", [consulta(ram_pct('host=~".+"'), "{{host}}")], 12, 27, 12, 8, "percent",
              maximo=100, relleno=0),
        serie("Red recibida (+) y enviada (−)", [
            consulta(f'sum by (host) (rate(node_network_receive_bytes_total{{{NIC}}}[$__rate_interval]))', "↓ {{host}}"),
            consulta(f'-sum by (host) (rate(node_network_transmit_bytes_total{{{NIC}}}[$__rate_interval]))',
                     "↑ {{host}}", "B")], 0, 35, 12, 8, "Bps", relleno=0),
        serie("Temperatura de CPU", [consulta(temp('host=~".+"'), "{{host}}")], 12, 35, 12, 8, "celsius", relleno=0),
        serie("Consumo de CPU por equipo (RAPL)",
              [consulta('sum by (host) (rate(node_rapl_package_joules_total[$__rate_interval]))', "{{host}}")],
              0, 43, 24, 7, "watt"),
    ]
    mapa["gridPos"] = {"x": 0, "y": 50, "w": 24, "h": 1}
    paneles.append(mapa)
    return dashboard("homelab-vision-global", "Homelab · Visión global", ["homelab", "nodos"], [], paneles, "now-6h")


# ── Host ────────────────────────────────────────────────────────────────────────
def host():
    h = 'host="$host"'
    variable = {"name": "host", "label": "Equipo", "type": "query", "datasource": DS,
                "query": {"query": "label_values(node_uname_info, host)", "refId": "v"},
                "definition": "label_values(node_uname_info, host)", "refresh": 2, "sort": 1,
                "current": {"selected": True, "text": "pve-main", "value": "pve-main"}}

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
        medidor("CPU ocupada", cpu(h), 0, 1, 3,
                desc="En los LXC (docker-main, docker-aux) CPU, carga, disco y temperaturas son los de su Proxmox."),
        medidor("Carga 5 min", carga_pct(5, h), 3, 1, 3, desc="Carga entre número de núcleos."),
        medidor("Carga 15 min", carga_pct(15, h), 6, 1, 3, desc="Carga entre número de núcleos."),
        medidor("RAM usada", ram_pct(h), 9, 1, 3),
        medidor("Swap usada", f'100 * {swap_usada(h)} / ({swap_total(h)} > 0)', 12, 1, 3,
                desc="«–» si el equipo no tiene swap."),
        medidor("Disco raíz", disco_pct(f'{h},mountpoint="/"'), 15, 1, 3),
        stat("Núcleos", nucleos(h), 18, 1, 3, 3),
        stat("Encendido", uptime(h), 21, 1, 3, 3, "s"),
        stat("Raíz", f'node_filesystem_size_bytes{{{h},mountpoint="/"}}', 18, 4, 2, 3, "bytes", desc="Tamaño del disco raíz."),
        stat("RAM", ram_total(h), 20, 4, 2, 3, "bytes"),
        stat("Swap", swap_total(h), 22, 4, 2, 3, "bytes"),

        fila("CPU, memoria, red y disco", 7),
        serie("CPU", [consulta(e, n, chr(65 + i)) for i, (n, e, _) in enumerate(modos)], 0, 8, 12, 8, "percent",
              apilado=True, relleno=40, maximo=100, overrides=colores([(n, c) for n, _, c in modos])),
        serie("Memoria", [
            consulta(ram_usada(h), "Usada", "A"),
            consulta(f'(node_memory_MemAvailable_bytes{{{h}}} - node_memory_MemFree_bytes{{{h}}}) or '
                     f'(node_memory_inactive_bytes{{{h}}} + node_memory_cache_bytes{{{h}}})', "Caché y buffers", "B"),
            consulta(f'node_memory_MemFree_bytes{{{h}}} or node_memory_free_bytes{{{h}}}', "Libre", "C"),
            consulta(swap_usada(h), "Swap usada", "D"),
            consulta(ram_total(h), "Total", "E"),
        ], 12, 8, 12, 8, "bytes", relleno=40, overrides=colores(
            [("Usada", "yellow"), ("Caché y buffers", "blue"), ("Libre", "green"), ("Swap usada", "red")]) + [
            por_nombre(n, custom__stacking={"mode": "normal"}) for n in ("Usada", "Caché y buffers", "Libre")] + [
            por_nombre("Total", custom__fillOpacity=0, color={"mode": "fixed", "fixedColor": "text"})]),
        serie("Red: recibido (+) y enviado (−)", [
            consulta(f'rate(node_network_receive_bytes_total{{{h},{NIC}}}[$__rate_interval])', "↓ {{device}}"),
            consulta(f'-rate(node_network_transmit_bytes_total{{{h},{NIC}}}[$__rate_interval])', "↑ {{device}}", "B")],
            0, 16, 12, 8, "Bps", relleno=30),
        serie("Espacio usado", [consulta(disco_pct(h), "{{mountpoint}}")], 12, 16, 12, 8, "percent", maximo=100),
        serie("Lectura (+) y escritura (−) en disco", [
            consulta(f'rate(node_disk_read_bytes_total{{{h},device!~"loop.*|ram.*|dm-.*|zd.*"}}[$__rate_interval]) or '
                     f'rate(node_devstat_bytes_total{{{h},type="read"}}[$__rate_interval])', "lee {{device}}"),
            consulta(f'-rate(node_disk_written_bytes_total{{{h},device!~"loop.*|ram.*|dm-.*|zd.*"}}[$__rate_interval]) or '
                     f'-rate(node_devstat_bytes_total{{{h},type="write"}}[$__rate_interval])', "escribe {{device}}", "B")],
            0, 24, 12, 8, "Bps", relleno=30),
        serie("Temperaturas", [consulta(f'max by (chip) (node_hwmon_temp_celsius{{{h}}})', "{{chip}}")],
              12, 24, 12, 8, "celsius", relleno=0, desc="Sensores hwmon; las máquinas virtuales y el firewall no tienen."),

        fila("Discos físicos (SMART)", 32, True, [
            tabla("Estado SMART", [
                ("SMART", f'max by (device) (smartctl_device_smart_status{{{h}}})', celda_estado("Bien", "FALLO")),
                ("Temperatura", f'max by (device) (smartctl_device_temperature{{{h},temperature_type="current"}})',
                 {"unit": "celsius"}),
                ("Desgaste", f'max by (device) (smartctl_device_percentage_used{{{h}}})', {"unit": "percent"}),
            ], 0, 33, 24, 7, ["device"], "Vacío en VM y LXC: los discos los ve su Proxmox."),
        ]),
        fila("VM y LXC (solo Proxmox)", 32, True, [
            barras("CPU por VM o LXC", [consulta(
                f'100 * pve_cpu_usage_ratio * on (id) group_left (name) pve_guest_info{{template="0",node="$host"}}',
                "{{name}}", instant=True)], 0, 33, 12, 7, nombre="${__field.labels.name}"),
            barras("RAM usada por VM o LXC", [consulta(
                f'100 * (pve_memory_usage_bytes / pve_memory_size_bytes) * on (id) group_left (name) '
                f'pve_guest_info{{template="0",node="$host"}}', "{{name}}", instant=True)], 12, 33, 12, 7, nombre="${__field.labels.name}"),
        ]),
        fila("Contenedores (solo hosts con Docker)", 33, True, [
            serie("CPU por contenedor (% de un núcleo)", [consulta(
                f'100 * sum by (name) (rate(container_cpu_usage_seconds_total{{{h},name!=""}}[$__rate_interval]))',
                "{{name}}")], 0, 34, 12, 10, "percent", relleno=20, apilado=True),
            serie("RAM por contenedor", [consulta(
                f'sum by (name) (container_memory_working_set_bytes{{{h},name!=""}})', "{{name}}")],
                12, 34, 12, 10, "bytes", relleno=20, apilado=True),
        ]),
        fila("GPU (solo el PC)", 34, True, [
            medidor("Uso de GPU", f'100 * nvidia_smi_utilization_gpu_ratio{{{h}}}', 0, 35, 4, 7),
            medidor("VRAM usada", f'100 * nvidia_smi_memory_used_bytes{{{h}}} / nvidia_smi_memory_total_bytes{{{h}}}',
                    4, 35, 4, 7),
            serie("Temperatura de GPU", [consulta(f'nvidia_smi_temperature_gpu{{{h}}}', "GPU")],
                  8, 35, 8, 7, "celsius"),
            serie("Consumo de GPU", [consulta(f'nvidia_smi_power_draw_watts{{{h}}}', "GPU")], 16, 35, 8, 7, "watt"),
        ]),
    ]
    return dashboard("homelab-host", "Homelab · Host", ["homelab", "nodos"], [variable], paneles)


def escribir(nombre, d):
    (DIR / nombre).write_text(json.dumps(d, indent=2, ensure_ascii=False) + "\n")


def main():
    actual = json.loads((DIR / "homelab-vision-global.json").read_text())
    mapa = next(p for p in actual["panels"] if p["type"] == "row" and p["title"] == "Mapa")
    escribir("homelab-vision-global.json", vision_global(mapa))
    escribir("homelab-host.json", host())


if __name__ == "__main__":
    main()
