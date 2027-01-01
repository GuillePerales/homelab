# Homelab Infrastructure

Personal homelab managed as infrastructure as code. Two goals in parallel: a private self-hosted stack that replaces cloud services, and a DevOps workflow built with the tools used at work.

**Version:** 3.5 — December 2026  
**Status:** phases 0–4, 4b, 7, 8 and 10 completed  
**Known limitations:** [what this platform does not solve](LIMITATIONS.md)

![Homelab infrastructure map: network, hosts, virtual machines, containers and services](docs/diagrama/homelab-en.png)

*Map generated from the homelab inventory, without IPs, ports or internal paths. [Versión en español](docs/diagrama/homelab-es.png).*

---

## Map

The homelab is split into eleven blocks. Each one answers one question.

```mermaid
flowchart LR
    H((Homelab)) --> B[Foundation]
    H --> U[What gets used]
    H --> O[How it is run]
    B --> I[Infrastructure]
    B --> R[Network]
    U --> M[Media]
    U --> J[Gaming]
    U --> D[Documents]
    U --> F[Finance]
    U --> P[Personal services]
    O --> MO[Monitoring]
    O --> DV[DevOps]
    O --> C[Backups]
    O --> S[Security]
```

| Foundation | What gets used | How it is run |
|---|---|---|
| [Infrastructure](#infrastructure) | [Media](#media) | [Monitoring](#monitoring) |
| [Network](#network) | [Gaming](#gaming) | [DevOps](#devops) |
| | [Documents](#documents) | [Backups](#backups) |
| | [Finance](#finance) | [Security](#security) |
| | [Personal services](#personal-services) | |

At the end: [roadmap](#roadmap) and [repository layout](#repository-layout).

---

## Infrastructure

The physical side: machines, virtualisation and storage.

| Machine | Hardware | Role | Powered |
|---|---|---|---|
| NAS | Dell R230, 16 GB, 2x 3 TB HDD, 1x 6 TB HDD and 2x 480 GB SSD | TrueNAS Scale: storage and part of the containers | 24/7 |
| pve-router | Mini PC with 4 network ports, 20 GB | Proxmox running the firewall VM | 24/7 |
| pve-main | Mini PC, 16 GB | Main LXC container with Docker | 24/7 |
| pve-aux | Mini PC, 10 GB | Monitoring LXC container | 24/7 |
| pve-lab | i7-7700K, 32 GB, GTX 1070 | Lab Proxmox node outside the cluster | On demand |

- **Three-node Proxmox cluster.** The fourth node is woken with Wake-on-LAN when there is work and shuts itself down when idle; it hosts K3s and GPU jobs.
- **Mirrored ZFS:** an SSD pool for critical data (application data, documents, repositories, secrets) and an HDD pool for bulk data (library, photos, backups). The HDD pool is two mirrors: each 3 TB disk is paired with one half of the 6 TB disk.
- **VM or LXC:** the firewall and K3s run in VMs because they need their own kernel; everything else runs in LXC, which uses far less memory.

**Lessons learned**
- Downloads and library share one dataset: hardlinks do not cross datasets, so every import would become a copy.
- In an LXC running Docker with AppArmor unconfined, adding `nesting=1` stops it from booting.
- SQLite over NFS has locking problems: databases live on the container disk.

## Network

Keep what must not fail apart from what can, and get in from outside without opening ports.

| Piece | Role |
|---|---|
| OPNsense | Firewall, DHCP and VLANs |
| AdGuard Home + Unbound | Domain blocking and DNSSEC resolution |
| Tailscale | Remote access through CGNAT, with per-device permissions |
| ProtonVPN (WireGuard and Gluetun) | Protected egress with a kill switch where needed |
| Managed switch | 802.1Q VLANs |

| VLAN | Purpose | Egress |
|---|---|---|
| INFRA | Physical machines | Direct |
| MGMT | Firewall management | Direct |
| SRV | Containers and K3s | Allowed ports only |
| DEVICES, GAME | Personal devices and consoles | Direct |
| IOT | Untrusted devices | Internet only |
| AI, GUEST | Reserved, unused | None |

**Decisions**
- Physical hardware sits on a VLAN that does not depend on the virtualised firewall: if OPNsense goes down, it can still be reached and fixed.
- Tailscale instead of plain WireGuard: the ISP uses CGNAT, so there is no public IP to connect to.

**Lessons learned**
- With macvlan containers, the host's switch port must carry their VLAN tagged, and the host itself cannot reach them without an extra interface.
- Gluetun owns its application's network: if it restarts, the application has to be recreated.

## Media

Films, series, music, books, photos and retro games, from request to screen.

| Service | Role |
|---|---|
| Seerr | Requests and watchlist |
| Sonarr, Radarr, Lidarr, Prowlarr, Bazarr | Series, films, music, indexers and subtitles |
| qBittorrent, Mularr, cross-seed, JDownloader | Downloads (JDownloader only when needed) |
| Jellyfin | Playback |
| Calibre-Web Automated, Shelfmark | Book library |
| Immich, Syncthing | Photos and sync |

<!-- flujo:media:inicio (generated from the homelab inventory: do not edit by hand) -->
```mermaid
flowchart LR
    subgraph g_main["docker-main"]
        seerr["Seerr<br/>requests and watchlist"]
    end
    subgraph g_nas["docker-nas"]
        prowlarr["Prowlarr<br/>indexers"]
        arr["Sonarr · Radarr · Lidarr"]
        bazarr["Bazarr"]
        cross_seed["cross-seed"]
        tank_data[("Downloads and library<br/>hardlinks")]
        jellyfin["Jellyfin"]
        subgraph g_vpng["Own Gluetun with port forwarding"]
            qbittorrent["qBittorrent"]
            mularr["Mularr · eMule"]
        end
    end
    subgraph g_ext["Outside the house"]
        protonvpn["ProtonVPN"]
        trackers["Private trackers"]
        ed2k["eD2k / Kad network"]
        subtitulos["Subtitle<br/>providers"]
    end

    tele["Living-room TV"]

    seerr -->|"movie or series"| arr
    seerr -.->|"already there?"| jellyfin
    prowlarr -.->|"syncs indexers"| arr
    arr -->|"sends torrent"| qbittorrent
    arr -->|"client and Torznab"| mularr
    prowlarr -->|"searches, firewall tunnel"| protonvpn
    qbittorrent --> protonvpn
    mularr --> protonvpn
    protonvpn --> trackers
    protonvpn --> ed2k
    qbittorrent -->|"downloads"| tank_data
    mularr -->|"downloads"| tank_data
    arr -->|"imports"| tank_data
    cross_seed -.->|"reads and adds torrents"| qbittorrent
    bazarr -.->|"reads the library"| arr
    bazarr -->|"subtitles"| tank_data
    tank_data --> jellyfin
    tele -->|"Tailscale, Jellyfin only"| jellyfin
    bazarr -.-> subtitulos

    classDef ext fill:#e5e7eb,stroke:#6b7280,color:#111827
    classDef vpn fill:#fef3c7,stroke:#d97706,color:#111827
    class trackers,ed2k,subtitulos ext
    class prowlarr,qbittorrent,mularr,protonvpn vpn
```
<!-- flujo:media:fin -->

- Importing is a hardlink, not a copy (TRaSH guides layout).
- qBittorrent and Mularr each go out through their own Gluetun with port forwarding; searches use the firewall tunnel.
- A custom watchdog recovers the VPN when it loses its port and reports what it cannot fix.

## Gaming

Keep ROMs and saves on the NAS, share them between the PC and the Steam Deck, and know how much gets played.

| Piece | Role |
|---|---|
| RomM | ROM library with metadata, saves and in-browser play |
| playlog (custom) | Records each machine's sessions, which Steam does not keep, and serves them to Grafana |
| Ludusavi | Copies PC saves to the NAS when a game closes |

<!-- flujo:sesiones:inicio (generated from the homelab inventory: do not edit by hand) -->
```mermaid
flowchart LR
    subgraph g_equipos["Devices"]
        pc["Gaming PC<br/>local log"]
        deck["Steam Deck<br/>local log"]
    end
    subgraph g_nas["docker-nas"]
        fichero[("One file per device<br/>on the NAS")]
        playlog["playlog"]
    end
    subgraph g_aux["docker-aux"]
        grafana["Grafana"]
    end

    pc -->|"sends its sessions"| fichero
    deck -->|"every 15 minutes"| fichero
    playlog -.->|"imports"| fichero
    grafana -.->|"reads its API"| playlog
```
<!-- flujo:sesiones:fin -->

**Decision:** each machine records locally and ships files. The central database is rebuilt from them, so nothing is lost when there is no network.

## Documents

A single place for personal documents, with OCR and search.

- **Paperless-ngx**, reachable only from the internal network, with two-factor authentication.
- Nightly export before the off-site backup; restoring from the cloud has been tested.
- A custom script, with no language models, extracts utility bill data into fields.

## Finance

- **Finextract** (custom tool, private repository): imports bank statements, suggests categories and reconciles across accounts.
- Web interface on the internal network only, password protected; database on the container disk.
- Its logs never leave the host for the central log system, since they contain personal data.

## Personal services

What connects my note system (Obsidian) to the homelab: three small services written in Python.

| Service | Role |
|---|---|
| Agenda | Reads and creates events in the iCloud calendar |
| Health | Pulls watch metrics into SQLite, computes rule-based signals and builds a monthly PDF report |
| Tasks | Serves tasks and pending items read-only to the dashboard, behind a token |

## Monitoring

Know about a failure before needing the thing that failed, and see trends over time.

| What | With |
|---|---|
| Metrics and alerts | Prometheus, Alertmanager, Grafana and exporters for nodes, containers, disks, Proxmox, firewall, backups, DNS and torrents |
| Logs | VictoriaLogs and Fluent Bit, with their own alerts (vmalert); Dozzle for live viewing |
| Availability and hardware | Gatus and Beszel |
| Internet speed | Speedtest Tracker |
| Versions and vulnerabilities | diun, Renovate and Trivy |
| Notifications | ntfy, a single channel |
| Start page | Glance |

<!-- flujo:metricas:inicio (generated from the homelab inventory: do not edit by hand) -->
```mermaid
flowchart LR
    subgraph g_origen["Data sources"]
        exp_nodos["node_exporter<br/>Proxmox nodes, Docker hosts, K3s, NAS and firewall"]
        cont["cAdvisor<br/>containers"]
        discos["smartctl_exporter<br/>disks"]
        pve["Proxmox exporter"]
        opn["OPNsense exporter"]
        pbsx["PBS exporters"]
        qb["qBittorrent exporter"]
        agd["AdGuard exporter"]
        bb["Blackbox"]
    end
    subgraph g_aux["docker-aux · monitoring stack"]
        prom["Prometheus<br/>30 days of history"]
        am["Alertmanager"]
        graf["Grafana<br/>15 dashboards"]
        doz["Dozzle<br/>live logs"]
        vl["VictoriaLogs<br/>30 days"]
        vma["vmalert<br/>log alerts"]
    end

    adg["AdGuard Home"]
    cluster["Proxmox cluster"]
    fw["OPNsense"]
    pbsrv["Proxmox Backup Server"]
    qbit["qBittorrent"]
    serv["Web services"]
    gatus["Gatus"]
    salud["Health API"]
    agentes["Dozzle agents"]
    ntfy["ntfy"]
    fb["Fluent Bit<br/>Docker hosts and Proxmox nodes"]
    sysl["Syslog<br/>firewall and NAS"]

    exp_nodos -->|"metrics"| prom
    cont -->|"metrics"| prom
    discos -->|"metrics"| prom
    pve -->|"metrics"| prom
    opn -->|"metrics"| prom
    pbsx -->|"metrics"| prom
    qb -->|"metrics"| prom
    agd -->|"metrics"| prom
    bb -->|"metrics"| prom
    prom -->|"alert rules"| am
    am -->|"prioritised alert"| ntfy
    graf -.->|"queries"| prom
    graf -.->|"health data"| salud
    pve -.->|"read-only API"| cluster
    opn -.->|"read-only API"| fw
    pbsx -.->|"read-only API"| pbsrv
    qb -.->|"API, own key"| qbit
    agd -.->|"read-only API"| adg
    bb -.->|"HTTP"| serv
    gatus -.->|"its service list"| bb
    doz -.->|"live logs"| agentes
    fb -->|"logs"| vl
    sysl -->|"logs"| vl
    vma -.->|"queries"| vl
    vma -->|"alerts"| am
    graf -.->|"Explore"| vl

    classDef vpn fill:#fef3c7,stroke:#d97706,color:#111827
    class qbit vpn
```
<!-- flujo:metricas:fin -->

- [Dashboards](infrastructure/ansible/roles/grafana/files/dashboards) are provisioned from the repository: they change with a commit.
- Exporters that read an API use their own read-only credentials.
- Before leaving each host, a filter drops logs from applications holding personal data and masks keys.

![Overview](docs/observability/overview.png)

![Live map](docs/observability/live-map.png)

More screenshots, from real data and cropped to keep personal content out: [host](docs/observability/host.png) · [containers](docs/observability/containers.png) · [disks](docs/observability/storage.png) · [network and firewall](docs/observability/network.png) · [Proxmox](docs/observability/proxmox.png) · [HTTP services](docs/observability/http-probes.png) · [K3s](docs/observability/k3s.png) · [vulnerabilities](docs/observability/vulnerabilities.png).

## DevOps

The homelab is described as code, changes arrive by pull request and it can be rebuilt.

| Layer | Tool |
|---|---|
| Source of truth | This GitHub repository: protected `main`, pull request and required checks |
| Infrastructure | OpenTofu (virtual machines and containers, encrypted state, nightly drift report) and Ansible |
| Personal services | Docker Compose, with Portainer as a viewer |
| CI | GitHub Actions (lint, compose policy, secrets) and Woodpecker (`tofu plan`, custom image and Renovate) |
| Own Git and registry | Forgejo, as a read-only mirror and image registry |
| Kubernetes | Single-node K3s with ArgoCD, Vault, cert-manager, Trivy Operator and NetworkPolicies; dev and prod environments |

- **Deployment:** a list of services applies itself on merge (each host pulls the change) and the rest are applied by hand. No CI agent has SSH access to the hosts: the risk outweighs the convenience.
- **Two orchestration layers:** stable workloads run on Docker Compose; K3s is for practising declarative deployment and GitOps, and is powered off when unused.
- **One name per service**, the same in the repository, data folder, Compose project and container.

## Backups

The 3-2-1 rule: the original, copies at home on more than one machine, and one off-site.

| What | How | Where |
|---|---|---|
| Virtual machines and containers | Proxmox Backup Server, encrypted | A second machine, not the NAS |
| Data | restic every night | The NAS, a second machine and the cloud |
| Weekly copy | The on-demand node wakes, pulls the backups, verifies them and shuts down | pve-lab |
| Offline copy | Periodic rotation | USB disk stored disconnected |

- Whoever keeps a copy pulls it: the source cannot write to it.
- Restores are rehearsed, including one from the cloud.

**Lesson learned:** a large backup running during a disk integrity check left the firewall with unresponsive storage. Daily backups no longer share that path.

## Security

Nothing reachable from outside by accident, clear rules on who gets into what, and a warning when something happens.

- No ports open to the internet; remote access is through Tailscale with per-device permissions.
- Firewall between VLANs and restricted egress for containers.
- Key-only SSH and two-factor authentication on the hypervisor, NAS and firewall.
- Secrets stay out of Git: real `.env` files live on the hosts; versioned ones are encrypted with SOPS and age, and CI rejects an unencrypted one.
- A compose policy checked in CI ([rules](security/policy)), weekly image scanning and a read-only Docker API for whatever needs it.
- Log-based alerts: failed logins, unexpected administrator sessions and firewall changes.

---

## Roadmap

| Phase | Description | Status |
|---|---|---|
| 0 | Workstation, tooling and repository | ✅ |
| 1 | Network: firewall, VLANs, managed switch and VPN | ✅ |
| 2 | NAS, ZFS, media and backups | ✅ |
| 3 | Proxmox cluster and Docker hosts | ✅ |
| 4 | Git, CI, custom images and infrastructure in OpenTofu | ✅ |
| 4b | K3s with GitOps and on-demand node | ✅ |
| 5 | Firewall hardening, internal domain and VLAN review | ⏳ |
| 6 | Personal apps: photos and documents done; home inventory pending | ⏳ |
| 7 | Jellyfin, Seerr and game library | ✅ |
| 8 | Metrics, logs, alerts and dashboards | ✅ |
| 9 | Scoped AI agent with least privilege | ⏳ |
| 10 | Compose policies, deploy on merge and automated updates | ✅ |

The scope was trimmed in October 2026 (Jenkins, SonarQube, reverse proxy with SSO, Nextcloud): they did not fit or were already covered for a single user.

## Repository layout

```
.
├── infrastructure/
│   ├── opentofu/      ← virtual machines and containers
│   ├── ansible/       ← configuration and monitoring
│   ├── helm/          ← K3s stack values
│   ├── opnsense/      ← firewall scripts
│   └── scripts/       ← backups, deployment, secrets and watchdogs
├── services/
│   ├── docker-compose/
│   └── k8s/
├── security/          ← compose policy and its exceptions
├── docs/              ← map and screenshots
├── .github/workflows/
└── .woodpecker/
```
