#!/usr/bin/env python3
"""Fichas de lectura del vault desde Calibre-Web Automated 5: una por libro empezado, con subrayados y notas.

Uso (en el NAS):  fichas-lectura.py [--vault CLON] [--publicar] [--dry-run]

- Lee app.db y metadata.db en solo lectura.
- Un libro está empezado si tiene progreso, estado «leyendo» o «leído», o algún subrayado.
- En una ficha solo escribe el bloque entre las marcas `cwa:inicio` y `cwa:fin`, y en la cabecera
  `cwa_id`, `progreso`, `seguimiento`, `fecha-fin`, `paginas-leidas` y `minutos-leidos`. El resto (incluido «Mis notas») es del usuario.
- --publicar: para el cron. Trabaja sobre origin/main en un clon propio, que se descarta en cada
  pasada, sube el resultado a main y avisa a ntfy si falla.
"""
import argparse
import html
import json
import re
import os
import sqlite3
import subprocess
import sys
import unicodedata
import urllib.parse
import urllib.request
import zipfile
from xml.etree import ElementTree
from datetime import date
from pathlib import Path

ESTADO = Path("/mnt/vault/secrets/fichas-lectura")   # clave, known_hosts y clon; solo root
APP_DB = "/mnt/vault/apps/calibre-web-automated/data/app.db"
BIBLIOTECA = "/mnt/tank/media/ebooks"
ENV_NTFY = "/mnt/vault/secrets/infra-config-backup.env"
USUARIO_CWA = 1
FICHAS = Path("120 Ocio/Lectura")
ADJUNTOS = Path("990 Meta/Assets/120 Ocio/Lectura")
CARACTERES_POR_PAGINA = 1800   # la página editorial habitual
INICIO = "%% cwa:inicio (lo reescribe fichas-lectura: no escribir aquí dentro) %%"
FIN = "%% cwa:fin %%"

def abrir(ruta):
    c = sqlite3.connect(f"file:{ruta}?mode=ro", uri=True, timeout=30)
    c.row_factory = sqlite3.Row
    return c


def texto_plano(crudo):
    """La sinopsis de Calibre viene en HTML."""
    texto = re.sub(r"(?i)<\s*(br|/p|/div|/li)\b[^>]*>", "\n", crudo or "")
    texto = html.unescape(re.sub(r"<[^>]+>", "", texto)).replace("%%", "% %")
    parrafos = (" ".join(linea.split()) for linea in texto.splitlines())
    return "\n\n".join(p.lstrip("# ") for p in parrafos if p)


def paginas_estimadas(epub):
    """Páginas a partir de los caracteres del texto, en el orden de lectura. None si no se puede leer."""
    try:
        with zipfile.ZipFile(epub) as z:
            raiz = ElementTree.fromstring(z.read("META-INF/container.xml"))
            opf = next(e for e in raiz.iter() if e.tag.endswith("}rootfile")).get("full-path")
            paquete = ElementTree.fromstring(z.read(opf))
            ficheros = {e.get("id"): e.get("href") for e in paquete.iter() if e.tag.endswith("}item")}
            total = 0
            for ref in paquete.iter():
                if ref.tag.endswith("}itemref"):
                    href = urllib.parse.unquote(ficheros[ref.get("idref")])
                    crudo = z.read(os.path.normpath(os.path.join(os.path.dirname(opf), href))).decode("utf-8", "ignore")
                    cuerpo = re.sub(r"(?is)<head\b.*?</head>|<(script|style)\b.*?</\1>|<[^>]+>", " ", crudo)
                    total += len(" ".join(html.unescape(cuerpo).split()))
    except (OSError, KeyError, StopIteration, zipfile.BadZipFile, ElementTree.ParseError):
        return None
    return round(total / CARACTERES_POR_PAGINA) or None


