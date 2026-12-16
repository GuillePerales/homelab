#!/usr/bin/env python3
"""Nombre y contexto ocupado de las sesiones de Claude Code, para el collector textfile.

La telemetría de Claude Code solo lleva el id de la sesión. Este programa lee del historial
local el título y el uso de la última respuesta, y escribe un .prom que sirve node_exporter.
No lee ni publica el contenido de los mensajes. Solo biblioteca estándar.
"""

import argparse
import glob
import json
import os
import signal
import sys
import time

MAX_AGE = 24 * 3600  # sesiones con actividad en el último día


class Transcript:
    """Un historial: hasta dónde se ha leído y lo último que interesa."""

    def __init__(self):
        self.offset = 0
        self.ai_title = ""
        self.custom_title = ""
        self.context = None

    def read(self, path):
        if os.path.getsize(path) < self.offset:
            self.__init__()
        with open(path, "rb") as f:
            f.seek(self.offset)
            for line in f:
                if not line.endswith(b"\n"):  # línea a medias: se relee luego
                    break
                self.offset += len(line)
                if b'-title"' in line or b'"usage"' in line:
                    self.parse(line)

    def parse(self, line):
        try:
            record = json.loads(line)
            kind = record.get("type")
            if kind == "ai-title":
                self.ai_title = str(record["aiTitle"])
            elif kind == "custom-title":
                self.custom_title = str(record["customTitle"])
            elif kind == "assistant" and not record.get("isSidechain"):
                usage = record["message"]["usage"]
                total = sum(usage.get(k) or 0 for k in (
                    "input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"))
                if total:
                    self.context = total
        except (ValueError, KeyError, TypeError, AttributeError):
            pass


def escape(value):
    return value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ")


def render(projects, cache):
    info, context = [], []
    now = time.time()
    seen = set()
    for path in sorted(glob.glob(os.path.join(glob.escape(projects), "*", "*.jsonl"))):
        try:
            mtime = os.path.getmtime(path)
            if now - mtime > MAX_AGE:
                continue
            transcript = cache.setdefault(path, Transcript())
            transcript.read(path)
        except OSError:
            continue
        seen.add(path)
        session = os.path.basename(path)[: -len(".jsonl")]
        if transcript.context is None or session in (s for s, _ in info):
            continue
        name = transcript.custom_title or transcript.ai_title or "sin título " + session[:8]
        # El valor es la última actividad: si el título cambia, la serie nueva gana a la vieja
        info.append((session, 'claude_session_info{session_id="%s",session_name="%s"} %d'
                     % (escape(session), escape(name[:80]), mtime)))
        context.append('claude_session_context_tokens{session_id="%s"} %d'
                       % (escape(session), transcript.context))
    for path in set(cache) - seen:
        del cache[path]
    return "\n".join(
        ["# HELP claude_session_info Nombre de cada sesión; el valor es su última actividad.",
         "# TYPE claude_session_info gauge"] + [line for _, line in info] +
        ["# HELP claude_session_context_tokens Tokens de contexto de la última respuesta.",
         "# TYPE claude_session_context_tokens gauge"] + context) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--projects-dir", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--interval", type=float, default=15)
    args = parser.parse_args()
    temporary = args.output + ".tmp"  # node_exporter solo lee *.prom
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    cache = {}
    try:
        while True:
            with open(temporary, "w", encoding="utf-8") as f:
                f.write(render(args.projects_dir, cache))
            os.chmod(temporary, 0o644)
            os.replace(temporary, args.output)
            time.sleep(args.interval)
    finally:
        # Parado no debe quedar un fichero viejo que node_exporter siga sirviendo
        for path in (temporary, args.output):
            if os.path.exists(path):
                os.remove(path)


if __name__ == "__main__":
    main()
