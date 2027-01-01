import importlib.util
import tempfile
import unittest
import zipfile
from pathlib import Path

spec = importlib.util.spec_from_file_location("f", Path(__file__).with_name("fichas-lectura.py"))
f = importlib.util.module_from_spec(spec)
spec.loader.exec_module(f)


def libro(**cambios):
    base = {"id": 7, "titulo": "Walden", "lanzamiento": "1854-01-01", "portada": None,
            "autores": ["Henry David Thoreau"], "etiquetas": ["Ensayo"], "isbn": "", "progreso": 10,
            "leido": False, "fin": "", "sinopsis": "Vida en el bosque.", "editorial": "Nórdica", "paginas": None, "estimadas": 12, "marcas": [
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

    def test_sinopsis_y_mis_notas_arriba(self):
        f.generar(self.vault, [libro()])
        texto = self.ruta.read_text()
        self.assertLess(texto.index("## Mis notas"), texto.index("## Sinopsis"))
        self.assertLess(texto.index("## Sinopsis"), texto.index("## Subrayados y notas"))
        self.assertIn('descripcion: "Vida en el bosque."', texto)
        self.assertIn('editorial: "Nórdica"', texto)

    def test_paginas_del_epub(self):
        epub = self.vault / "l.epub"
        with zipfile.ZipFile(epub, "w") as z:
            z.writestr("META-INF/container.xml", '<container xmlns="urn:x"><rootfiles><rootfile full-path="O/c.opf"/></rootfiles></container>')
            z.writestr("O/c.opf", '<package xmlns="urn:y"><manifest><item id="a" href="t%201.xhtml"/></manifest><spine><itemref idref="a"/></spine></package>')
            z.writestr("O/t 1.xhtml", "<html><head><title>no cuenta</title></head><body><p>" + "a" * 3600 + "</p></body></html>")
        self.assertEqual(f.paginas_estimadas(epub), 2)
        self.assertIsNone(f.paginas_estimadas(self.vault / "no.epub"))

    def test_no_pisa_las_paginas_escritas(self):
        f.generar(self.vault, [libro()])
        self.assertIn("paginas: 12", self.ruta.read_text())
        self.assertIn("paginas-estimadas: true", self.ruta.read_text())
        self.ruta.write_text(self.ruta.read_text().replace("paginas: 12", "paginas: 300"))
        f.generar(self.vault, [libro(estimadas=13, progreso=50)])
        self.assertIn("paginas: 300", self.ruta.read_text())
        self.assertIn("paginas-leidas: 150", self.ruta.read_text())

    def test_paginas_de_cwa_y_libro_terminado(self):
        f.generar(self.vault, [libro(paginas=200, leido=True)])
        texto = self.ruta.read_text()
        self.assertIn("paginas: 200", texto)
        self.assertNotIn("paginas-estimadas", texto)
        self.assertIn("paginas-leidas: 200", texto)

    def test_html_de_la_sinopsis(self):
        self.assertEqual(f.texto_plano("<div><p>Uno &amp; dos</p><p># tres</p></div>"), "Uno & dos\n\ntres")

    def test_respeta_lo_del_usuario(self):
        f.generar(self.vault, [libro()])
        self.ruta.write_text(self.ruta.read_text().replace("## Mis notas", "## Mis notas\nApunte mio"))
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
