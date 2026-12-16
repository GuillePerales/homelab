#!/usr/bin/env python3
"""Inventario de la biblioteca de medios: un fichero de texto por tipo, para saber qué había y cómo
volver a conseguirlo si se pierde.

peliculas.txt y series.txt salen de la API de Radarr y Sonarr; libros.txt, de la base de Calibre;
juegos.txt, de las carpetas de juegos de PC y ROMs. Lo bajado por torrent lleva su magnet; lo demás
(eMule, importado a mano) lleva un enlace ed2k calculado a partir del propio fichero.

El inventario es acumulativo: una entrada nunca se borra, se marca como ausente. Si un origen falla o
no devuelve nada, su fichero no se toca y se avisa.

Configuración privada (no versionada): /mnt/vault/secrets/inventario-medios.env
Se lanza con un cron semanal de TrueNAS (root): python3 <clon>/infrastructure/scripts/inventario-medios/inventario.py
Uso: inventario.py [--salida DIR] [--sin-ed2k] [--sin-avisos]
"""
import argparse
import datetime
import fcntl
import json
import os
import re
import sqlite3
import subprocess
import sys
import time
import urllib.parse
import urllib.request

ED2K_BLOQUE = 9728000
VIDEO = (".mkv", ".mp4", ".avi", ".m4v", ".ts", ".iso", ".mpg", ".wmv", ".mov")
# en las carpetas de ROMs no son juegos
NO_ROM = (".txt", ".xml", ".nfo", ".jpg", ".png", ".pdf", ".sav", ".srm", ".state")
NO_ROM_DIR = {"media", "images", "videos", "manuals", "downloaded_images", "downloaded_media"}
SECRETO = re.compile(r"pass|key|token|auth|secret|sid$|hash", re.I)

COLUMNAS_VIDEO = ["calidad", "bytes", "fichero", "origen", "release", "indexador", "pagina", "enlace"]
COLUMNAS = {
    "peliculas": ["titulo", "año", "tmdb"] + COLUMNAS_VIDEO,
    "series": ["serie", "año", "tvdb", "episodio"] + COLUMNAS_VIDEO,
    "libros": ["autor", "titulo", "formatos", "MB"],
    "juegos": ["plataforma", "juego", "GB", "nota"],
}


def cargar_env(ruta):
    env = {}
    if os.path.exists(ruta):
        with open(ruta, encoding="utf-8") as f:
            for linea in f:
                linea = linea.strip()
                if linea and not linea.startswith("#") and "=" in linea:
                    k, v = linea.split("=", 1)
                    env[k.strip()] = v.strip().strip('"')
    return env


def legible(nombre):
    """Los nombres que no son UTF-8 (ROMs sacadas de zips antiguos) no pueden romper la pasada."""
    return os.fsencode(nombre).decode("utf-8", "replace")


class Arr:
    """Cliente mínimo de la API v3 de Radarr o Sonarr; la clave se lee de su config.xml."""

    def __init__(self, url, config):
        self.url = url.rstrip("/")
        with open(config, encoding="utf-8") as f:
            self.clave = re.search(r"<ApiKey>(\w+)</ApiKey>", f.read()).group(1)

    def __call__(self, ruta):
        req = urllib.request.Request(f"{self.url}/api/v3/{ruta}", headers={"X-Api-Key": self.clave})
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.load(r)


# ---------- enlaces ----------

def md4(datos):
    # hashlib ya no trae md4 con OpenSSL 3: se pide al proveedor legacy
    return subprocess.run(["openssl", "dgst", "-md4", "-binary", "-provider", "legacy", "-provider", "default"],
                          input=datos, capture_output=True, check=True).stdout


def ed2k(ruta):
    partes, total = [], 0
    with open(ruta, "rb") as f:
        while True:
            bloque = f.read(ED2K_BLOQUE)
            if not bloque:
                break
            total += len(bloque)
            partes.append(md4(bloque))
    if total < ED2K_BLOQUE:
        return (partes[0] if partes else md4(b"")).hex()
    if total % ED2K_BLOQUE == 0:  # eMule añade el hash de un bloque vacío
        partes.append(md4(b""))
    return md4(b"".join(partes)).hex()


