import importlib.util
import tempfile
import unittest
from pathlib import Path

spec = importlib.util.spec_from_file_location("f", Path(__file__).with_name("fichas-lectura.py"))
f = importlib.util.module_from_spec(spec)
spec.loader.exec_module(f)


def libro(**cambios):
    base = {"id": 7, "titulo": "Walden", "lanzamiento": "1854-01-01", "portada": None,
            "autores": ["Henry David Thoreau"], "etiquetas": ["Ensayo"], "isbn": "", "progreso": 10,
            "leido": False, "fin": "", "marcas": [
                {"texto": "segundo", "nota": None, "xpointer": "/body/DocFragment[3]/p[1]/text().0", "creado": ""},
                {"texto": "primero", "nota": "mi nota", "xpointer": "/body/DocFragment[2]/p[9]/text().0", "creado": ""}]}
    return {**base, **cambios}


class Fichas(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.vault = Path(tmp.name)
        (self.vault / f.FICHAS).mkdir(parents=True)
        self.ruta = self.vault / f.FICHAS / "Walden - Henry David Thoreau.md"

    def test_crea_en_orden_y_no_repite(self):
        self.assertEqual(len(f.generar(self.vault, [libro()])), 1)
        texto = self.ruta.read_text()
        self.assertLess(texto.index("primero"), texto.index("segundo"))
        self.assertIn("**Nota:** mi nota", texto)
        self.assertIn("seguimiento: en-curso", texto)
        self.assertEqual(f.generar(self.vault, [libro()]), [])

    def test_respeta_lo_del_usuario(self):
        f.generar(self.vault, [libro()])
        self.ruta.write_text(self.ruta.read_text() + "Apunte mio\n")
        f.generar(self.vault, [libro(marcas=[], leido=True, fin="2027-01-01")])
        texto = self.ruta.read_text()
        self.assertIn("Apunte mio", texto)
        self.assertNotIn("primero", texto)
        self.assertIn("seguimiento: completado", texto)
        self.assertIn("fecha-fin: 2027-01-01", texto)

    def test_reutiliza_una_ficha_existente_con_crlf(self):
        ficha = '---\r\ncategoria:\r\n  - "[[Libros]]"\r\nautor: Henry David Thoreau\r\nseguimiento: pendiente\r\n---\r\n\r\n# Walden\r\n'
        self.ruta.write_bytes(ficha.encode())
        f.generar(self.vault, [libro()])
        datos = self.ruta.read_bytes()
        self.assertIn(b"cwa_id: 7\r\n", datos)
        self.assertNotIn(b"\n", datos.replace(b"\r\n", b""))
        self.assertEqual(len(list((self.vault / f.FICHAS).glob("*.md"))), 1)

    def test_marcas_rotas_no_se_tocan(self):
        f.generar(self.vault, [libro()])
        roto = self.ruta.read_text().replace(f.FIN, "")
        self.ruta.write_text(roto)
        self.assertEqual(f.generar(self.vault, [libro(marcas=[])]), [])
        self.assertEqual(self.ruta.read_text(), roto)


if __name__ == "__main__":
    unittest.main()