def leer_cwa(app_db=APP_DB, biblioteca=BIBLIOTECA, usuario=USUARIO_CWA):
    app = abrir(app_db)
    lib = abrir(os.path.join(biblioteca, "metadata.db"))
    estado = {r["book_id"]: r for r in app.execute("select * from book_read_link where user_id=?", (usuario,))}
    progreso = {r[0]: r[1] for r in app.execute(
        "select s.book_id, b.progress_percent from kobo_reading_state s "
        "join kobo_bookmark b on b.kobo_reading_state_id=s.id where s.user_id=?", (usuario,))}
    minutos = {r[0]: round(r[1] / 60) for r in app.execute(
        "select book_id, sum(seconds) from reading_session where user_id=? and book_id is not null group by 1",
        (usuario,))}
    marcas = {}
    for r in app.execute(
            "select book_id, text as texto, note as nota, pos0 as xpointer, cfi, created as creado "
            "from reader_annotation where user_id=? and kind='highlight' and not coalesce(deleted,0) "
            "and (coalesce(text,'')!='' or coalesce(note,'')!='')", (usuario,)):
        marca = dict(r)
        marcas.setdefault(marca.pop("book_id"), []).append(marca)
    ids = set(marcas) | {b for b, p in progreso.items() if p} \
        | {b for b, r in estado.items() if r["read_status"] in (1, 2)}
    libros = []
    for i in sorted(ids):
        b = lib.execute("select * from books where id=?", (i,)).fetchone()
        if not b:
            continue

        def columna(consulta):
            return [r[0] for r in lib.execute(consulta, (i,))]

        portada = None
        ruta = os.path.join(biblioteca, b["path"], "cover.jpg")
        # TrueNAS no trae con qué recomprimir: una portada grande se omite (el vault no usa LFS).
        if b["has_cover"] and os.path.isfile(ruta) and os.path.getsize(ruta) < 1_000_000:
            portada = Path(ruta).read_bytes()
        e = estado.get(i)
        epub = lib.execute("select name from data where book=? and format='EPUB'", (i,)).fetchone()
        editorial = (columna("select p.name from books_publishers_link l join publishers p on p.id=l.publisher "
                             "where l.book=?") or [""])[0]
        libros.append({
            "id": i, "titulo": b["title"], "lanzamiento": str(b["pubdate"])[:10], "portada": portada,
            "autores": columna("select a.name from books_authors_link l join authors a on a.id=l.author "
                               "where l.book=? order by l.id"),
            "etiquetas": columna("select t.name from books_tags_link l join tags t on t.id=l.tag "
                                 "where l.book=? order by t.name"),
            "isbn": (columna("select val from identifiers where book=? and type='isbn'") or [""])[0],
            "progreso": round(progreso.get(i) or 0),
            "leido": bool(e and e["read_status"] == 1),
            "fin": str(e["read_finished_at"] or "")[:10] if e else "",
            "marcas": marcas.get(i, []),
            "minutos": minutos.get(i, 0),
            "paginas": (columna("select pages from books_pages_link where book=? and pages>0") or [None])[0],
            "estimadas": paginas_estimadas(os.path.join(biblioteca, b["path"], epub[0] + ".epub")) if epub else None,
            "sinopsis": texto_plano((columna("select text from comments where book=?") or [""])[0]),
            # ePubLibre no es la editorial del libro, sino quien hizo el fichero.
            "editorial": "" if editorial == "ePubLibre" else editorial,
        })
    return libros


def normal(texto):
    plano = unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode().lower()
    return " ".join(re.findall(r"\w+", plano))


def nombre_ficha(libro):
    autor = libro["autores"][0] if libro["autores"] else "Desconocido"
    nombre = re.sub(r'[\\/:*?"<>|#^\[\]]+', " ", f"{libro['titulo']} - {autor}")
    return " ".join(nombre.split())[:120].rstrip(" .")


