"""python3 -m unittest, desde esta carpeta. Datos inventados; no necesita Calibre."""
import json
import unittest
from pathlib import Path

import dentro

VOCABULARIO = json.loads((Path(__file__).parent / "vocabulario.json").read_text(encoding="utf-8"))
BIBLIOTECA = [
    (("Autora Uno",), ("Novela", "Western", "Siglo XX")),
    (("Autora Uno",), ("Novela", "Western", "Aventuras", "Siglo XIX")),
    (("Autor Dos",), ("Novela", "Terror")),
    (("Anónimo",), ("Poesía", "Epopeya")),
    (("Anónimo",), ("Poesía", "Epopeya")),
]


def clasificar(etiquetas=(), autores=("Nadie",), anno=None):
    return dentro.clasificar(list(etiquetas), list(autores), BIBLIOTECA, anno, VOCABULARIO)


class Clasificar(unittest.TestCase):
    def test_traduce_y_conserva_las_del_fichero(self):
        r = clasificar(["Fiction", "Westerns", "Mi etiqueta"])
        self.assertEqual(r, ["Fiction", "Westerns", "Mi etiqueta", "Novela", "Western"])

    def test_hereda_con_dos_libros_y_marca_la_forma_heredada(self):
        r = clasificar(autores=["Autora Uno"])
        self.assertEqual(r, ["Novela", "Western", "Por revisar"])

    def test_la_forma_del_fichero_manda_sobre_la_heredada(self):
        r = clasificar(["Ensayo"], ["Autora Uno"])
        self.assertEqual(r, ["Ensayo", "Western"])

    def test_no_hereda_con_un_solo_libro_ni_de_autor_generico(self):
        self.assertEqual(clasificar(autores=["Autor Dos"]), ["Por revisar"])
        self.assertEqual(clasificar(autores=["Anónimo"]), ["Por revisar"])

    def test_forma_sin_nada_descriptivo_queda_por_revisar(self):
        self.assertEqual(clasificar(["Novela"], anno=1960), ["Novela", "Siglo XX", "Por revisar"])

    def test_no_duplica_el_siglo(self):
        r = clasificar(["Novela", "Terror", "Siglo XIX"], anno=1960)
        self.assertEqual(r, ["Novela", "Terror", "Siglo XIX"])


class Creditos(unittest.TestCase):
    def test_siglo(self):
        self.assertEqual([dentro.siglo(a) for a in (1500, 1501, 1999, 2000, 2001)],
                         ["Siglo XV", "Siglo XVI", "Siglo XX", "Siglo XX", "Siglo XXI"])

    def test_anno_original(self):
        self.assertEqual(dentro.anno_original(["<p><b>Título original</b>: <i>Made up</i></p><p>Alguien, 1958</p>"]), 1958)
        self.assertIsNone(dentro.anno_original(["<p>Publicado en 1958</p>"]))


if __name__ == "__main__":
    unittest.main()