class CacheEd2k:
    """Enlace ed2k por (ruta, tamaño, fecha): solo se lee entero lo nuevo."""

    def __init__(self, ruta, activo=True):
        self.ruta, self.activo, self.errores = ruta, activo, 0
        self.datos = leer_json(ruta)

    def enlace(self, fichero):
        try:
            st = os.stat(fichero)
            clave = f"{fichero}|{st.st_size}|{st.st_mtime_ns}"
            if clave not in self.datos:
                if not self.activo:
                    return "-"
                self.datos[clave] = ed2k(fichero)
                escribir(self.ruta, json.dumps(self.datos))  # se guarda fichero a fichero
            nombre = urllib.parse.quote(os.fsencode(os.path.basename(fichero)))
            return f"ed2k://|file|{nombre}|{st.st_size}|{self.datos[clave]}|/"
        except (OSError, subprocess.SubprocessError) as e:
            print(f"ed2k: {fichero}: {e}", file=sys.stderr)
            self.errores += 1
            return "-"


def limpiar_url(url):
    """Página del torrent sin usuario, passkeys ni claves."""
    if not url or not url.startswith(("http://", "https://")):
        return "-"
    u = urllib.parse.urlsplit(url)
    consulta = [(k, v) for k, v in urllib.parse.parse_qsl(u.query)
                if not SECRETO.search(k) and not re.fullmatch(r"[A-Za-z0-9]{24,}", v)]
    camino = re.sub(r"(?<=/)[A-Za-z0-9]{24,}(?=[./]|$)", "x", u.path)
    return urllib.parse.urlunsplit((u.scheme, u.netloc.rsplit("@", 1)[-1], camino,
                                    urllib.parse.urlencode(consulta), ""))


def procedencia(historial, file_id, clientes_emule):
    """Importación del fichero actual (por fileId) y, con su downloadId, el grabbed. Nunca el de una versión anterior."""
    importados = [r for r in historial if r.get("eventType") == "downloadFolderImported"
                  and str(r.get("data", {}).get("fileId")) == str(file_id)]
    info = {"origen": "desconocido", "release": "-", "indexador": "-", "pagina": "-", "hash": None}
    if not importados:
        return info
    imp = max(importados, key=lambda r: r.get("date", ""))
    bajada = imp.get("downloadId") or ""
    pedidos = [r for r in historial if bajada and r.get("eventType") == "grabbed" and r.get("downloadId") == bajada]
    pedido = max(pedidos, key=lambda r: r.get("date", "")) if pedidos else None
    cliente = ""
    for r in (pedido, imp):
        datos = (r or {}).get("data", {})
        cliente = cliente or datos.get("downloadClientName") or datos.get("downloadClient") or ""
    if cliente.lower() in clientes_emule:
        info["origen"] = "emule"
    elif "torrent" in cliente.lower() and re.fullmatch(r"[0-9A-Fa-f]{40}", bajada):
        info["origen"], info["hash"] = "torrent", bajada.lower()
    if pedido:
        info["release"] = pedido.get("sourceTitle") or "-"
        info["indexador"] = pedido.get("data", {}).get("indexer") or "-"
        info["pagina"] = limpiar_url(pedido.get("data", {}).get("nzbInfoUrl"))
    return info


def campos_video(fichero, local, historial, cfg, cache):
    info = procedencia(historial, fichero["id"], cfg["emule"])
    nombre = os.path.basename(fichero.get("path") or fichero.get("relativePath") or "")
    release = info["release"] if info["release"] != "-" else fichero.get("sceneName") or "-"
    enlace = f"magnet:?xt=urn:btih:{info['hash']}" if info["hash"] else cache.enlace(local)
    return {"calidad": fichero.get("quality", {}).get("quality", {}).get("name") or "-",
            "bytes": fichero.get("size") or 0, "fichero": nombre, "origen": info["origen"],
            "release": release, "indexador": info["indexador"], "pagina": info["pagina"], "enlace": enlace}


def ruta_local(ruta, cfg):
    """/data/... (ruta dentro del contenedor) -> ruta en el NAS."""
    return cfg["data_dir"] + ruta[len("/data"):] if ruta.startswith("/data/") else ruta


def sin_gestionar(carpeta, gestionados, columnas_clave, cache):
    for raiz, _, ficheros in os.walk(carpeta):
        for f in ficheros:
            ruta = os.path.join(raiz, f)
            if not f.lower().endswith(VIDEO) or os.path.realpath(ruta) in gestionados:
                continue
            try:
                tam = os.path.getsize(ruta)
            except OSError as e:  # enlace roto
                print(f"sin gestionar: {legible(ruta)}: {e}", file=sys.stderr)
                continue
            relativa = legible(os.path.relpath(ruta, carpeta))
            entrada = {c: "-" for c in columnas_clave}
            entrada.update({columnas_clave[0]: relativa, "calidad": "-", "bytes": tam,
                            "fichero": legible(f), "origen": "sin-gestionar", "release": "-", "indexador": "-",
                            "pagina": "-", "enlace": cache.enlace(ruta)})
            yield "f:" + relativa, entrada


