# Infraestructura Homelab

Homelab personal gestionado como infraestructura como código. Dos objetivos en paralelo: un stack self-hosted privado que sustituye servicios en la nube y un flujo DevOps construido con las herramientas que se usan en empresa.

**Versión:** 3.5 — Enero 2027  
**Estado:** fases 0–4, 4b, 7, 8 y 10 completadas  
**Limitaciones conocidas:** [lo que la plataforma no resuelve](LIMITATIONS.md) (en inglés)

![Mapa de infraestructura del homelab: red, hosts, máquinas virtuales, contenedores y servicios](docs/diagrama/homelab-es.png)

*Mapa generado desde el inventario del homelab, sin IP, puertos ni rutas internas. [English version](docs/diagrama/homelab-en.png).*

---

## Mapa

El homelab está dividido en once bloques. Cada uno responde a una pregunta.

```mermaid
flowchart LR
    H((Homelab)) --> B[Base]
    H --> U[Lo que se usa]
    H --> O[Cómo se opera]
    B --> I[Infraestructura]
    B --> R[Red]
    U --> M[Medios]
    U --> J[Juego]
    U --> D[Documentos]
    U --> F[Finanzas]
    U --> P[Servicios personales]
    O --> MO[Monitorización]
    O --> DV[DevOps]
    O --> C[Copias]
    O --> S[Seguridad]
```

