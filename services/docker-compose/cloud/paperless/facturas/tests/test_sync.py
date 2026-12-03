import os, sys, tempfile, unittest
from pathlib import Path
from unittest import mock
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
try:
    import fcntl  # noqa: F401
except ImportError:  # Windows: solo para poder ejecutar las pruebas
    import types
    sys.modules['fcntl'] = types.SimpleNamespace(flock=lambda *a: None, LOCK_EX=2, LOCK_NB=4)
import sync
from test_extractor import AGUA, SINTETICA

CORRESPONSALES = {"Iberdrola": 99, "Octopus": 98, "Canal de Isabel II": 97, "Digi": 96, "NESS": 95}


class Falsa:
    """API de Paperless-ngx en memoria."""
    def __init__(self, docs):
        self.docs, self.parches, self.dry = {d["id"]: d for d in docs}, [], False
        self.ids = {}

    def por_nombre(self, recurso, nombre, crear=None):
        if recurso == "correspondents":
            return CORRESPONSALES[nombre]
        return self.ids.setdefault((recurso, nombre), len(self.ids) + 1)

    def paginas(self, ruta):
        corr = int(ruta.split("correspondent__id=")[1].split("&")[0])
        yield from [d for d in self.docs.values() if d["correspondent"] == corr]

    def pedir(self, metodo, ruta, cuerpo=None):
        if metodo == "PATCH":
            self.parches.append(cuerpo)
            d = self.docs[int(ruta.strip("/").split("/")[-1])]
            d["tags"], d["custom_fields"] = cuerpo["tags"], cuerpo["custom_fields"]
        return {}


def doc(i, texto, corr=99):
    return {"id": i, "correspondent": corr, "content": texto, "tags": [], "custom_fields": [], "added": "2026-12-01T10:00:00Z"}


