"""python3 -m unittest, desde esta carpeta. Datos inventados; necesita openssl con el proveedor legacy."""
import csv
import io
import os
import sqlite3
import tempfile
import unittest

import inventario as inv


def evento(tipo, bajada, fecha, titulo="", **datos):
    return {"eventType": tipo, "downloadId": bajada, "date": fecha, "sourceTitle": titulo, "data": datos}


TORRENT = "A" * 40


def leer(ruta):
    with open(ruta, encoding="utf-8") as f:
        return f.read()


class Procedencia(unittest.TestCase):
    def test_torrent_con_su_grabbed(self):
        h = [evento("grabbed", TORRENT, "1", "Peli.1080p", indexer="Tracker", downloadClientName="qBittorrent",
                    nzbInfoUrl="https://t.example/details?id=7&passkey=abc"),
             evento("downloadFolderImported", TORRENT, "2", fileId="5")]
        info = inv.procedencia(h, 5, {"mularr"})
        self.assertEqual((info["origen"], info["hash"]), ("torrent", TORRENT.lower()))
        self.assertEqual(info["pagina"], "https://t.example/details?id=7")

    def test_emule_no_da_hash(self):
        h = [evento("grabbed", TORRENT, "1", "Peli", downloadClientName="Mularr"),
             evento("downloadFolderImported", TORRENT, "2", fileId="5")]
        info = inv.procedencia(h, 5, {"mularr"})
        self.assertEqual((info["origen"], info["hash"]), ("emule", None))

    def test_no_hereda_la_version_anterior(self):
        h = [evento("grabbed", TORRENT, "1", "Vieja", downloadClientName="qBittorrent"),
             evento("downloadFolderImported", TORRENT, "2", fileId="4")]
        info = inv.procedencia(h, 5, {"mularr"})
        self.assertEqual((info["origen"], info["release"]), ("desconocido", "-"))


class Acumular(unittest.TestCase):
    def test_lo_que_falta_se_marca_y_no_se_borra(self):
        antes = {"1": {"titulo": "a"}, "2": {"titulo": "b"}}
        nuevo, altas, ausentes = inv.acumular(antes, {"1": {"titulo": "a"}, "3": {"titulo": "c"}}, "2026-01-02")
        self.assertEqual((altas, ausentes), (["3"], ["2"]))
        self.assertEqual(nuevo["2"]["ausente"], "2026-01-02")
        otra, _, ausentes = inv.acumular(nuevo, {"1": {"titulo": "a"}}, "2026-01-09")
        self.assertEqual(otra["2"]["ausente"], "2026-01-02")
        self.assertEqual(ausentes, ["3"])

    def test_al_reaparecer_no_pierde_lo_anotado(self):
        antes = {"1": {"fichero": "f", "bytes": 1, "release": "R", "ausente": "ayer"}}
        nuevo, altas, _ = inv.acumular(antes, {"1": {"fichero": "f", "bytes": 1, "release": "-"}}, "hoy")
        self.assertEqual((nuevo["1"]["release"], altas, "ausente" in nuevo["1"]), ("R", ["1"], False))

    def test_mismo_fichero_conserva_lo_anotado(self):
        antes = {"1": {"fichero": "f", "bytes": 1, "release": "R"}}
        nuevo, _, _ = inv.acumular(antes, {"1": {"fichero": "f", "bytes": 1, "release": "-"}}, "hoy")
        self.assertEqual(nuevo["1"]["release"], "R")


class Robustez(unittest.TestCase):
    def test_nombre_que_no_es_utf8_y_enlace_roto(self):
        with tempfile.TemporaryDirectory() as d:
            for carpeta in ("pc", "emulation/roms/gba"):
                os.makedirs(os.path.join(d, carpeta))
            open(os.path.join(os.fsencode(d), b"emulation/roms/gba/Pok\xe9mon.gba"), "wb").close()
            os.symlink("/no/existe.mkv", os.path.join(d, "pc", "roto.mkv"))
            self.assertEqual(list(inv.sin_gestionar(os.path.join(d, "pc"), set(), ["titulo"], None)), [])
            os.remove(os.path.join(d, "pc", "roto.mkv"))
            _, fallos = inv.ejecutar({"juegos": lambda: inv.juegos({"juegos_dir": d})},
                                     os.path.join(d, "out"), None, "hoy")
            self.assertEqual(fallos, [])

    def test_no_toca_permisos_de_una_carpeta_que_ya_existe(self):
        with tempfile.TemporaryDirectory() as d:
            os.chmod(d, 0o777)
            inv.crear_carpeta(d, (os.getuid(), os.getgid()))
            self.assertEqual(os.stat(d).st_mode & 0o777, 0o777)


