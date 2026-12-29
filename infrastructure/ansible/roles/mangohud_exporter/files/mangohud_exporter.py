#!/usr/bin/env python3
"""Exporter de Prometheus para los CSV que MangoHud escribe mientras se juega.

Sigue los CSV que están creciendo en la carpeta de logs (uno por proceso), también en
subcarpetas porque GOverlay los mueve a una por juego, y publica FPS e
histograma de frametime por juego. De los ya cerrados calcula el resumen de cada partida, con la
versión de Steam y los ajustes gráficos que tenía el juego al cerrarse el registro. De los juegos que
lo permiten, publica además la zona en la que se juega.
Solo biblioteca estándar.
"""

import argparse
import array
import configparser
import datetime
import glob
import json
import os
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

# Límites en segundos: 240, 165, 144, 120, 90, 60, 45, 30 y 20 FPS entre otros
BUCKETS = (0.002, 0.00417, 0.005, 0.00607, 0.00695, 0.00834, 0.01, 0.01112, 0.0134,
           0.01667, 0.0223, 0.028, 0.03334, 0.05, 0.1, 0.25)
STAMP = re.compile(r"_(\d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2})\.csv$")
WINDOW = 5.0  # segundos que promedian los FPS y para dar un juego por activo

# Partidas: guardar el HUD o parar el registro parte el CSV en trozos, que se vuelven a unir
SESSION_GAP = 60  # segundos entre dos registros del mismo juego para contarlos como una partida
SESSION_MIN = 60  # una partida más corta no se publica
SESSION_DAYS = 30
SESSION_MAX = 20  # las últimas que se publican
# Al arrancar el juego MangoHud apunta a veces un primer frametime de horas (el tiempo que lleva
# encendido el PC)
MAX_FRAMETIME_MS = 10000
GPU_BUSY = 95  # % de uso desde el que la GPU es la que frena
PEAKS = ("gpu_temp", "cpu_temp", "gpu_power", "gpu_vram_used")  # columnas con máximo por partida
SNAPSHOT_AGE = 600  # segundos: un registro cerrado hace más ya no se sabe con qué ajustes se jugó
SESSION_HELP = {
    "start_timestamp_seconds": "Inicio de la partida.",
    "duration_seconds": "Tiempo registrado de la partida, sin la inactividad.",
    "fps_avg": "FPS medios de la partida.",
    "fps_low_1": "FPS del 1 % de muestras más lentas.",
    "fps_low_01": "FPS del 0,1 % de muestras más lentas.",
    "stutters": "Muestras que tardan más del doble que las de alrededor.",
    "gpu_busy_ratio": "Parte de la partida con la GPU al 95 % o más.",
    "gpu_temp_max_celsius": "Temperatura máxima de la GPU.",
    "cpu_temp_max_celsius": "Temperatura máxima de la CPU.",
    "gpu_power_max_watts": "Consumo máximo de la GPU.",
    "vram_max_bytes": "VRAM máxima en uso.",
}


class Game:
    def __init__(self):
        self.buckets = [0] * len(BUCKETS)
        self.count = 0
        self.sum = 0.0
        self.recent = []  # (instante, fps)
        self.since = 0.0  # inicio de la racha actual de muestras, con la misma tolerancia que las partidas
        self.last = 0.0

    def add(self, now, fps, frametime):
        if now - self.last > SESSION_GAP:
            self.since = now
        self.last = now
        self.count += 1
        self.sum += frametime
        for i, limit in enumerate(BUCKETS):
            if frametime <= limit:
                self.buckets[i] += 1
        self.recent.append((now, fps))


class Log:
    """Un CSV abierto: posición leída y columnas."""

    def __init__(self, path):
        self.path = path
        self.columns = None
        with open(path, "rb") as f:
            for _ in range(5):
                line = f.readline()
                if line.startswith(b"fps,") and line.endswith(b"\n"):
                    self.columns = line.decode().strip().split(",")
                    self.header_end = f.tell()
                    break
            # Lo escrito antes de arrancar el exporter no se repite como si fuera de ahora
            size = f.seek(0, os.SEEK_END)
        fresh = time.time() - os.path.getctime(path) < 2 * WINDOW or size < 65536
        self.offset = (self.header_end if fresh else size) if self.columns else 0

    def read(self):
        with open(self.path, "rb") as f:
            f.seek(self.offset)
            data = f.read()
        end = data.rfind(b"\n") + 1  # la última línea puede estar a medias
        self.offset += end
        fps_i, ft_i = self.columns.index("fps"), self.columns.index("frametime")
        for line in data[:end].decode(errors="replace").splitlines():
            parts = line.split(",")
            try:
                yield float(parts[fps_i]), float(parts[ft_i]) / 1000
            except (ValueError, IndexError):
                continue


