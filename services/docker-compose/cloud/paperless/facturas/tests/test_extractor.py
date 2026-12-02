import sys, unittest
from decimal import Decimal as D
from datetime import date
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import extractor

RELLENO = "Texto legal de relleno para superar el mínimo de letras. " * 8

SINTETICA = f"""
Resumen de su factura
Energía .......................... 40,00 €
Descuento ........................ -4,00 €
Cargos ........................... 5,00 €
Servicios y otros conceptos ...... 3,00 €
IVA 21 % ......................... 9,45 €
TOTAL ............................ 53,45 €
PERIODO DE FACTURACIÓN
01/10/2026 - 31/10/2026
NÚMERO DE FACTURA
A1B2C3D4E5F6G7H8I
Días: 31
FECHA DE EMISIÓN: 05/11/2026
FECHA PREVISTA DE COBRO: 12/11/2026
Potencia punta 4,60 kW   Potencia valle 4,60 kW
Sus consumos: punta 40 kWh, llano 60 kWh, valle 100 kWh
{RELLENO}
"""


class T(unittest.TestCase):
    def test_ok(self):
        r = extractor.extraer(SINTETICA)
        self.assertIsNone(r.motivo)
        self.assertEqual(r.campos["total"], D("53.45"))
        self.assertEqual(r.campos["energia"], D("36.00"))
        self.assertEqual(r.campos["inicio"], date(2026, 10, 1))
        self.assertEqual(r.campos["kwh_valle"], D(100))

    def test_sin_texto(self):
        self.assertEqual(extractor.extraer("poco").motivo, "E01-sin-texto")

    def test_suma_no_cuadra(self):
        r = extractor.extraer(SINTETICA.replace("53,45", "60,00"))
        self.assertEqual(r.motivo, "E03-suma")

    def test_falta_numero(self):
        r = extractor.extraer(SINTETICA.replace("A1B2C3D4E5F6G7H8I", ""))
        self.assertEqual(r.motivo, "E02-falta-campo")

    def test_linea_desconocida(self):
        r = extractor.extraer(SINTETICA.replace("Cargos ....", "Concepto raro .... 0,00 €\nCargos ....", 1))
        self.assertEqual(r.motivo, "E04-linea-desconocida")

    def test_fechas_incoherentes(self):
        r = extractor.extraer(SINTETICA.replace("05/11/2026", "20/10/2026"))
        self.assertEqual(r.motivo, "E05-fechas")

    def test_kwh_con_miles(self):
        r = extractor.extraer(SINTETICA.replace("punta 40 kWh", "punta 1.250 kWh"))
        self.assertEqual(r.campos["kwh_punta"], D(1250))

    def test_fecha_imposible_no_revienta(self):
        r = extractor.extraer(SINTETICA.replace("05/11/2026", "31/02/2026"))
        self.assertEqual(r.motivo, "E02-falta-campo")

    def test_dias_solo_en_su_linea(self):
        r = extractor.extraer(SINTETICA.replace("Días: 31", "Días: 31\nplazo de 15 días"))
        self.assertIsNone(r.motivo)


if __name__ == "__main__":
    unittest.main()