class T(unittest.TestCase):
    def ejecutar(self, docs, *args):
        api = Falsa(docs)
        d = tempfile.mkdtemp()
        tok = Path(d, "token"); tok.write_text("x")
        env = {"PAPERLESS_URL": "http://x", "PAPERLESS_TOKEN_FILE": str(tok), "LOCK_FILE": str(Path(d, "l")),
               "BACKUP_DIR": str(Path(d, "copias"))}
        with mock.patch.dict(os.environ, env), mock.patch.object(sync, "Api", lambda *a: api), \
                mock.patch.object(sync, "aviso") as av, mock.patch.object(sys, "argv", ["sync", *args]), \
                mock.patch("fcntl.flock"):
            codigo = sync.main()
        return api, av, codigo, d

    def test_reconocida_y_idempotente(self):
        api, av, codigo, d = self.ejecutar([doc(1, SINTETICA)])
        self.assertEqual(codigo, 0)
        self.assertEqual(len(api.parches), 1)
        self.assertEqual(len(os.listdir(Path(d, "copias"))), 1)
        av.assert_not_called()
        # Segunda pasada con la misma versión: no escribe nada
        api2 = Falsa(list(api.docs.values()))
        api2.ids = api.ids
        with mock.patch.dict(os.environ, {"PAPERLESS_URL": "http://x", "PAPERLESS_TOKEN_FILE": str(Path(d, "token")),
                                          "LOCK_FILE": str(Path(d, "l"))}), \
                mock.patch.object(sync, "Api", lambda *a: api2), mock.patch.object(sys, "argv", ["sync"]), \
                mock.patch("fcntl.flock"), mock.patch.object(sync, "aviso"):
            sync.main()
        self.assertEqual(api2.parches, [])

    def test_no_reconocida_avisa_una_vez_sin_datos(self):
        api, av, codigo, _ = self.ejecutar([doc(2, "texto corto")])
        self.assertEqual(len(api.parches), 1)
        av.assert_called_once()
        self.assertNotIn("texto corto", av.call_args[0][0])
        self.assertIn("E01", av.call_args[0][0])

    def test_reprocesa_no_reconocidas_y_sobrevive_a_errores(self):
        api, _, _, _ = self.ejecutar([doc(4, "texto corto")])
        d4 = api.docs[4]
        n = len(api.parches)
        sync.extractor.VERSION  # misma versión: sin flag no se reintenta
        api2 = Falsa([d4]); api2.ids = api.ids
        env = {"PAPERLESS_URL": "http://x", "PAPERLESS_TOKEN_FILE": __file__, "LOCK_FILE": __file__ + ".l"}
        with mock.patch.dict(os.environ, env), mock.patch.object(sync, "Api", lambda *a: api2),                 mock.patch.object(sync, "aviso"), mock.patch.object(sys, "argv", ["sync"]),                 mock.patch.object(sync.extractor, "extraer", side_effect=ValueError("x")):
            sync.main()
            self.assertEqual(api2.parches, [])
            sys.argv = ["sync", "--reprocess-unrecognized"]
            sync.main()
        self.assertEqual(len(api2.parches), 1)  # el error del extractor no tumba la ejecución

    def reejecutar(self, api, *args):
        otra = Falsa(list(api.docs.values()))
        otra.ids = api.ids
        with mock.patch.object(sys.modules[__name__], "Falsa", lambda docs: otra):
            return self.ejecutar([], *args)

    def test_reprocesar_no_borra_lo_puesto_a_mano(self):
        api, _, _, _ = self.ejecutar([doc(5, "texto corto")])
        total = api.ids[("custom_fields", "Total")]
        api.docs[5]["custom_fields"].append({"field": total, "value": "EUR53.45"})
        api2, _, _, _ = self.reejecutar(api, "--reprocess-unrecognized")
        self.assertIn({"field": total, "value": "EUR53.45"}, api2.docs[5]["custom_fields"])
        # Cuando ya se reconoce, lo que el extractor no encuentra se conserva y el motivo se quita
        api2.docs[5]["content"] = SINTETICA.replace("FECHA PREVISTA DE COBRO: 12/11/2026", "FECHA PREVISTA DE COBRO")
        cobro = api2.ids[("custom_fields", "Fecha de cobro")]
        api2.docs[5]["custom_fields"].append({"field": cobro, "value": "2026-11-12"})
        api3, _, _, _ = self.reejecutar(api2, "--reprocess-unrecognized")
        campos = {c["field"]: c["value"] for c in api3.docs[5]["custom_fields"]}
        self.assertEqual(campos[cobro], "2026-11-12")
        self.assertNotIn(api3.ids[("custom_fields", "Motivo no reconocida")], campos)

    def test_error_persistente_avisa_del_documento(self):
        class Rota(Falsa):
            def pedir(self, metodo, ruta, cuerpo=None):
                if metodo == "PATCH":
                    raise sync.ErrorApi("PATCH: HTTP 400")
                return {}
        with mock.patch.object(sys.modules[__name__], "Falsa", Rota):
            _, av, codigo, _ = self.ejecutar([doc(6, SINTETICA)])
        self.assertEqual(codigo, 1)
        av.assert_called_once()
        self.assertIn("sin procesar", av.call_args[0][0])

    def test_agua_escribe_sus_campos_y_no_toca_la_luz_ya_procesada(self):
        api, _, _, _ = self.ejecutar([doc(1, SINTETICA)])
        api.docs[7] = doc(7, AGUA, 97)
        api2, av, codigo, _ = self.reejecutar(api)
        self.assertEqual(codigo, 0)
        self.assertEqual(len(api2.parches), 1)
        nombres = {i: n for (r, n), i in api2.ids.items() if r == "custom_fields"}
        escritos = {nombres[c["field"]]: c["value"] for c in api2.docs[7]["custom_fields"]}
        self.assertEqual(escritos["Consumo de agua (m³)"], 20.0)
        self.assertEqual(escritos["Cuota de servicio fija"], "EUR8.00")
        self.assertNotIn("Energía", escritos)
        av.assert_not_called()

    def test_dry_run_sin_los_campos_creados(self):
        class SinCampos(Falsa):
            def por_nombre(self, recurso, nombre, crear=None):
                if recurso == "custom_fields" and "agua" in nombre:
                    return None
                return super().por_nombre(recurso, nombre, crear)
        with mock.patch.object(sys.modules[__name__], "Falsa", SinCampos):
            api, _, codigo, _ = self.ejecutar([doc(8, AGUA, 97)], "--dry-run")
        self.assertEqual((codigo, api.parches), (0, []))

    def test_dry_run_no_escribe(self):
        api, av, _, _ = self.ejecutar([doc(3, SINTETICA)], "--dry-run")
        self.assertEqual(api.parches, [])


if __name__ == "__main__":
    unittest.main()