def labels(**values):
    return ",".join('%s="%s"' % (k, v.replace("\\", "\\\\").replace('"', '\\"').replace("\n", " "))
                    for k, v in values.items())


def game_label(game):
    return labels(game=game)


# ── Versión y ajustes de cada juego (Steam y Proton) ─────────────────────────────
def steam_libraries(steam):
    try:
        with open(os.path.join(steam, "steamapps", "libraryfolders.vdf")) as f:
            return re.findall(r'"path"\s+"([^"]+)"', f.read()) or [steam]
    except OSError:
        return [steam]


def steam_app(steam, appid):
    """Build de Steam, prefijo de Proton y carpeta de instalación del juego, o vacíos si no está."""
    for library in steam_libraries(steam):
        try:
            with open(os.path.join(library, "steamapps", "appmanifest_%s.acf" % appid)) as f:
                manifest = f.read()
        except OSError:
            continue
        build = re.search(r'"buildid"\s+"(\d+)"', manifest)
        installdir = re.search(r'"installdir"\s+"([^"]+)"', manifest)
        steamapps = os.path.join(library, "steamapps")
        return ((build.group(1) if build else ""), os.path.join(steamapps, "compatdata", str(appid), "pfx"),
                os.path.join(steamapps, "common", installdir.group(1)) if installdir else "")
    return "", "", ""


def settings_kcd2(prefix):
    """Kingdom Come: Deliverance II. El significado de los números del escalado no está confirmado."""
    path = os.path.join(prefix, "drive_c/users/steamuser/Saved Games/kingdomcome2/profiles/default/attributes.xml")
    with open(path, errors="replace") as f:
        values = dict(re.findall(r'name="([^"]+)" value="([^"]*)"', f.read()))
    specs = {v for k, v in values.items() if k.startswith("sys_spec_")}
    detail = specs.pop() if len(specs) == 1 else "mixto"
    return "Detalle %s · escalado %s/%s · VSync %s" % (
        detail, values.get("upscalingTechnology", "?"), values.get("upscalingMode", "?"),
        "sí" if values.get("vsync") == "1" else "no")


def settings_poe2(prefix):
    """Path of Exile 2: solo la sección [DISPLAY] del fichero de configuración."""
    path = os.path.join(prefix, "drive_c/users/steamuser/Documents/My Games/Path of Exile 2/"
                                "poe2_production_Config.ini")
    config = configparser.ConfigParser(strict=False, interpolation=None)
    with open(path, encoding="utf-8-sig", errors="replace") as f:
        config.read_file(f)
    d = config["DISPLAY"]
    parts = ["%sx%s" % (d.get("resolution_width", "?"), d.get("resolution_height", "?"))]
    upscale = d.get("upscale", "")
    parts.append("%s %s" % (upscale, d.get("upscale_quality", "")) if upscale not in ("", "None", "Off")
                 else "sin escalado")
    parts.append("VSync %s" % d.get("vsync_mode", "?"))
    if d.get("use_dynamic_resolution") == "true":
        parts.append("resolución dinámica a %s FPS" % d.get("dynamic_resolution_fps", "?"))
    if d.get("framerate_limit_enabled") == "true":
        parts.append("límite %s FPS" % d.get("framerate_limit", "?"))
    return " · ".join(parts)


READERS = {"kcd2": settings_kcd2, "poe2": settings_poe2}


# ── Zona en la que se juega ──────────────────────────────────────────────────────
# La etiqueta tiene que ir justo detrás de la cabecera: un mensaje de chat no puede hacerse pasar por zona
POE2_SCENE = re.compile(rb"^(\d{4}/\d\d/\d\d \d\d:\d\d:\d\d) \d+ [0-9a-f]+ \[[A-Z]+ Client \d+\] "
                        rb"\[SCENE\] Set Source \[(.*)\]\s*$")
POE2_SKIP = re.compile(r"^(\(null\)|Acto \d+|Act \d+)$")  # transición y panel del acto: no cambian la zona