# ---------- orígenes ----------

def peliculas(api, cfg, cache):
    entradas, gestionados = {}, set()
    for m in api("movie"):
        fichero = m.get("movieFile")
        if not m.get("hasFile") or not fichero:
            continue
        local = ruta_local(fichero["path"], cfg)
        gestionados.add(os.path.realpath(local))
        historial = api(f"history/movie?movieId={m['id']}")
        entradas[str(m["tmdbId"])] = {"titulo": m["title"], "año": m.get("year"), "tmdb": m["tmdbId"],
                                      **campos_video(fichero, local, historial, cfg, cache)}
    if not entradas:
        raise RuntimeError("Radarr no devuelve ninguna película con fichero")
    entradas.update(sin_gestionar(os.path.join(cfg["data_dir"], "media/movies"), gestionados,
                                  ["titulo", "año", "tmdb"], cache))
    return entradas


def series(api, cfg, cache):
    entradas, gestionados = {}, set()
    for s in api("series"):
        ficheros = {f["id"]: f for f in api(f"episodefile?seriesId={s['id']}")}
        if not ficheros:
            continue
        historial = api(f"history/series?seriesId={s['id']}")
        video = {}
        for fid, f in ficheros.items():
            local = ruta_local(f["path"], cfg)
            gestionados.add(os.path.realpath(local))
            video[fid] = campos_video(f, local, historial, cfg, cache)
        for e in api(f"episode?seriesId={s['id']}"):
            if e.get("episodeFileId") in video:
                num = f"S{e['seasonNumber']:02d}E{e['episodeNumber']:02d}"
                entradas[f"{s['tvdbId']}|{num}"] = {"serie": s["title"], "año": s.get("year"), "tvdb": s["tvdbId"],
                                                    "episodio": num, **video[e["episodeFileId"]]}
    if not entradas:
        raise RuntimeError("Sonarr no devuelve ningún episodio con fichero")
    entradas.update(sin_gestionar(os.path.join(cfg["data_dir"], "media/tv"), gestionados,
                                  ["serie", "año", "tvdb", "episodio"], cache))
    return entradas


def libros(cfg):
    con = sqlite3.connect(f"file:{urllib.parse.quote(cfg['calibre_db'])}?mode=ro", uri=True, timeout=30)
    try:
        autores = {}
        for libro, nombre in con.execute("select l.book, a.name from books_authors_link l "
                                         "join authors a on a.id = l.author order by l.id"):
            autores.setdefault(libro, []).append(nombre.replace("|", ","))
        formatos = {}
        for libro, formato, tam in con.execute("select book, format, uncompressed_size from data"):
            formatos.setdefault(libro, []).append((formato, tam))
        entradas = {}
        for libro, titulo, uuid in con.execute("select id, title, uuid from books"):
            fs = formatos.get(libro, [])
            entradas[uuid] = {"autor": " & ".join(autores.get(libro, ["-"])), "titulo": titulo,
                              "formatos": ",".join(sorted(f for f, _ in fs)) or "-",
                              "MB": round(sum(t for _, t in fs) / 1e6, 1)}
    finally:
        con.close()
    if not entradas:
        raise RuntimeError("la base de Calibre no tiene libros")
    return entradas


def tamano(ruta):
    if os.path.isfile(ruta):
        return os.path.getsize(ruta)
    total = 0
    for raiz, _, ficheros in os.walk(ruta):
        total += sum(os.path.getsize(os.path.join(raiz, f)) for f in ficheros
                     if os.path.isfile(os.path.join(raiz, f)))
    return total


def juegos(cfg):
    entradas = {}

    def apuntar(plataforma, nombre, ruta):
        b = tamano(ruta)
        nombre = legible(nombre)
        entradas[f"{plataforma}/{nombre}"] = {"plataforma": plataforma, "juego": nombre, "GB": round(b / 1e9, 3),
                                              "nota": "carpeta vacía" if b == 0 else "-"}

    pc = os.path.join(cfg["juegos_dir"], "pc")
    for nombre in os.listdir(pc):
        if not nombre.startswith("."):
            apuntar("pc", nombre, os.path.join(pc, nombre))
    roms = os.path.join(cfg["juegos_dir"], "emulation", "roms")
    for sistema in os.listdir(roms):
        carpeta = os.path.join(roms, sistema)
        if sistema.startswith(".") or not os.path.isdir(carpeta):
            continue
        for nombre in os.listdir(carpeta):
            ruta = os.path.join(carpeta, nombre)
            if nombre.startswith(".") or nombre.lower().endswith(NO_ROM):
                continue
            if os.path.isdir(ruta) and nombre.lower() in NO_ROM_DIR:
                continue
            apuntar(sistema, nombre, ruta)
    if not entradas:
        raise RuntimeError("no hay ningún juego en las carpetas")
    return entradas


