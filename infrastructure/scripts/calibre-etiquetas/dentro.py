"""Clasifica y etiqueta los libros nuevos. Corre DENTRO del contenedor, con `calibre-debug -e`.

Lee y escribe seguido con la API de Calibre, para no pisar cambios hechos entre medias.
Las funciones de arriba no dependen de Calibre y se prueban en el host.
"""
import html
import json
import re
import sqlite3
import sys
import zipfile
from collections import Counter

ROMANOS = ((10, "X"), (9, "IX"), (5, "V"), (4, "IV"), (1, "I"))
REVISAR = "Por revisar"


def siglo(anno):
    n, r = (anno - 1) // 100 + 1, ""
    for valor, letra in ROMANOS:
        while n >= valor:
            r, n = r + letra, n - valor
    return "Siglo " + r


def anno_original(textos):
    """Año de la línea «Título original» de los créditos; None si no está."""
    for bruto in textos:
        plano = " ".join(html.unescape(re.sub(r"<[^>]+>", " ", bruto)).split())
        linea = re.search(r"T[ií]tulo original ?: ?(.{0,140})", plano)
        if linea:
            anno = re.search(r"\b(1[0-9]{3}|20[0-9]{2})\b", linea[1])
            if anno:
                return int(anno[1])
    return None


def clasificar(etiquetas, autores, biblioteca, anno, vocabulario):
    """Devuelve las etiquetas finales: las que ya tenía más las deducidas.

    `biblioteca` es la lista de (autores, etiquetas) de los libros ya procesados.
    """
    formas = vocabulario["formas"]
    traduce = vocabulario["traduce"]
    nuevas = []
    for e in etiquetas:
        nuevas += traduce.get(e.strip().lower(), [])
    propias = set(etiquetas) | set(nuevas)

    heredadas = set()
    for autor in autores:
        if autor.strip().lower() in vocabulario["autores_genericos"]:
            continue
        suyos = [set(t) for a, t in biblioteca if autor in a and REVISAR not in t]
        if len(suyos) < 2:
            continue
        heredadas |= {t for t in set.intersection(*suyos) if not t.startswith("Siglo ") and t != "Antigüedad"}
    # Una forma que ya trae el libro manda sobre la heredada.
    if propias & set(formas):
        heredadas -= set(formas)
    nuevas += sorted(heredadas - propias, key=lambda t: (t not in formas, t))

    if anno and not any(t.startswith("Siglo ") for t in propias):
        nuevas.append(siglo(anno))

    finales = list(dict.fromkeys(list(etiquetas) + nuevas))
    hay_forma = set(finales) & set(formas)
    # Dudoso: sin forma, con la forma heredada del autor o sin nada que diga de qué trata.
    descriptivas = [t for t in finales if t not in formas and not t.startswith("Siglo ")]
    if not hay_forma or heredadas & set(formas) or not descriptivas:
        finales = list(dict.fromkeys(finales + [REVISAR]))
    return finales


def creditos(ruta):
    with zipfile.ZipFile(ruta) as z:
        paginas = [n for n in z.namelist() if re.search(r"\.x?html?$", n)]
        for n in paginas[:8] + paginas[-4:]:
            yield z.read(n).decode("utf-8", "ignore")


def main(carpeta, biblioteca_dir, modo):
    from calibre.library import db  # solo existe dentro del contenedor

    with open(f"{carpeta}/vocabulario.json", encoding="utf-8") as f:
        vocabulario = json.load(f)
    with open(f"{carpeta}/estado.json", encoding="utf-8") as f:
        procesados = set(json.load(f))
    api = db(biblioteca_dir).new_api
    uuid = {i: api.field_for("uuid", i) for i in api.all_book_ids()}

    if modo == "sembrar":
        salida = {"procesados": sorted(uuid.values()), "cambios": []}
    else:
        hechos = [(api.field_for("authors", i), api.field_for("tags", i)) for i, u in uuid.items() if u in procesados]
        cambios = []
        for i, u in sorted(uuid.items()):
            if u in procesados:
                continue
            anno = None
            ruta = api.format_abspath(i, "EPUB")
            if ruta:
                try:
                    anno = anno_original(creditos(ruta))
                except (OSError, zipfile.BadZipFile, KeyError) as e:
                    print(f"{i}: no se leen los créditos ({e})", file=sys.stderr)
            antes = list(api.field_for("tags", i))
            serie = api.field_for("series", i)
            coleccion = bool(serie) and serie.lower() in vocabulario["colecciones"]
            cambios.append({
                "id": i,
                "uuid": u,
                "titulo": api.field_for("title", i),
                "antes": antes,
                "ahora": clasificar(antes, api.field_for("authors", i), hechos, anno, vocabulario),
                "serie_quitada": [serie, api.field_for("series_index", i)] if coleccion else None,
            })
        if modo == "aplicar" and cambios:
            origen = sqlite3.connect(f"file:{biblioteca_dir}/metadata.db?mode=ro", uri=True)
            copia = sqlite3.connect(f"{carpeta}/copia.db")
            origen.backup(copia)
            copia.close()
            api.set_field("tags", {c["id"]: c["ahora"] for c in cambios})
            api.set_field("series", {c["id"]: None for c in cambios if c["serie_quitada"]})
        # Los que ya no están en la biblioteca salen del estado.
        vigentes = (procesados & set(uuid.values())) | {c["uuid"] for c in cambios}
        salida = {"procesados": sorted(vigentes), "cambios": cambios}

    with open(f"{carpeta}/salida.json", "w", encoding="utf-8") as f:
        json.dump(salida, f, ensure_ascii=False)


if __name__ == "__main__":
    main(*sys.argv[1:4])