class Poe2Zones:
    """Sigue logs/Client.txt de Path of Exile 2 y lee solo las líneas «[SCENE] Set Source»: el registro
    tiene también el chat. «(unknown)» es la entrada al juego o la elección de personaje: sin zona."""

    def __init__(self, install):
        self.path = os.path.join(install, "logs", "Client.txt")
        self.offset = 0
        self.zone, self.when = "", 0.0

    def poll(self):
        try:
            size = os.path.getsize(self.path)
        except OSError:
            return
        if size < self.offset:  # el juego lo ha vaciado
            self.offset = 0
        if size == self.offset:
            return
        with open(self.path, "rb") as f:
            f.seek(self.offset)
            data = f.read()
        end = data.rfind(b"\n") + 1
        self.offset += end
        for line in data[:end].splitlines():
            if b"[SCENE] Set Source [" not in line:
                continue
            match = POE2_SCENE.match(line)
            if not match:
                continue
            name = match.group(2).decode("utf-8", "replace").strip()
            if POE2_SKIP.match(name):
                continue
            self.zone = "" if name == "(unknown)" else name
            self.when = time.mktime(time.strptime(match.group(1).decode(), "%Y/%m/%d %H:%M:%S"))


ZONES = {"poe2": Poe2Zones}


def snapshot(steam, game):
    """{"build", "settings"} del juego ahora mismo; vacíos si no se pueden leer."""
    if not game:
        return {"build": "", "settings": ""}
    build, prefix, _ = steam_app(steam, game["appid"])
    try:
        settings = READERS[game["settings"]](prefix) if prefix and game.get("settings") else ""
    except (OSError, KeyError, ValueError, configparser.Error):
        settings = ""
    return {"build": build, "settings": settings}


class Snapshots:
    """Versión y ajustes de cada registro, tomados al cerrarse y guardados para no perderlos al
    reiniciar el exporter: leídos después podrían ser los de otra partida."""

    def __init__(self, path, steam, games):
        self.path, self.steam, self.games = path, steam, games
        self.saved = {}
        if path:
            try:
                with open(path) as f:
                    self.saved = json.load(f)
            except (OSError, ValueError):
                self.saved = {}

    def get(self, name, game, mtime, now):
        if name not in self.saved and now - mtime < SNAPSHOT_AGE:
            self.saved[name] = {**snapshot(self.steam, self.games.get(game)), "mtime": mtime}
            self.save(now)
        return self.saved.get(name, {"build": "", "settings": ""})

    def save(self, now):
        self.saved = {k: v for k, v in self.saved.items() if now - v["mtime"] <= SESSION_DAYS * 86400}
        if not self.path:
            return
        tmp = self.path + ".tmp"
        with open(tmp, "w") as f:
            json.dump(self.saved, f, ensure_ascii=False)
        os.replace(tmp, self.path)


def load_pauses(path):
    """Tramos [inicio, fin] sin nadie delante que publica playlog. Sin fichero o roto, ninguno."""
    try:
        with open(path) as f:
            return [(float(a), float(b)) for a, b in json.load(f)]
    except (OSError, TypeError, ValueError):
        return []


def clip(pauses, start, end):
    return tuple((max(a, start), min(b, end)) for a, b in pauses if a < end and b > start)


class Closed:
    """Un CSV que ya no crece: inicio, duración, frametimes (ms), tirones y datos del equipo. Lo grabado dentro
    de `pauses` no cuenta; `span` es lo que abarca el CSV y `duration` lo jugado."""

    def __init__(self, path, mtime, pauses=()):
        self.mtime = mtime
        self.start = log_start(path)
        self.span = 0.0
        self.frametimes = array.array("f")
        self.gpu_busy = 0
        self.peaks = dict.fromkeys(PEAKS, 0.0)
        columns = None
        with open(path, errors="replace") as f:
            for line in f:
                parts = line.rstrip("\n").split(",")
                if columns is None:
                    if parts[0] == "fps":
                        columns = parts
                    continue
                if len(parts) != len(columns):
                    continue
                try:
                    row = dict(zip(columns, map(float, parts)))
                except ValueError:
                    continue
                self.span = row["elapsed"] / 1e9
                if any(a <= self.start + self.span < b for a, b in pauses):
                    continue
                if not 0 < row["frametime"] < MAX_FRAMETIME_MS:
                    continue
                self.frametimes.append(row["frametime"])
                self.gpu_busy += row["gpu_load"] >= GPU_BUSY
                for column in PEAKS:
                    self.peaks[column] = max(self.peaks[column], row[column])
        self.stutters = count_stutters(self.frametimes)
        self.pauses = clip(pauses, self.start, self.start + self.span)
        self.duration = self.span - sum(b - a for a, b in self.pauses)