def posicion(marca):
    """Orden dentro del libro, a partir del xpointer de KOReader o del CFI del lector web."""
    if marca.get("xpointer"):
        return [0] + [int(n) for n in re.findall(r"\d+", marca["xpointer"])]
    cfi = re.findall(r"\d+", (marca.get("cfi") or "").split(",")[0])
    if len(cfi) > 1:
        return [0, int(cfi[1]) // 2] + [int(n) for n in cfi[2:]]
    return [1]


def citar(texto):
    texto = texto.replace("%%", "% %")
    return "\n".join(f"> {linea.strip()}".rstrip() for linea in texto.strip().splitlines())


def bloque(libro):
    partes = []
    for marca in sorted(libro["marcas"], key=lambda m: (posicion(m), m.get("creado") or "")):
        trozos = []
        if (marca.get("texto") or "").strip():
            trozos.append(citar(marca["texto"]))
        if (marca.get("nota") or "").strip():
            trozos.append("**Nota:** " + marca["nota"].strip().replace("%%", "% %"))
        if trozos:
            partes.append("\n\n".join(trozos))
    cuerpo = "\n\n".join(partes) or "*Aún no hay subrayados.*"
    return f"{INICIO}\n\n{cuerpo}\n\n{FIN}"


def separar(texto):
    m = re.match(r"^---\n(.*?)\n---\n?(.*)$", texto, re.DOTALL)
    return (m.group(1).split("\n"), m.group(2)) if m else (None, texto)


def valor(cabecera, clave):
    for linea in cabecera:
        if linea.startswith(clave + ":"):
            return linea.partition(":")[2].strip().strip('"')
    return None


def poner(cabecera, clave, nuevo):
    for i, linea in enumerate(cabecera):
        if linea.startswith(clave + ":"):
            cabecera[i] = f"{clave}: {nuevo}"
            return
    cabecera.append(f"{clave}: {nuevo}")


def buscar_ficha(carpeta, libro):
    """Por `cwa_id`; si ninguna lo tiene, por título y apellido del autor."""
    candidatas = []
    titulo = normal(libro["titulo"])
    apellidos = set(normal(libro["autores"][0]).split()) if libro["autores"] else set()
    for ruta in sorted(carpeta.glob("*.md")):
        cabecera, _ = separar(ruta.read_text(encoding="utf-8").replace("\r\n", "\n"))
        if cabecera is None or "[[Libros]]" not in "\n".join(cabecera):
            continue
        marcado = valor(cabecera, "cwa_id")
        if marcado == str(libro["id"]):
            return ruta
        nombre, _, autor = ruta.stem.rpartition(" - ")
        if not marcado and normal(nombre or ruta.stem) == titulo \
                and apellidos & set(normal(valor(cabecera, "autor") or autor).split()):
            candidatas.append(ruta)
    return candidatas[0] if candidatas else None


def guardar_portada(vault, nombre, datos):
    destino = vault / ADJUNTOS / nombre / f"IMG-{nombre}-{date.today():%Y%m%d}.jpg"
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_bytes(datos)
    return destino.name


def ficha_nueva(libro, nombre, portada):
    autor = ", ".join(libro["autores"]) or "Desconocido"
    genero = ", ".join(e for e in libro["etiquetas"] if e != "Por revisar") or "Sin clasificar"
    lanzamiento = libro["lanzamiento"] if libro["lanzamiento"][:4] > "0101" else ""
    hoy = f"{date.today():%Y-%m-%d}"
    q = json.dumps  # cadena YAML entre comillas
    return f"""---
categoria:
  - "[[Libros]]"
area:
  - "[[Lectura]]"
descripcion: {q(f"Ficha de lectura de «{libro['titulo']}», de {autor}, con sus subrayados y notas.", ensure_ascii=False)}
estado: activo
autor: {q(autor, ensure_ascii=False)}
genero: {q(genero, ensure_ascii=False)}
saga:
volumen:
lista:
editorial: {q(libro["editorial"], ensure_ascii=False) if libro["editorial"] else ""}
paginas:
isbn: {q(libro["isbn"]) if libro["isbn"] else ""}
lanzamiento: {lanzamiento}
seguimiento: en-curso
valoracion:
fecha-fin:
portada: {q(f"[[{portada}]]", ensure_ascii=False) if portada else ""}
pdf:
tags: []
cwa_id: {libro["id"]}
created: {hoy}
modified: {hoy}
---

# {libro["titulo"]}

## Mis notas


## Subrayados y notas

{INICIO}
{FIN}
"""


def completar(cabecera, cuerpo, libro):
    """Rellena lo que falte con los datos de CWA, sin pisar lo que ya haya."""
    # Las de Calibre mandan sobre una estimación nuestra, no sobre lo que hayas escrito.
    if libro["paginas"] and (not valor(cabecera, "paginas") or valor(cabecera, "paginas-estimadas") == "true"):
        poner(cabecera, "paginas", libro["paginas"])
        cabecera[:] = [linea for linea in cabecera if not linea.startswith("paginas-estimadas:")]
    elif not valor(cabecera, "paginas"):
        if libro["estimadas"]:
            poner(cabecera, "paginas", libro["estimadas"])
            poner(cabecera, "paginas-estimadas", "true")
    if libro["editorial"] and not valor(cabecera, "editorial"):
        poner(cabecera, "editorial", json.dumps(libro["editorial"], ensure_ascii=False))
    if not libro["sinopsis"]:
        return cuerpo
    if (valor(cabecera, "descripcion") or "").startswith("Ficha de lectura de «"):
        poner(cabecera, "descripcion", json.dumps(" ".join(libro["sinopsis"].split()), ensure_ascii=False))
    if re.search(r"(?m)^## Sinopsis", cuerpo):
        return cuerpo
    seccion = f"## Sinopsis\n\n{libro['sinopsis']}\n\n"
    m = re.search(r"(?m)^## Subrayados y notas", cuerpo)
    if m:
        return cuerpo[:m.start()] + seccion + cuerpo[m.start():]
    return cuerpo.rstrip("\n") + "\n\n" + seccion


def actualizar(texto, libro):
    cabecera, cuerpo = separar(texto)
    cuerpo = completar(cabecera, cuerpo, libro)
    poner(cabecera, "cwa_id", libro["id"])
    porcentaje = 100 if libro["leido"] else libro["progreso"]
    if porcentaje:
        poner(cabecera, "progreso", porcentaje)
    if libro["minutos"]:
        poner(cabecera, "minutos-leidos", libro["minutos"])
    seguimiento = valor(cabecera, "seguimiento")
    if libro["leido"] and seguimiento != "abandonado":
        poner(cabecera, "seguimiento", "completado")
        if libro["fin"] and not valor(cabecera, "fecha-fin"):
            poner(cabecera, "fecha-fin", libro["fin"])
    elif seguimiento in (None, "", "pendiente"):
        poner(cabecera, "seguimiento", "en-curso")

    # Leídas: las de la ficha (también si las has corregido) por el porcentaje de CWA.
    total = (valor(cabecera, "paginas") or "").strip()
    if total.isdecimal() and porcentaje:
        poner(cabecera, "paginas-leidas", round(int(total) * porcentaje / 100))

    inicios, fines = cuerpo.count("%% cwa:inicio"), cuerpo.count(FIN)
    if inicios == 1 and fines == 1 and cuerpo.index("%% cwa:inicio") < cuerpo.index(FIN):
        antes = cuerpo[:cuerpo.index("%% cwa:inicio")]
        despues = cuerpo[cuerpo.index(FIN) + len(FIN):]
        cuerpo = antes + bloque(libro) + despues
    elif not inicios and not fines:
        cuerpo = cuerpo.rstrip("\n") + f"\n\n## Subrayados y notas\n\n{bloque(libro)}\n"
        if "\n## Mis notas" not in cuerpo:
            cuerpo += "\n## Mis notas\n\n"
    else:
        raise ValueError("marcas cwa:inicio y cwa:fin incompletas o repetidas")
    return "---\n" + "\n".join(cabecera) + "\n---\n" + cuerpo


def generar(vault, libros, dry_run=False):
    carpeta = vault / FICHAS
    cambiadas = []
    for libro in libros:
        ruta = buscar_ficha(carpeta, libro)
        if ruta:
            crudo = ruta.read_bytes().decode("utf-8")
            antes = crudo.replace("\r\n", "\n")
        else:
            nombre = nombre_ficha(libro)
            ruta = carpeta / f"{nombre}.md"
            if ruta.exists():
                print(f"AVISO {ruta.name}: existe y no parece este libro; se salta", file=sys.stderr)
                continue
            portada = guardar_portada(vault, nombre, libro["portada"]) if libro["portada"] and not dry_run else None
            crudo = antes = ""
        try:
            despues = actualizar(antes or ficha_nueva(libro, ruta.stem, portada), libro)
        except ValueError as error:
            print(f"AVISO {ruta.name}: {error}; no se toca", file=sys.stderr)
            continue
        if despues == antes:
            continue
        print(("actualizada " if antes else "creada ") + ruta.name)
        if not dry_run:
            if "\r\n" in crudo:
                despues = despues.replace("\n", "\r\n")
            ruta.write_bytes(despues.encode("utf-8"))
        cambiadas.append(ruta)
    return cambiadas


def git(vault, *args, comprobar=True):
    # Como root: sin hooks y sin enlaces simbólicos, para que nada del vault se ejecute ni saque escrituras del clon.
    ssh = (f"ssh -i {ESTADO}/clave -o IdentitiesOnly=yes -o BatchMode=yes -o ConnectTimeout=15 "
           f"-o UserKnownHostsFile={ESTADO}/known_hosts")
    orden = ["git", "-C", str(vault), "-c", "core.hooksPath=/dev/null", "-c", "core.symlinks=false", *args]
    return subprocess.run(orden, check=comprobar, capture_output=True, text=True, timeout=300,
                          env={**os.environ, "GIT_SSH_COMMAND": ssh})


def avisar(mensaje):
    datos = dict(linea.split("=", 1) for linea in Path(ENV_NTFY).read_text().splitlines()
                 if linea.startswith(("NTFY_URL=", "NTFY_TOPIC=")))
    url = datos["NTFY_URL"].strip("\"'") + "/" + datos["NTFY_TOPIC"].strip("\"'")
    peticion = urllib.request.Request(url, data=mensaje[-500:].encode(), headers={
        "Title": "fichas-lectura: las fichas del vault no se actualizan", "Priority": "3", "Tags": "warning"})
    urllib.request.urlopen(peticion, timeout=10).close()


def publicar(vault, libros):
    if git(vault, "config", "--get", "vault.role", comprobar=False).stdout.strip() != "lectura":
        raise SystemExit("--publicar solo funciona en su clon propio (git config vault.role lectura)")
    for _ in range(3):
        git(vault, "fetch", "-q", "origin", "main")
        git(vault, "checkout", "-q", "-f", "--detach", "origin/main")
        git(vault, "clean", "-qfd")
        if not generar(vault, libros):
            return
        git(vault, "add", "--", str(FICHAS), *([str(ADJUNTOS)] if (vault / ADJUNTOS).exists() else []))
        git(vault, "commit", "-qm", "lectura: actualiza las fichas desde Calibre-Web")
        if git(vault, "push", "-q", "origin", "HEAD:main", comprobar=False).returncode == 0:
            return
    raise SystemExit("No se pudo subir a main tras tres intentos")


def main():
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--vault", type=Path, default=ESTADO / "repo")
    p.add_argument("--publicar", action="store_true")
    p.add_argument("--dry-run", action="store_true")
    a = p.parse_args()
    try:
        libros = leer_cwa()
        if a.publicar:
            publicar(a.vault, libros)
        else:
            generar(a.vault, libros, a.dry_run)
    except (Exception, SystemExit) as error:
        if a.publicar:
            detalle = getattr(error, "stderr", None) or str(error)
            avisar(detalle)
        raise


if __name__ == "__main__":
    main()