# ---------- inventario acumulativo y salida ----------

def acumular(anterior, actual, hoy):
    """Devuelve (inventario, altas, ausentes_nuevos). Nada se borra."""
    nuevo, altas, ausentes = {}, [], []
    for clave, e in actual.items():
        previo = anterior.get(clave)
        if previo is None or previo.get("ausente"):
            altas.append(clave)
        if previo and previo.get("fichero") == e.get("fichero") and previo.get("bytes") == e.get("bytes"):
            # mismo fichero: un historial recortado o un fallo de lectura no borran lo ya anotado
            e = {k: (previo[k] if v == "-" and previo.get(k, "-") != "-" else v) for k, v in e.items()}
        nuevo[clave] = {k: v for k, v in e.items() if k != "ausente"}
    for clave, previo in anterior.items():
        if clave not in actual:
            if not previo.get("ausente"):
                ausentes.append(clave)
            nuevo[clave] = {**previo, "ausente": previo.get("ausente") or hoy}
    return nuevo, altas, ausentes


def celda(v):
    return re.sub(r"[\t\r\n]+", " ", str("-" if v is None or v == "" else v))


def texto(tipo, entradas, hoy):
    columnas = COLUMNAS[tipo]
    presentes = [e for e in entradas.values() if not e.get("ausente")]
    cabecera = f"# {tipo} · {hoy} · {len(presentes)} presentes · {len(entradas) - len(presentes)} ausentes"
    if "bytes" in columnas:  # un fichero multiepisodio solo cuenta una vez
        unicos = {(e.get("serie") or e.get("titulo"), e["fichero"]): e["bytes"] for e in presentes}
        cabecera += f" · {sum(unicos.values()) / 1e9:.1f} GB"
    filas = sorted(entradas.values(), key=lambda e: (e.get("origen") == "sin-gestionar",
                                                    [celda(e.get(c)).casefold() for c in columnas[:4]]))
    lineas = [cabecera, "\t".join(columnas + ["ausente desde"])]
    lineas += ["\t".join([celda(e.get(c)) for c in columnas] + [e.get("ausente", "")]).rstrip("\t") for e in filas]
    return "\n".join(lineas) + "\n"


