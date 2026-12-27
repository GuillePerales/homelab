# grafana

Despliega Grafana en el host del grupo `monitoring` (docker-aux) como los roles
`prometheus` y `alertmanager`: compose del repo en `/opt/grafana` con
`docker compose -p grafana`, datos y provisioning en `/srv/grafana`.

- **Provisioning por ficheros**: datasource `Prometheus` (uid `prometheus`, por
  la IP del contenedor en srv-net) y dashboards desde `files/dashboards/*.json`,
  en la carpeta `Homelab`. Los dashboards no se editan en la interfaz
  (`allowUiUpdates: false`): se cambian en el JSON y se relanza el rol.
- **Contraseña de admin**: no vive en el repo. Se pasa por entorno al lanzar el
  playbook (`GRAFANA_ADMIN_PASS`); si no viene y ya hay un `.env` en el host,
  se conserva la existente. Grafana solo la usa al crear la base de datos.
- **`Homelab · Visión global`**: resumen de todos los equipos (cifras generales, tabla con estado, CPU, carga, RAM,
  disco y temperatura de cada uno, almacenes, alertas y comparativas). El nombre de cada equipo abre su detalle.
- **`Homelab · Host`**: detalle del equipo elegido en el desplegable (medidores, CPU, memoria, red, disco y
  temperaturas, y filas plegadas de SMART, VM/LXC, contenedores y GPU). Los dos salen de
  `python3 infrastructure/scripts/grafana-host/generar.py`, que conserva la fila «Mapa».
- **`PC · Gaming`**: «Esperas del sistema» y las secciones «Partidas» y «Límite de la GPU» salen también de
  `generar.py`, con las piezas de `Homelab · Host`; el resto del JSON se edita a mano.
- **Formato común**: cabeceras y secciones de los demás dashboards salen de
  `python3 infrastructure/scripts/grafana-host/estilo.py` (solo disposición y formato; busca los paneles por título).
- **Dashboards incluidos**: `Homelab · Contenedores` (cAdvisor: contenedores, RAM, CPU, red, disco, arranques
  recientes y OOM, con selector de host y de stack). `Homelab · Discos` (smartctl_exporter: estado SMART, temperatura, errores, escrituras
  acumuladas y desgaste de SSD y NVMe). `Homelab · K3s` (kube-state-metrics, cAdvisor del kubelet y API server: pods, reinicios, CPU y RAM por namespace, latencia y etcd). Los de HTTP y consumo llegan con sus exporters.
- **`PC · Sesiones de juego`**: horas por día y juego del historial de sesiones de playlog (`playlog_dia_segundos`,
  `playlog_en_curso`), que el PC publica por el collector textfile de node_exporter. Sin generador, el JSON se edita a mano.
  Cada día es una serie: el selector de tiempo recorta por el momento del scrape, no por la fecha del día.
- **`PC · Sesiones de juego (central)`**: las mismas horas y la lista de sesiones, sin límite de tiempo y por equipo,
  desde la base central de playlog (`gaming/playlog`, datasource `Playlog`, dirección en `grafana_playlog_url`).
  El selector de tiempo filtra por el día en que se jugó. Sin generador, el JSON se edita a mano.
- **`Homelab · Vulnerabilidades`**: métricas `trivy_scan_*` del escaneo semanal con Trivy
  (rol `trivy_scan`): totales de CRITICAL y HIGH con arreglo, imágenes sin escanear, antigüedad
  del último escaneo, las diez peores imágenes, la evolución semanal y la tabla de todas, con
  selector de host. Lo genera `infrastructure/scripts/trivy-scan/dashboard.py`.
- **Mapa de la infraestructura**: fila plegada «Mapa» de `Homelab · Visión global`, con un
  panel Canvas (red, hosts, VM/LXC y contenedores). El color de cada caja sigue el estado en
  vivo de Prometheus; el dibujo no es editable en la interfaz, sale de
  `infrastructure/scripts/grafana-mapa/generar.py` (inventario dentro del script). Tras
  cambiarlo: `python3 infrastructure/scripts/grafana-mapa/generar.py` y relanzar el rol.
- **`Salud · Body Ops`**: métricas personales del Garmin (FC, sueño, HRV, pasos y entrenamiento). No salen de
  Prometheus: las sirve el servicio `salud` (`GET /grafana/TABLA`) y las lee el datasource `Salud`, con el plugin
  Infinity (uid `salud`, dirección en `grafana_salud_url`). Lo genera
  `python3 infrastructure/scripts/grafana-salud/generar.py`. Con un periodo relativo, cada panel usa su propio rango
  (30 días o un año) y solo la sección «Detalle» sigue el selector; con fechas fijas, todos siguen el selector.
- **`Salud · Sesión`**: detalle de un entrenamiento (FC, ritmo, cadencia, altitud, zonas y vueltas), de
  `GET /grafana/sesion?id=N`. Se abre desde la tabla de sesiones de `Salud · Body Ops` o con su desplegable. Sale del
  mismo `generar.py`.
- Comprueba al final que Grafana responde, que el datasource conecta con
  Prometheus y que los dashboards están cargados.

Uso:

    GRAFANA_ADMIN_PASS=... ansible-playbook playbooks/monitoring.yml --tags grafana

## Ventana de `rate()` en los paneles de exporters que se leen cada minuto

El `$__rate_interval` de Grafana vale como mínimo 4 veces el intervalo de scrape del datasource (15 s, o sea 1 min).
Los jobs de Proxmox, OPNsense, SMART, Blackbox y qBittorrent se leen **cada minuto**, y un `rate()` sobre una ventana
de 1 minuto con un dato por minuto casi nunca tiene los dos puntos que necesita: el panel sale en «No data» aunque los
datos existan. Esos paneles usan una ventana fija de `[5m]`; los de node_exporter (15 s) siguen con `$__rate_interval`.
Al validar un panel nuevo, probarlo en Grafana (o con `/api/ds/query`) y no solo con una consulta instantánea.