def count_stutters(frametimes):
    """Muestras que tardan más del doble que la mediana de las de alrededor (un segundo a cada lado).

    Se compara con lo cercano y no con toda la partida: un menú a 60 FPS no es un tirón.
    """
    total = 0
    for i, value in enumerate(frametimes):
        near = sorted(frametimes[max(0, i - 10):i + 11])
        total += value > 2 * near[len(near) // 2]
    return total


class Session:
    """Registros seguidos del mismo juego."""

    def __init__(self, game, start):
        self.game = game
        self.start = start
        self.end = start
        self.logs = []

    def add(self, log):
        self.end = log.start + log.span
        self.logs.append(log)
        self.build = log.info.get("build", "")
        self.settings = log.info.get("settings", "")

    @property
    def duration(self):
        return sum(log.duration for log in self.logs)

    def metrics(self):
        """Los FPS salen con la misma cuenta que el _summary.csv de MangoHud."""
        worst = sorted((ft for log in self.logs for ft in log.frametimes), reverse=True)
        n = len(worst)
        peak = {column: max(log.peaks[column] for log in self.logs) for column in PEAKS}
        return {
            "start_timestamp_seconds": self.start,
            "duration_seconds": self.duration,
            "fps_avg": 1000 * n / sum(worst),
            "fps_low_1": 1000 / worst[max(0, int(n * 0.01) - 1)],
            "fps_low_01": 1000 / worst[max(0, int(n * 0.001) - 1)],
            "stutters": sum(log.stutters for log in self.logs),
            "gpu_busy_ratio": sum(log.gpu_busy for log in self.logs) / n,
            "gpu_temp_max_celsius": peak["gpu_temp"],
            "cpu_temp_max_celsius": peak["cpu_temp"],
            "gpu_power_max_watts": peak["gpu_power"],
            "vram_max_bytes": peak["gpu_vram_used"] * 2**30,
        }


def log_start(path):
    stamp = STAMP.search(os.path.basename(path)).group(1)
    return datetime.datetime.strptime(stamp, "%Y-%m-%d_%H-%M-%S").timestamp()


def build_sessions(closed):
    """closed: pares (juego, Closed). Devuelve (etiquetas, métricas) de cada partida, con la versión y
    los ajustes del último registro."""
    sessions, last = [], {}
    for game, log in sorted(closed, key=lambda c: c[1].start):
        if not log.frametimes:
            continue
        session = last.get(game)
        if session is None or log.start - session.end > SESSION_GAP:
            session = last[game] = Session(game, log.start)
            sessions.append(session)
        session.add(log)
    sessions = [s for s in sessions if s.duration >= SESSION_MIN][-SESSION_MAX:]
    return [(labels(game=s.game, start=time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(s.start)),
                    settings=s.settings, build=s.build), s.metrics()) for s in sessions]


