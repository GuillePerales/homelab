#!/usr/bin/env python3
"""Compara con Trivy las imágenes que una PR cambia en los compose. Ver README.md.

Uso: trivy-pr.py <base> [head] > informe.md
Sale con 1 si alguna imagen no se ha podido escanear; encontrar CVE no es un fallo.
"""

import json
import os
import re
import subprocess
import sys

TRIVY = os.environ.get("TRIVY_IMAGE", "aquasec/trivy:0.76.2@sha256:8f6bb947dbc528902e11f2f5be52f7b519f6a39d5d148f41166f2040499768fb")
CACHE = os.environ.get("TRIVY_CACHE", os.path.expanduser("~/.cache/trivy"))
RUTA = "services/docker-compose"
MAXIMO = 15  # CVE listados por imagen y sentido


def git(*args):
    return subprocess.run(["git", *args], capture_output=True, text=True, check=True).stdout


def imagenes(commit, fichero):
    """{repositorio: referencia} de un compose en un commit; vacío si no existe."""
    try:
        texto = git("show", f"{commit}:{fichero}")
    except subprocess.CalledProcessError:
        return {}
    refs = re.findall(r"""^\s+image:\s*["']?([^\s"'#]+)""", texto, re.M)
    return {re.sub(r"(:[^:/@]+)?(@sha256:\w+)?$", "", r): r for r in refs}


def cambios(base, head):
    pares = {}
    for f in git("diff", "--name-only", f"{base}...{head}", "--", RUTA).split():
        if not f.endswith("docker-compose.yml"):
            continue
        antes = imagenes(git("merge-base", base, head).strip(), f)
        for repo, nueva in imagenes(head, f).items():
            # Con ${VAR} no se sabe qué se despliega
            if antes.get(repo) != nueva and "$" not in nueva:
                pares[(antes.get(repo), nueva)] = True
    return list(pares)


def escanear(ref):
    """{(CVE, paquete): severidad} de lo HIGH y CRITICAL que ya tiene arreglo."""
    orden = [
        "docker", "run", "--rm", "-v", f"{CACHE}:/root/.cache/trivy", TRIVY, "image", "--quiet",
        "--image-src", "remote", "--scanners", "vuln", "--severity", "HIGH,CRITICAL",
        "--ignore-unfixed", "--format", "json", ref,
    ]
    r = subprocess.run(orden, capture_output=True, text=True, timeout=900)
    if r.returncode:
        raise RuntimeError(r.stderr.strip().splitlines()[-1][:300] if r.stderr.strip() else f"código {r.returncode}")
    return {
        (v["VulnerabilityID"], v["PkgName"]): v["Severity"]
        for res in json.loads(r.stdout).get("Results", [])
        for v in res.get("Vulnerabilities", [])
    }


def cuenta(cves):
    criticas = sum(1 for s in cves.values() if s == "CRITICAL")
    return f"{criticas} críticas, {len(cves) - criticas} altas"


def lista(titulo, claves, cves):
    if not claves:
        return []
    orden = sorted(claves, key=lambda k: (cves[k] != "CRITICAL", k))
    lineas = [f"<details><summary>{titulo}: {len(claves)}</summary>", ""]
    lineas += [f"- `{c}` {cves[(c, p)]} en `{p}`" for c, p in orden[:MAXIMO]]
    if len(orden) > MAXIMO:
        lineas.append(f"- y {len(orden) - MAXIMO} más")
    return lineas + ["", "</details>"]


def corta(ref):
    return re.sub(r"@sha256:(\w{12})\w+", r"@\1", ref)


def main():
    base = sys.argv[1]
    head = sys.argv[2] if len(sys.argv) > 2 else "HEAD"
    print("## Trivy: CVE altas y críticas con arreglo\n")
    pares = cambios(base, head)
    if not pares:
        print("La PR no cambia ninguna imagen.")
        return 0
    fallos = 0
    for antes, nueva in pares:
        print(f"### `{corta(nueva)}`\n")
        try:
            despues = escanear(nueva)
            previo = escanear(antes) if antes else None
        except (RuntimeError, subprocess.TimeoutExpired, json.JSONDecodeError) as e:
            fallos += 1
            print(f"**No se ha podido escanear:** `{e}`\n")
            continue
        if previo is None:
            print(f"Imagen nueva: {cuenta(despues)}.\n")
            print("\n".join(lista("Tiene", set(despues), despues)) + "\n")
            continue
        entran, salen = set(despues) - set(previo), set(previo) - set(despues)
        print(f"Antes `{corta(antes)}`: {cuenta(previo)}. Después: {cuenta(despues)}. Entran {len(entran)}, salen {len(salen)}.\n")
        print("\n".join(lista("Entran", entran, despues) + lista("Salen", salen, previo)) + "\n")
    return 1 if fallos else 0


if __name__ == "__main__":
    sys.exit(main())