| Base | Lo que se usa | Cómo se opera |
|---|---|---|
| [Infraestructura](#infraestructura) | [Medios](#medios) | [Monitorización](#monitorización) |
| [Red](#red) | [Juego](#juego) | [DevOps](#devops) |
| | [Documentos](#documentos) | [Copias](#copias) |
| | [Finanzas](#finanzas) | [Seguridad](#seguridad) |
| | [Servicios personales](#servicios-personales) | |

Al final: [roadmap](#roadmap) y [estructura del repositorio](#estructura-del-repositorio).

---

## Infraestructura

Lo físico: equipos, virtualización y almacenamiento.

| Equipo | Hardware | Papel | Encendido |
|---|---|---|---|
| NAS | Dell R230, 16 GB, 2 HDD de 3 TB, 1 HDD de 6 TB y 2 SSD de 480 GB | TrueNAS Scale: almacenamiento y parte de los contenedores | 24/7 |
| pve-router | Mini PC con 4 puertos de red, 20 GB | Proxmox con la VM del firewall | 24/7 |
| pve-main | Mini PC, 16 GB | Contenedor LXC principal con Docker | 24/7 |
| pve-aux | Mini PC, 10 GB | Contenedor LXC de monitorización | 24/7 |
| pve-lab | i7-7700K, 32 GB, GTX 1070 | Proxmox de laboratorio fuera del clúster | A demanda |

- **Clúster Proxmox** de tres nodos. El cuarto se despierta por Wake-on-LAN cuando hay trabajo y se apaga solo al quedar sin uso; aloja K3s y los trabajos con GPU.
- **ZFS en espejo:** un pool de SSD para lo crítico (datos de aplicaciones, documentos, repositorios, secretos) y otro de HDD para lo voluminoso (biblioteca, fotos, copias). El de HDD son dos espejos: cada disco de 3 TB hace pareja con una mitad del de 6 TB.
- **VM o LXC:** el firewall y K3s van en VM porque necesitan su propio kernel; el resto, en LXC, que gasta mucha menos memoria.

**Aprendizajes**
- Las descargas y la biblioteca van en un solo dataset: entre datasets no hay hardlinks y cada importación sería una copia.
- En un LXC con Docker y AppArmor sin confinar, añadir `nesting=1` impide arrancar.
- SQLite sobre NFS da problemas de bloqueo: las bases viven en el disco del contenedor.

## Red

Separar lo que no puede caerse de lo que puede fallar, y entrar desde fuera sin abrir puertos.

| Pieza | Función |
|---|---|
| OPNsense | Firewall, DHCP y VLANs |
| AdGuard Home + Unbound | Bloqueo de dominios y resolución con DNSSEC |
| Tailscale | Acceso remoto a través de CGNAT, con permisos por dispositivo |
| ProtonVPN (WireGuard y Gluetun) | Salida protegida con *kill switch* para lo que lo necesita |
| Switch gestionado | VLANs 802.1Q |

| VLAN | Para qué | Salida |
|---|---|---|
| INFRA | Equipos físicos | Directa |
| MGMT | Gestión del firewall | Directa |
| SRV | Contenedores y K3s | Solo los puertos permitidos |
| DEVICES, GAME | Dispositivos personales y consolas | Directa |
| IOT | Dispositivos no fiables | Solo internet |
| AI, GUEST | Reservadas, sin uso | Ninguna |

**Decisiones**
- El hardware físico está en una VLAN que no depende del firewall virtualizado: si OPNsense cae, se puede entrar a repararlo.
- Tailscale y no WireGuard directo: el proveedor usa CGNAT y no hay IP pública a la que conectarse.

**Aprendizajes**
- Con contenedores en macvlan, el puerto del switch del host tiene que llevar su VLAN etiquetada, y el propio host no los alcanza sin una interfaz auxiliar.
- Gluetun se queda con la red de su aplicación: si se reinicia, hay que recrearla.

## Medios

Películas, series, música, libros, fotos y juegos retro, desde la petición hasta la pantalla.

| Servicio | Función |
|---|---|
| Seerr | Peticiones y lista de pendientes |
| Sonarr, Radarr, Lidarr, Prowlarr, Bazarr | Series, películas, música, indexadores y subtítulos |
| qBittorrent, Mularr, cross-seed, JDownloader | Descargas (JDownloader solo cuando hace falta) |
| Jellyfin | Reproducción |
| Calibre-Web Automated, Shelfmark | Biblioteca de libros |
| Immich, Syncthing | Fotos y sincronización |

<!-- flujo:media:inicio (generado desde el inventario del homelab: no editar a mano) -->
```mermaid
flowchart LR
    subgraph g_main["docker-main"]
        seerr["Seerr<br/>peticiones y watchlist"]
    end
    subgraph g_nas["docker-nas"]
        prowlarr["Prowlarr<br/>indexers"]
        arr["Sonarr · Radarr · Lidarr"]
        bazarr["Bazarr"]
        cross_seed["cross-seed"]
        tank_data[("Descargas y biblioteca<br/>hardlinks")]
        jellyfin["Jellyfin"]
        subgraph g_vpng["Gluetun propio, con reenvío de puerto"]
            qbittorrent["qBittorrent"]
            mularr["Mularr · eMule"]
        end
    end
    subgraph g_ext["Fuera de casa"]
        protonvpn["ProtonVPN"]
        trackers["Trackers privados"]
        ed2k["Red eD2k / Kad"]
        subtitulos["Proveedores<br/>de subtítulos"]
    end

    tele["Tele del salón"]

    seerr -->|"película o serie"| arr
    seerr -.->|"¿ya está?"| jellyfin
    prowlarr -.->|"sincroniza indexers"| arr
    arr -->|"envía torrent"| qbittorrent
    arr -->|"cliente y Torznab"| mularr
    prowlarr -->|"búsquedas, túnel del firewall"| protonvpn
    qbittorrent --> protonvpn
    mularr --> protonvpn
    protonvpn --> trackers
    protonvpn --> ed2k
    qbittorrent -->|"descarga"| tank_data
    mularr -->|"descarga"| tank_data
    arr -->|"importa"| tank_data
    cross_seed -.->|"lee y añade torrents"| qbittorrent
    bazarr -.->|"lee la biblioteca"| arr
    bazarr -->|"subtítulos"| tank_data
    tank_data --> jellyfin
    tele -->|"Tailscale, solo Jellyfin"| jellyfin
    bazarr -.-> subtitulos

    classDef ext fill:#e5e7eb,stroke:#6b7280,color:#111827
    classDef vpn fill:#fef3c7,stroke:#d97706,color:#111827
    class trackers,ed2k,subtitulos ext
    class prowlarr,qbittorrent,mularr,protonvpn vpn
```
<!-- flujo:media:fin -->

- Importar es un hardlink, no una copia (estructura de las guías TRaSH).
- qBittorrent y Mularr salen cada uno por su Gluetun, con reenvío de puerto; las búsquedas usan el túnel del firewall.
- Un vigilante propio recupera la VPN cuando se queda sin puerto y avisa de lo que no puede arreglar.

## Juego

Guardar ROMs y partidas en el NAS, compartirlas entre el PC y la Steam Deck y saber cuánto se juega.

| Pieza | Función |
|---|---|
| RomM | Biblioteca de ROMs con metadatos, partidas y juego en el navegador |
| playlog (propio) | Registra las sesiones de cada equipo, que Steam no guarda, y las sirve a Grafana |
| Ludusavi | Copia las partidas de PC al NAS al cerrar el juego |

<!-- flujo:sesiones:inicio (generated from the homelab inventory: do not edit by hand) -->
```mermaid
flowchart LR
    subgraph g_equipos["Equipos"]
        pc["PC de gaming<br/>registro local"]
        deck["Steam Deck<br/>registro local"]
    end
    subgraph g_nas["docker-nas"]
        fichero[("Un fichero por equipo<br/>en el NAS")]
        playlog["playlog"]
    end
    subgraph g_aux["docker-aux"]
        grafana["Grafana"]
    end

    pc -->|"envía sus sesiones"| fichero
    deck -->|"cada 15 minutos"| fichero
    playlog -.->|"importa"| fichero
    grafana -.->|"lee su API"| playlog
```
<!-- flujo:sesiones:fin -->

**Decisión:** cada equipo registra en local y envía ficheros. La base central se reconstruye desde ellos y no se pierde nada si no hay red.

## Documentos

Un solo sitio para los documentos personales, con OCR y búsqueda.

- **Paperless-ngx**, accesible solo desde la red interna y con doble factor.
- Exportación cada noche antes de la copia externa; la restauración desde la nube está probada.
- Un script propio, sin modelos de lenguaje, extrae los datos de las facturas de suministros a campos.

## Finanzas

- **Finextract** (herramienta propia, repositorio privado): importa extractos bancarios, sugiere categorías y concilia entre cuentas.
- Web solo en la red interna y con contraseña; base en el disco del contenedor.
- Sus registros no salen del equipo hacia el sistema central de logs, porque contienen datos personales.

## Servicios personales

Lo que une mi sistema de notas (Obsidian) con el homelab. Son tres servicios pequeños escritos en Python.

| Servicio | Función |
|---|---|
| Agenda | Lee y crea citas en el calendario de iCloud |
| Salud | Descarga las métricas del reloj a SQLite, calcula señales por reglas y genera un informe mensual en PDF |
| Tareas | Sirve en solo lectura tareas y pendientes a la portada, con token |

## Monitorización

Enterarse de un fallo antes de necesitar lo que falla, y ver la evolución con historial.

| Qué | Con qué |
|---|---|
| Métricas y alertas | Prometheus, Alertmanager, Grafana y exporters de nodos, contenedores, discos, Proxmox, firewall, copias, DNS y torrents |
| Logs | VictoriaLogs y Fluent Bit, con alertas propias (vmalert); Dozzle para verlos en vivo |
| Disponibilidad y hardware | Gatus y Beszel |
| Velocidad de internet | Speedtest Tracker |
| Versiones y vulnerabilidades | diun, Renovate y Trivy |
| Avisos | ntfy, canal único |
| Portada | Glance |

<!-- flujo:metricas:inicio (generated from the homelab inventory: do not edit by hand) -->
```mermaid
flowchart LR
    subgraph g_origen["De dónde salen los datos"]
        exp_nodos["node_exporter<br/>nodos Proxmox, hosts Docker, K3s, NAS y firewall"]
        cont["cAdvisor<br/>contenedores"]
        discos["smartctl_exporter<br/>discos"]
        pve["Exporter de Proxmox"]
        opn["Exporter de OPNsense"]
        pbsx["Exporters de PBS"]
        qb["Exporter de qBittorrent"]
        agd["Exporter de AdGuard"]
        bb["Blackbox"]
    end
    subgraph g_aux["docker-aux · monitorización"]
        prom["Prometheus<br/>30 días de historial"]
        am["Alertmanager"]
        graf["Grafana<br/>15 dashboards"]
        doz["Dozzle<br/>logs en vivo"]
        vl["VictoriaLogs<br/>30 días"]
        vma["vmalert<br/>alertas sobre logs"]
    end

    adg["AdGuard Home"]
    cluster["Clúster Proxmox"]
    fw["OPNsense"]
    pbsrv["Proxmox Backup Server"]
    qbit["qBittorrent"]
    serv["Servicios web"]
    gatus["Gatus"]
    salud["API de salud"]
    agentes["Agentes de Dozzle"]
    ntfy["ntfy"]
    fb["Fluent Bit<br/>hosts Docker y nodos Proxmox"]
    sysl["Syslog<br/>firewall y NAS"]

    exp_nodos -->|"métricas"| prom
    cont -->|"métricas"| prom
    discos -->|"métricas"| prom
    pve -->|"métricas"| prom
    opn -->|"métricas"| prom
    pbsx -->|"métricas"| prom
    qb -->|"métricas"| prom
    agd -->|"métricas"| prom
    bb -->|"métricas"| prom
    prom -->|"reglas de alerta"| am
    am -->|"aviso con prioridad"| ntfy
    graf -.->|"consulta"| prom
    graf -.->|"datos de salud"| salud
    pve -.->|"API, solo lectura"| cluster
    opn -.->|"API, solo lectura"| fw
    pbsx -.->|"API, solo lectura"| pbsrv
    qb -.->|"API, clave propia"| qbit
    agd -.->|"API, solo lectura"| adg
    bb -.->|"HTTP"| serv
    gatus -.->|"su lista de servicios"| bb
    doz -.->|"logs en vivo"| agentes
    fb -->|"logs"| vl
    sysl -->|"logs"| vl
    vma -.->|"consulta"| vl
    vma -->|"alertas"| am
    graf -.->|"Explore"| vl

    classDef vpn fill:#fef3c7,stroke:#d97706,color:#111827
    class qbit vpn
```
<!-- flujo:metricas:fin -->

- Los [dashboards](infrastructure/ansible/roles/grafana/files/dashboards) se provisionan desde el repositorio: se cambian con un commit.
- Los exporters que leen una API usan credenciales propias de solo lectura.
- Antes de salir de cada equipo, un filtro descarta los logs de aplicaciones con datos personales y enmascara claves.

![Visión global](docs/observability/overview.png)

![Mapa en vivo](docs/observability/live-map.png)

Más capturas, de datos reales y recortadas para no publicar contenido personal: [equipo](docs/observability/host.png) · [contenedores](docs/observability/containers.png) · [discos](docs/observability/storage.png) · [red y firewall](docs/observability/network.png) · [Proxmox](docs/observability/proxmox.png) · [servicios HTTP](docs/observability/http-probes.png) · [K3s](docs/observability/k3s.png) · [vulnerabilidades](docs/observability/vulnerabilities.png).

## DevOps

Que el homelab esté descrito en código, que los cambios entren por pull request y que se pueda reconstruir.

| Capa | Herramienta |
|---|---|
| Fuente de verdad | Este repositorio en GitHub: `main` protegido, pull request y comprobaciones obligatorias |
| Infraestructura | OpenTofu (máquinas virtuales y contenedores, estado cifrado, aviso nocturno de deriva) y Ansible |
| Servicios personales | Docker Compose; Portainer para verlos |
| CI | GitHub Actions (lint, política de compose, secretos) y Woodpecker (`tofu plan`, imagen propia y Renovate) |
| Git y registro propios | Forgejo, como espejo de solo lectura y registro de imágenes |
| Kubernetes | K3s de un nodo con ArgoCD, Vault, cert-manager, Trivy Operator y NetworkPolicies; entornos dev y prod |

- **Despliegue:** una lista de servicios se aplica sola al fusionar (cada equipo va a buscar el cambio) y el resto a mano. Ningún agente de CI tiene SSH a los equipos: sería más riesgo que comodidad.
- **Dos capas de orquestación:** lo estable va en Docker Compose; K3s se reserva para practicar despliegue declarativo y GitOps, y está apagado cuando no se usa.
- **Un nombre por servicio**, el mismo en el repositorio, los datos, el proyecto de Compose y el contenedor.

## Copias

Regla 3-2-1: el original, copias en casa en más de un equipo y una fuera.

| Qué | Cómo | Dónde |
|---|---|---|
| Máquinas virtuales y contenedores | Proxmox Backup Server, cifrado | Un segundo equipo, distinto del NAS |
| Datos | restic cada noche | El NAS, una segunda máquina y la nube |
| Copia semanal | El nodo a demanda despierta, tira de las copias, las verifica y se apaga | pve-lab |
| Copia desconectada | Rotación periódica | Disco USB guardado sin conectar |

- Quien guarda la copia la va a buscar: el origen no puede escribir en ella.
- Las restauraciones se ensayan, incluida una desde la nube.

**Aprendizaje:** una copia grande coincidiendo con la revisión de integridad de los discos dejó al firewall sin respuesta de disco. Las copias diarias ya no comparten ese camino.

## Seguridad

Que nada se alcance desde fuera sin querer, saber quién entra a qué y enterarse si pasa algo.

- Sin puertos abiertos a internet; el acceso remoto es por Tailscale con permisos por dispositivo.
- Firewall entre VLANs y salida restringida para los contenedores.
- SSH solo por clave y doble factor en hipervisor, NAS y firewall.
- Secretos fuera de Git: los `.env` reales viven en los equipos; los que se versionan van cifrados con SOPS y age, y el CI rechaza uno sin cifrar.
- Política sobre los compose en el CI ([reglas](security/policy)), escaneo semanal de imágenes y API de Docker en solo lectura para quien la necesita.
- Alertas sobre los logs: accesos fallidos, sesiones de administrador inesperadas y cambios en el firewall.

---

## Roadmap

| Fase | Descripción | Estado |
|---|---|---|
| 0 | Puesto de trabajo, herramientas y repositorio | ✅ |
| 1 | Red: firewall, VLANs, switch gestionado y VPN | ✅ |
| 2 | NAS, ZFS, multimedia y copias | ✅ |
| 3 | Clúster Proxmox y hosts Docker | ✅ |
| 4 | Git, CI, imágenes propias e infraestructura en OpenTofu | ✅ |
| 4b | K3s con GitOps y nodo a demanda | ✅ |
| 5 | Endurecer el firewall, dominio interno y revisión de VLANs | ⏳ |
| 6 | Aplicaciones personales: fotos y documentos hechos; falta el inventario del hogar | ⏳ |
| 7 | Jellyfin, Seerr y biblioteca de juegos | ✅ |
| 8 | Métricas, logs, alertas y dashboards | ✅ |
| 9 | Agente de IA acotado, con privilegios mínimos | ⏳ |
| 10 | Políticas sobre los compose, despliegue al fusionar y actualizaciones automatizadas | ✅ |

En octubre de 2026 se recortó el alcance (Jenkins, SonarQube, proxy inverso con SSO, Nextcloud): no cabían o ya estaban cubiertos para un solo usuario.

## Estructura del repositorio

```
.
├── infrastructure/
│   ├── opentofu/      ← máquinas virtuales y contenedores
│   ├── ansible/       ← configuración y monitorización
│   ├── helm/          ← valores del stack de K3s
│   ├── opnsense/      ← scripts del firewall
│   └── scripts/       ← copias, despliegue, secretos y vigilancia
├── services/
│   ├── docker-compose/
│   └── k8s/
├── security/          ← política de compose y sus excepciones
├── docs/              ← mapa y capturas
├── .github/workflows/
└── .woodpecker/
```