class Ed2k(unittest.TestCase):
    def test_vectores(self):
        with tempfile.NamedTemporaryFile() as f:
            f.write(b"abc")
            f.flush()
            self.assertEqual(inv.ed2k(f.name), "a448017aaf21d8525fc10ae87aa6729d")

    def test_varios_bloques_y_multiplo_exacto(self):
        for largo in (inv.ED2K_BLOQUE, inv.ED2K_BLOQUE + 1):
            datos = bytes(largo)
            partes = [inv.md4(datos[:inv.ED2K_BLOQUE]), inv.md4(datos[inv.ED2K_BLOQUE:])]
            with tempfile.NamedTemporaryFile() as f:
                f.write(datos)
                f.flush()
                self.assertEqual(inv.ed2k(f.name), inv.md4(b"".join(partes)).hex())


class Ejecucion(unittest.TestCase):
    def test_csv_con_comas_y_comillas_se_lee_igual(self):
        entrada = {"plataforma": "pc", "juego": 'Uno, "Dos"', "GB": 1, "nota": ""}
        filas = list(csv.reader(io.StringIO(inv.tabla("juegos", {"pc/x": entrada}))))
        self.assertEqual(filas, [["plataforma", "juego", "GB", "nota", "ausente desde"],
                                 ["pc", 'Uno, "Dos"', "1", "-", ""]])

    def test_un_origen_caido_no_toca_su_fichero(self):
        def roto():
            raise RuntimeError("caído")

        entrada = {"plataforma": "pc", "juego": "X", "GB": 1, "nota": "-"}
        with tempfile.TemporaryDirectory() as d:
            resumen, fallos = inv.ejecutar({"juegos": lambda: {"pc/X": entrada}}, d, None, "2026-01-01")
            self.assertEqual(fallos, [])
            ruta = os.path.join(d, "juegos.csv")
            antes = leer(ruta)
            resumen, fallos = inv.ejecutar({"juegos": roto}, d, None, "2026-01-08")
            self.assertEqual((resumen, len(fallos)), ([], 1))
            self.assertEqual(leer(ruta), antes)

    def test_peliculas_y_sin_gestionar(self):
        with tempfile.TemporaryDirectory() as d:
            carpeta = os.path.join(d, "media/movies/P")
            os.makedirs(carpeta)
            for n in ("p.mkv", "suelta.mkv"):
                with open(os.path.join(carpeta, n), "wb") as f:
                    f.write(b"abc")
            datos = {"movie": [{"id": 1, "tmdbId": 9, "title": "P", "year": 2000, "hasFile": True,
                                "movieFile": {"id": 5, "path": "/data/media/movies/P/p.mkv", "size": 3}}],
                     "history/movie?movieId=1": []}
            cache = inv.CacheEd2k(os.path.join(d, "c.json"))
            e = inv.peliculas(datos.__getitem__, {"data_dir": d, "emule": {"mularr"}}, cache)
            self.assertIn("a448017aaf21d8525fc10ae87aa6729d", e["9"]["enlace"])
            self.assertEqual(e["f:P/suelta.mkv"]["origen"], "sin-gestionar")

    def test_calibre(self):
        with tempfile.TemporaryDirectory() as d:
            db = os.path.join(d, "metadata.db")
            con = sqlite3.connect(db)
            con.executescript("""
                create table books(id integer primary key, title text, uuid text);
                create table authors(id integer primary key, name text);
                create table books_authors_link(id integer primary key, book int, author int);
                create table data(book int, format text, uncompressed_size int);
                insert into books values(1,'T','u-1');
                insert into authors values(1,'Apellido| Nombre');
                insert into books_authors_link values(1,1,1);
                insert into data values(1,'EPUB',2000000);
            """)
            con.commit()
            con.close()
            self.assertEqual(inv.libros({"calibre_db": db})["u-1"],
                             {"autor": "Apellido, Nombre", "titulo": "T", "formatos": "EPUB", "MB": 2.0})


if __name__ == "__main__":
    unittest.main()