class Collector:
    def __init__(self, directory, ignore, snapshots=None, pauses_file=""):
        self.pauses_file = pauses_file
        self.directory = directory
        self.ignore = {name.lower() for name in ignore}
        self.logs = {}
        self.games = {}
        self.closed = {}
        self.snapshots = snapshots or Snapshots(None, "", {})
        self.zones = {}
        self.sessions = []
        self.lock = threading.Lock()

    def poll(self):
        now = time.time()
        with self.lock:
            pattern = os.path.join(glob.escape(self.directory), "**", "*.csv")
            for path in glob.glob(pattern, recursive=True):
                name = os.path.basename(path)
                game = STAMP.sub("", name)
                if game == name or game.lower() in self.ignore:
                    continue
                try:
                    if now - os.path.getmtime(path) > WINDOW:
                        continue
                    # Por nombre y no por ruta: si se mueve a mitad de partida se sigue donde iba
                    log = self.logs.get(name)
                    if log is None or log.columns is None:
                        log = self.logs[name] = Log(path)
                    log.path = path
                    if log.columns is None:
                        continue
                    for fps, frametime in log.read():
                        self.games.setdefault(game, Game()).add(now, fps, frametime)
                except OSError:
                    continue
            for stats in self.games.values():
                stats.recent = [s for s in stats.recent if now - s[0] <= WINDOW]

    def poll_zones(self):
        """Zona de cada juego que la publica. Solo cuenta un cambio de zona de la racha de juego actual:
        la última zona de la partida anterior no se arrastra a los menús de la siguiente."""
        snapshots = self.snapshots
        for game, config in snapshots.games.items():
            if config.get("zones") not in ZONES:
                continue
            reader = self.zones.get(game)
            if reader is None:
                _, _, install = steam_app(snapshots.steam, config["appid"])
                if not install:
                    continue
                reader = self.zones[game] = ZONES[config["zones"]](install)
            reader.poll()

    def zone(self, game):
        reader, stats = self.zones.get(game), self.games.get(game)
        if not reader or not stats or not stats.recent or reader.when < stats.since - SESSION_GAP:
            return ""
        return reader.zone

    def poll_sessions(self):
        """Resumen de las partidas. No usa el CSV que sigue creciendo: entra cuando se cierra."""
        now = time.time()
        found, changed = {}, False
        pattern = os.path.join(glob.escape(self.directory), "**", "*.csv")
        pauses = load_pauses(self.pauses_file)
        for path in glob.glob(pattern, recursive=True):
            name = os.path.basename(path)
            game = STAMP.sub("", name)
            if game == name or game.lower() in self.ignore:
                continue
            try:
                mtime = os.path.getmtime(path)
                if now - mtime <= WINDOW or now - mtime > SESSION_DAYS * 86400:
                    continue
                _, log = self.closed.get(name, (None, None))
                # El último tramo puede llegar después de cerrarse el CSV: entonces se vuelve a leer
                if (log is None or log.mtime != mtime
                        or log.pauses != clip(pauses, log.start, log.start + log.span)):
                    log, changed = Closed(path, mtime, pauses), True
                    log.info = self.snapshots.get(name, game, mtime, now)
                found[name] = (game, log)
            except (OSError, ValueError):
                continue
        if changed or found.keys() != self.closed.keys():
            self.closed = found
            self.sessions = build_sessions(found.values())

    def render(self):
        out = [
            "# HELP mangohud_fps FPS medios de los últimos segundos.",
            "# TYPE mangohud_fps gauge",
            "# HELP mangohud_frametime_seconds Frametime de cada muestra de MangoHud.",
            "# TYPE mangohud_frametime_seconds histogram",
        ]
        with self.lock:
            for game, stats in sorted(self.games.items()):
                label = game_label(game)
                if stats.recent:
                    fps = sum(s[1] for s in stats.recent) / len(stats.recent)
                    out.append("mangohud_fps{%s} %.2f" % (label, fps))
                for limit, n in zip(BUCKETS, stats.buckets):
                    out.append('mangohud_frametime_seconds_bucket{%s,le="%g"} %d' % (label, limit, n))
                out.append('mangohud_frametime_seconds_bucket{%s,le="+Inf"} %d' % (label, stats.count))
                out.append("mangohud_frametime_seconds_sum{%s} %.6f" % (label, stats.sum))
                out.append("mangohud_frametime_seconds_count{%s} %d" % (label, stats.count))
            out.append("# HELP mangohud_zone Zona en la que se juega: 1 mientras se está en ella.")
            out.append("# TYPE mangohud_zone gauge")
            for game in sorted(self.games):
                zone = self.zone(game)
                if zone:
                    out.append("mangohud_zone{%s} 1" % labels(game=game, zone=zone))
        sessions = self.sessions
        for name, text in SESSION_HELP.items():
            out.append("# HELP mangohud_session_%s %s" % (name, text))
            out.append("# TYPE mangohud_session_%s gauge" % name)
            for label, metrics in sessions:
                out.append("mangohud_session_%s{%s} %.4f" % (name, label, metrics[name]))
        return "\n".join(out) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--log-dir", required=True)
    parser.add_argument("--listen", default="127.0.0.1:9445")
    parser.add_argument("--ignore", default="", help="procesos que no son juegos, separados por comas")
    parser.add_argument("--steam-dir", default=os.path.expanduser("~/.local/share/Steam"))
    parser.add_argument("--games", help="JSON: nombre del CSV → appid de Steam y lector de ajustes")
    parser.add_argument("--state-file", help="dónde guardar la versión y los ajustes de cada registro")
    parser.add_argument("--pauses-file", default="", help="tramos inactivos de playlog, para descontarlos")
    args = parser.parse_args()
    games = {}
    if args.games:
        with open(args.games) as f:
            games = json.load(f)
    collector = Collector(args.log_dir, filter(None, args.ignore.split(",")),
                          Snapshots(args.state_file, args.steam_dir, games),
                          args.pauses_file)

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path != "/metrics":
                self.send_error(404)
                return
            body = collector.render().encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; version=0.0.4; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    def loop():
        while True:
            collector.poll()
            collector.poll_sessions()
            collector.poll_zones()
            time.sleep(1)

    threading.Thread(target=loop, daemon=True).start()
    host, port = args.listen.rsplit(":", 1)
    ThreadingHTTPServer((host, int(port)), Handler).serve_forever()


if __name__ == "__main__":
    main()
