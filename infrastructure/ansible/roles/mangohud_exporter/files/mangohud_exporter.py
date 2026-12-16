#!/usr/bin/env python3
"""Exporter de Prometheus para los CSV que MangoHud escribe mientras se juega.

Sigue los CSV que están creciendo en la carpeta de logs (uno por proceso), también en
subcarpetas porque GOverlay los mueve a una por juego, y publica FPS e
histograma de frametime por juego. De los ya cerrados calcula el resumen de cada partida.
Solo biblioteca estándar.
"""

import argparse
import array
import datetime
import glob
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


class Game:
    def __init__(self):
        self.buckets = [0] * len(BUCKETS)
        self.count = 0
        self.sum = 0.0
        self.recent = []  # (instante, fps)

    def add(self, now, fps, frametime):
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


def game_label(game):
    return 'game="%s"' % game.replace("\\", "\\\\").replace('"', '\\"')


class Closed:
    """Un CSV que ya no crece: inicio, duración y frametimes (ms)."""

    def __init__(self, path, mtime):
        self.mtime = mtime
        self.start = log_start(path)
        self.duration = 0.0
        self.frametimes = array.array("f")
        columns = None
        with open(path, errors="replace") as f:
            for line in f:
                parts = line.rstrip("\n").split(",")
                if columns is None:
                    if parts[0] == "fps":
                        columns = len(parts)
                        ft_i, elapsed_i = parts.index("frametime"), parts.index("elapsed")
                    continue
                try:
                    if len(parts) != columns:
                        continue
                    frametime, elapsed = float(parts[ft_i]), float(parts[elapsed_i]) / 1e9
                except ValueError:
                    continue
                self.duration = elapsed
                if 0 < frametime < MAX_FRAMETIME_MS:
                    self.frametimes.append(frametime)


class Session:
    """Registros seguidos del mismo juego."""

    def __init__(self, game, log):
        self.game = game
        self.start = log.start
        self.end = log.start
        self.duration = 0.0
        self.frametimes = array.array("f")
        self.add(log)

    def add(self, log):
        self.end = log.start + log.duration
        self.duration += log.duration
        self.frametimes.extend(log.frametimes)

    def summary(self):
        """FPS medio, 1 % y 0,1 % bajos, con la misma cuenta que el _summary.csv de MangoHud."""
        worst = sorted(self.frametimes, reverse=True)
        n = len(worst)
        return [1000 * n / sum(worst)] + [1000 / worst[max(0, int(n * p) - 1)] for p in (0.01, 0.001)]


def log_start(path):
    stamp = STAMP.search(os.path.basename(path)).group(1)
    return datetime.datetime.strptime(stamp, "%Y-%m-%d_%H-%M-%S").timestamp()


def build_sessions(closed):
    """closed: pares (juego, Closed). Devuelve (juego, inicio, duración, media, 1 %, 0,1 %)."""
    sessions, last = [], {}
    for game, log in sorted(closed, key=lambda c: c[1].start):
        if not log.frametimes:
            continue
        session = last.get(game)
        if session and log.start - session.end <= SESSION_GAP:
            session.add(log)
        else:
            last[game] = Session(game, log)
            sessions.append(last[game])
    sessions = [s for s in sessions if s.duration >= SESSION_MIN][-SESSION_MAX:]
    return [(s.game, s.start, s.duration, *s.summary()) for s in sessions]


class Collector:
    def __init__(self, directory, ignore):
        self.directory = directory
        self.ignore = {name.lower() for name in ignore}
        self.logs = {}
        self.games = {}
        self.closed = {}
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

    def poll_sessions(self):
        """Resumen de las partidas. No usa el CSV que sigue creciendo: entra cuando se cierra."""
        now = time.time()
        found, changed = {}, False
        pattern = os.path.join(glob.escape(self.directory), "**", "*.csv")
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
                if log is None or log.mtime != mtime:
                    log, changed = Closed(path, mtime), True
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
        names = (("start_timestamp_seconds", "Inicio de la partida."),
                 ("duration_seconds", "Tiempo registrado de la partida."),
                 ("fps_avg", "FPS medios de la partida."),
                 ("fps_low_1", "FPS del 1 % de muestras más lentas."),
                 ("fps_low_01", "FPS del 0,1 % de muestras más lentas."))
        sessions = self.sessions
        for i, (name, text) in enumerate(names, start=1):
            out.append("# HELP mangohud_session_%s %s" % (name, text))
            out.append("# TYPE mangohud_session_%s gauge" % name)
            for session in sessions:
                start = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(session[1]))
                out.append('mangohud_session_%s{%s,start="%s"} %.2f'
                           % (name, game_label(session[0]), start, session[i]))
        return "\n".join(out) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--log-dir", required=True)
    parser.add_argument("--listen", default="127.0.0.1:9445")
    parser.add_argument("--ignore", default="", help="procesos que no son juegos, separados por comas")
    args = parser.parse_args()
    collector = Collector(args.log_dir, filter(None, args.ignore.split(",")))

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
            time.sleep(1)

    threading.Thread(target=loop, daemon=True).start()
    host, port = args.listen.rsplit(":", 1)
    ThreadingHTTPServer((host, int(port)), Handler).serve_forever()


if __name__ == "__main__":
    main()
