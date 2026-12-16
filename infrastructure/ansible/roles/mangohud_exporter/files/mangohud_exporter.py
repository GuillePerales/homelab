#!/usr/bin/env python3
"""Exporter de Prometheus para los CSV que MangoHud escribe mientras se juega.

Sigue los CSV que están creciendo en la carpeta de logs (uno por proceso), también en
subcarpetas porque GOverlay los mueve a una por juego, y publica FPS e
histograma de frametime por juego. Solo biblioteca estándar.
"""

import argparse
import glob
import os
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

# Límites en segundos: 240, 165, 144, 120, 90, 60, 45, 30 y 20 FPS entre otros
BUCKETS = (0.002, 0.00417, 0.005, 0.00607, 0.00695, 0.00834, 0.01, 0.01112, 0.0134,
           0.01667, 0.0223, 0.028, 0.03334, 0.05, 0.1, 0.25)
STAMP = re.compile(r"_\d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2}\.csv$")
WINDOW = 5.0  # segundos que promedian los FPS y para dar un juego por activo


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


class Collector:
    def __init__(self, directory, ignore):
        self.directory = directory
        self.ignore = {name.lower() for name in ignore}
        self.logs = {}
        self.games = {}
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

    def render(self):
        out = [
            "# HELP mangohud_fps FPS medios de los últimos segundos.",
            "# TYPE mangohud_fps gauge",
            "# HELP mangohud_frametime_seconds Frametime de cada muestra de MangoHud.",
            "# TYPE mangohud_frametime_seconds histogram",
        ]
        with self.lock:
            for game, stats in sorted(self.games.items()):
                label = 'game="%s"' % game.replace("\\", "\\\\").replace('"', '\\"')
                if stats.recent:
                    fps = sum(s[1] for s in stats.recent) / len(stats.recent)
                    out.append("mangohud_fps{%s} %.2f" % (label, fps))
                for limit, n in zip(BUCKETS, stats.buckets):
                    out.append('mangohud_frametime_seconds_bucket{%s,le="%g"} %d' % (label, limit, n))
                out.append('mangohud_frametime_seconds_bucket{%s,le="+Inf"} %d' % (label, stats.count))
                out.append("mangohud_frametime_seconds_sum{%s} %.6f" % (label, stats.sum))
                out.append("mangohud_frametime_seconds_count{%s} %d" % (label, stats.count))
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
            time.sleep(1)

    threading.Thread(target=loop, daemon=True).start()
    host, port = args.listen.rsplit(":", 1)
    ThreadingHTTPServer((host, int(port)), Handler).serve_forever()


if __name__ == "__main__":
    main()