def leer_json(ruta):
    """Vacío si no existe; si está corrupto, falla: no se puede empezar de cero en silencio."""
    try:
        with open(ruta, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return {}


def escribir(ruta, contenido, dueno=None):
    tmp = ruta + ".tmp"
    with open(tmp, "w", encoding="utf-8", errors="replace") as f:
        f.write(contenido)
        f.flush()
        os.fsync(f.fileno())
    os.chmod(tmp, 0o640 if dueno else 0o644)
    if dueno and os.geteuid() == 0:
        os.chown(tmp, *dueno)
    os.replace(tmp, ruta)


def crear_carpeta(ruta, dueno=None):
    """Permisos y dueño solo en la carpeta que crea el script, nunca en una que ya existía."""
    nueva = not os.path.isdir(ruta)
    os.makedirs(ruta, exist_ok=True)
    if dueno and nueva:
        os.chmod(ruta, 0o750)
        if os.geteuid() == 0:
            os.chown(ruta, *dueno)


def notificar(cfg, prioridad, etiquetas, titulo, mensaje):
    if not cfg["ntfy_url"]:
        return
    msg = {"topic": cfg["ntfy_topic"], "priority": prioridad, "tags": etiquetas, "title": titulo, "message": mensaje}
    req = urllib.request.Request(cfg["ntfy_url"], data=json.dumps(msg).encode(),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=10):
        pass


def ejecutar(origenes, salida, dueno, hoy):
    """Actualiza cada fichero por separado. Devuelve (resumen, fallos)."""
    crear_carpeta(salida, dueno)
    ruta_estado = os.path.join(salida, "estado.json")
    estado = leer_json(ruta_estado)
    resumen, fallos = [], []
    for tipo, origen in origenes.items():
        try:
            actual = origen()
            anterior = estado.get(tipo, {})
            estado[tipo], altas, ausentes = acumular(anterior, actual, hoy)
            escribir(os.path.join(salida, f"{tipo}.txt"), texto(tipo, estado[tipo], hoy), dueno)
            escribir(ruta_estado, json.dumps(estado, ensure_ascii=False), dueno)
        except Exception as e:  # un origen caído no impide los demás
            fallos.append(f"{tipo}: {e}")
            continue
        linea = f"{tipo}: {len(actual)} (+{len(altas) if anterior else 0}, -{len(ausentes)})"
        if ausentes:
            linea += " · faltan: " + "; ".join(sorted(ausentes)[:5]) + ("…" if len(ausentes) > 5 else "")
        resumen.append(linea)
    return resumen, fallos


def configuracion():
    env = cargar_env(os.environ.get("ENV_FILE", "/mnt/vault/secrets/inventario-medios.env"))
    return {
        "radarr_url": env.get("RADARR_URL", ""),
        "sonarr_url": env.get("SONARR_URL", ""),
        "radarr_config": env.get("RADARR_CONFIG", "/mnt/vault/apps/radarr/data/config.xml"),
        "sonarr_config": env.get("SONARR_CONFIG", "/mnt/vault/apps/sonarr/data/config.xml"),
        "data_dir": env.get("DATA_DIR", "/mnt/tank/data"),
        "calibre_db": env.get("CALIBRE_DB", "/mnt/tank/media/ebooks/metadata.db"),
        "juegos_dir": env.get("JUEGOS_DIR", "/mnt/tank/media/games"),
        "salida": env.get("SALIDA", "/mnt/vault/documents/personal/inventario"),
        "cache_dir": env.get("CACHE_DIR", "/mnt/vault/cache/inventario-medios"),
        "metricas_dir": env.get("METRICS_DIR", "/mnt/vault/cache/qbit-vigia/metrics"),
        "dueno": (int(env.get("PUID", "3000")), int(env.get("PGID", "3000"))),
        "emule": {c.strip().lower() for c in env.get("CLIENTES_EMULE", "mularr").split(",")},
        "ntfy_url": env.get("NTFY_URL", ""),
        "ntfy_topic": env.get("NTFY_TOPIC", "homelab-alertas"),
    }


def main():
    args = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    args.add_argument("--salida", help="otra carpeta de salida (pruebas)")
    args.add_argument("--sin-ed2k", action="store_true", help="no calcular enlaces ed2k nuevos")
    args.add_argument("--sin-avisos", action="store_true", help="ni ntfy ni métrica")
    opc = args.parse_args()
    cfg = configuracion()
    # una prueba no puede dar por bueno el inventario de verdad: ni avisos ni métrica
    prueba = bool(opc.salida) or opc.sin_ed2k
    os.nice(10)
    crear_carpeta(cfg["cache_dir"])
    cerrojo = open(os.path.join(cfg["cache_dir"], "cerrojo"), "w")
    try:
        fcntl.flock(cerrojo, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        print("ya hay una pasada en marcha")
        return 0
    hoy = datetime.date.today().isoformat()
    try:
        cache = CacheEd2k(os.path.join(cfg["cache_dir"], "ed2k.json"), activo=not opc.sin_ed2k)
        resumen, fallos = ejecutar({
            "peliculas": lambda: peliculas(Arr(cfg["radarr_url"], cfg["radarr_config"]), cfg, cache),
            "series": lambda: series(Arr(cfg["sonarr_url"], cfg["sonarr_config"]), cfg, cache),
            "libros": lambda: libros(cfg),
            "juegos": lambda: juegos(cfg),
        }, opc.salida or cfg["salida"], cfg["dueno"], hoy)
        if cache.errores:
            fallos.append(f"{cache.errores} enlaces ed2k sin calcular")
    except Exception as e:
        resumen, fallos = [], [f"fallo general: {e}"]
    print("\n".join(resumen + fallos))
    if not (opc.sin_avisos or prueba):
        if fallos:
            notificar(cfg, 4, ["warning"], "Inventario de medios con fallos", "\n".join(fallos + resumen))
        else:
            crear_carpeta(cfg["metricas_dir"])
            escribir(os.path.join(cfg["metricas_dir"], "inventario.prom"),
                     "# TYPE inventario_medios_ultimo_exito_timestamp_seconds gauge\n"
                     f"inventario_medios_ultimo_exito_timestamp_seconds {int(time.time())}\n")
            notificar(cfg, 2, ["card_index_dividers"], "Inventario de medios al día", "\n".join(resumen))
    return 1 if fallos else 0


if __name__ == "__main__":
    sys.exit(main())
