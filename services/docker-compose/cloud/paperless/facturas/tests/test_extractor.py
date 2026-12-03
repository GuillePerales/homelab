import sys, unittest
from decimal import Decimal as D
from datetime import date
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import extractor

RELLENO = "Texto legal de relleno para superar el mínimo de letras. " * 8

SINTETICA = f"""
Potencia punta: 4,6 kW
Potencia valle: 4,6 kW
PERIODO DE FACTURACIÓN: Nº FACTURA: de texto
01/10/2026 - 31/10/2026 12345678901234567
DIAS FACTURADOS: FECHA DE EMISIÓN:
31 05 de noviembre de 2026
ENERGÍA................................ 40,00 €
DESCUENTO 10%.......................... -4,00 €
CARGOS NORMATIVOS ..................... 5,00 €
SERVICIOS Y OTROS CONCEPTOS............ 3,00 € texto de la otra columna
IVA.................................... 9,45 €
TOTAL 53,45 €
FECHA PREVISTA DE COBRO: 12/11/2026
ENERGÍA
Potencia facturada Punta 4,6 kW x 30 días x 0,100000 €/kW día 13,80 €
Valle 4,6 kW x 30 días x 0,050000 €/kW día 6,90 €
Energía consumida 200 kWh x 0,100000 €/kWh 20,00 €
TOTAL ENERGÍA 41,00 €
SERVICIOS Y OTROS CONCEPTOS
TOTAL SERVICIOS Y OTROS CONCEPTOS 3,00 €
IMPORTE TOTAL 44,00 €
IVA 21 % s/44,00 € 9,45 €
TOTAL IMPORTE FACTURA 53,45 €
Sus consumos han sido punta: 40 kWh; llano: 60 kWh; valle 100 kWh.
{RELLENO}
"""


OCTOPUS = f"""
Núm. Factura: 2026A00000001
Periodo: 01-09-2026 a 01-10-2026 (30 días)
Fecha de emisión: 05-10-26
Fecha de cargo: 12-10-26
Potencia: 9,00 €
Potencia 10,00 €
Punta 4,60 kW * 30 días 0,10 €/kW/día 5,00 €
Valle 4,60 kW * 30 días 0,10 €/kW/día 5,00 €
Energía Activa 20,00 €
Punta 40,00 kWh 0,200 €/kWh 8,00 €
Llano 60,00 kWh 0,100 €/kWh 6,00 €
Valle 100,00 kWh 0,060 €/kWh 6,00 €
Otros conceptos 2,00 €
Bono Social 30 días 0,040 €/días 1,20 €
Alquiler de Equipos 30 días 0,027 €/días 0,80 €
Impuestos 7,86 €
Impuesto eléctrico 31,20 € 5,11 % 1,60 €
IVA (general) 33,60 € 21,00 % 7,06 €
Total factura 40,66 €
{RELLENO}
"""


class Octopus(unittest.TestCase):
    def test_ok(self):
        r = extractor.extraer_octopus(OCTOPUS)
        self.assertIsNone(r.motivo)
        self.assertEqual(r.campos["energia"], D("30.00"))
        self.assertEqual(r.campos["cargos"], D("2.80"))
        self.assertEqual(r.campos["potencia_punta"], D("4.60"))
        self.assertEqual(r.campos["kwh_punta"], D("40.00"))
        self.assertEqual(r.campos["emision"], date(2026, 10, 5))
        self.assertEqual(r.campos["precio_energia_llano"], D("0.100"))
        self.assertEqual(r.campos["precio_potencia_valle"], D("0.10"))
        self.assertEqual(r.campos["precio_energia"], D("0.100000"))

    def test_kwh_con_miles(self):
        t = OCTOPUS.replace("Punta 40,00 kWh 0,200 €/kWh 8,00", "Punta 1.040,00 kWh 0,200 €/kWh 208,00")
        t = t.replace("Energía Activa 20,00", "Energía Activa 220,00").replace("Total factura 40,66", "Total factura 240,66")
        r = extractor.extraer_octopus(t)
        self.assertIsNone(r.motivo)
        self.assertEqual(r.campos["kwh_punta"], D("1040.00"))
        self.assertEqual(r.campos["precio_energia_punta"], D("0.200"))

    def test_falta_un_tramo(self):
        r = extractor.extraer_octopus(OCTOPUS.replace("Llano 60,00 kWh", "Llano kWh"))
        self.assertEqual(r.motivo, "E07-consumo")

    def test_tramos_no_suman_la_energia(self):
        r = extractor.extraer_octopus(OCTOPUS.replace("Valle 100,00 kWh", "Valle 900,00 kWh"))
        self.assertEqual(r.motivo, "E07-consumo")

    def test_suma_no_cuadra(self):
        r = extractor.extraer_octopus(OCTOPUS.replace("Total factura 40,66", "Total factura 50,00"))
        self.assertEqual(r.motivo, "E03-suma")


class T(unittest.TestCase):
    def test_ok(self):
        r = extractor.extraer(SINTETICA)
        self.assertIsNone(r.motivo)
        self.assertEqual(r.campos["total"], D("53.45"))
        self.assertEqual(r.campos["energia"], D("36.00"))
        self.assertEqual(r.campos["inicio"], date(2026, 10, 1))
        self.assertEqual(r.campos["kwh_valle"], D(100))

    def test_precios(self):
        c = extractor.extraer(SINTETICA).campos
        self.assertEqual(c["precio_energia"], D("0.100000"))
        self.assertEqual(c["precio_potencia_punta"], D("0.100000"))
        self.assertEqual(c["precio_potencia_valle"], D("0.050000"))

    def test_sin_texto(self):
        self.assertEqual(extractor.extraer("poco").motivo, "E01-sin-texto")

    def test_suma_no_cuadra(self):
        r = extractor.extraer(SINTETICA.replace("TOTAL 53,45", "TOTAL 60,00"))
        self.assertEqual(r.motivo, "E03-suma")

    def test_falta_numero(self):
        r = extractor.extraer(SINTETICA.replace("12345678901234567", ""))
        self.assertEqual(r.motivo, "E02-falta-campo")

    def test_linea_desconocida(self):
        r = extractor.extraer(SINTETICA.replace("CARGOS NORMATIVOS", "CONCEPTO RARO..... 0,00 €\nCARGOS NORMATIVOS", 1))
        self.assertEqual(r.motivo, "E04-linea-desconocida")

    def test_sin_linea_de_servicios(self):
        t = SINTETICA.replace("SERVICIOS Y OTROS CONCEPTOS............ 3,00 € texto de la otra columna\n", "")
        t = t.replace("IVA.................................... 9,45", "IVA.................................... 12,45")
        r = extractor.extraer(t)
        self.assertIsNone(r.motivo)
        self.assertNotIn("servicios", r.campos)

    def test_dias_con_un_dia_de_diferencia(self):
        self.assertIsNone(extractor.extraer(SINTETICA.replace("31 05 de", "29 05 de")).motivo)
        self.assertEqual(extractor.extraer(SINTETICA.replace("31 05 de", "28 05 de")).motivo, "E05-fechas")

    def test_fechas_incoherentes(self):
        r = extractor.extraer(SINTETICA.replace("05 de noviembre", "05 de octubre"))
        self.assertEqual(r.motivo, "E05-fechas")

    def test_kwh_con_miles(self):
        t = SINTETICA.replace("punta: 40 kWh", "punta: 1.250 kWh")
        t = t.replace("200 kWh x 0,100000 €/kWh 20,00", "1.410 kWh x 0,100000 €/kWh 141,00")
        r = extractor.extraer(t)
        self.assertEqual(r.campos["kwh_punta"], D(1250))

    def test_consumo_declarado_distinto_del_facturado(self):
        r = extractor.extraer(SINTETICA.replace("valle 100 kWh", "valle 900 kWh"))
        self.assertEqual(r.motivo, "E07-consumo")

    def test_consumo_declarado_ilegible(self):
        r = extractor.extraer(SINTETICA.replace("Sus consumos", "Tus consumos"))
        self.assertEqual(r.motivo, "E07-consumo")

    def test_sin_lineas_de_energia_legibles(self):
        r = extractor.extraer(SINTETICA.replace("Energía consumida 200", "Energía usada 200"))
        self.assertEqual(r.motivo, "E07-consumo")

    def test_linea_de_energia_mal_multiplicada(self):
        r = extractor.extraer(SINTETICA.replace("€/kWh 20,00", "€/kWh 25,00"))
        self.assertEqual(r.motivo, "E07-consumo")

    def test_factura_sin_consumo(self):
        t = SINTETICA.replace("Sus consumos", "Sin datos").replace("Energía consumida 200", "Sin energía 200")
        r = extractor.extraer(t)
        self.assertIsNone(r.motivo)
        self.assertNotIn("kwh_punta", r.campos)

    def test_fecha_imposible_no_revienta(self):
        r = extractor.extraer(SINTETICA.replace("05 de noviembre", "31 de febrero"))
        self.assertEqual(r.motivo, "E02-falta-campo")


AGUA = f"""
Periodo facturado Lectura anterior Lectura actual Consumo
01/JUN/2026 - 01/AGO/2026 990 m³ 1.010 m³ 20 m³ (61 de días)
RESUMEN DE LA FACTURA
Texto anterior que cita 99,00 € y no forma parte del resumen
RESUMEN DE SU FACTURA
El importe diario medio de esta factura ha sido de 0,50 euros.
Consumo 20,00 €
Cuota de servicio fija 8,00 € 40
30
Cuotas suplementarias 2,00 €
10 20
Base imponible al tipo del 10 % de IVA 30,00 € 5
Importe IVA 3,00 € 0
oct dic feb abr
Total factura (IVA incluido) 33,00 €
Doméstico 1 vivienda 123456789 000000000001 factura, 05 de agosto de 2026
El importe de esta factura se cargará a partir del día 12/08/2026 en la cuenta.
{RELLENO}
"""


class Agua(unittest.TestCase):
    def motivo(self, viejo, nuevo):
        self.assertIn(viejo, AGUA)
        return extractor.extraer_agua(AGUA.replace(viejo, nuevo)).motivo

    def test_completa_con_miles_en_las_lecturas(self):
        r = extractor.extraer_agua(AGUA)
        self.assertIsNone(r.motivo)
        self.assertEqual(r.campos, {
            "numero_factura": "000000000001", "inicio": date(2026, 6, 1), "fin": date(2026, 8, 1),
            "emision": date(2026, 8, 5), "cobro": date(2026, 8, 12), "dias": 61, "consumo_m3": D("20"),
            "importe_consumo": D("20.00"), "cuota_fija": D("8.00"), "cuotas_suplementarias": D("2.00"),
            "iva": D("3.00"), "total": D("33.00")})

    def test_sin_suplementarias_ni_cobro(self):
        t = AGUA.replace("Cuotas suplementarias 2,00 €\n", "").replace("Consumo 20,00", "Consumo 22,00")
        r = extractor.extraer_agua(t.replace("del día 12/08/2026", "del día previsto"))
        self.assertIsNone(r.motivo)
        self.assertNotIn("cuotas_suplementarias", r.campos)
        self.assertNotIn("cobro", r.campos)

    def test_primera_tras_el_alta(self):
        lecturas = "990 m³ 1.010 m³ 20 m³"
        r = extractor.extraer_agua(AGUA.replace(lecturas, "0 m³ 7 m³ 0 m³"))
        self.assertIsNone(r.motivo)
        self.assertEqual(r.campos["consumo_m3"], D("0"))
        # Solo con lectura anterior y consumo a cero
        self.assertEqual(self.motivo(lecturas, "0 m³ 7 m³ 3 m³"), "E07-consumo")
        self.assertEqual(self.motivo(lecturas, "2 m³ 7 m³ 0 m³"), "E07-consumo")

    def test_motivos(self):
        self.assertEqual(extractor.extraer_agua("corto").motivo, "E01-sin-texto")
        self.assertEqual(self.motivo("Importe IVA", "Cuantía IVA"), "E04-linea-desconocida")
        self.assertEqual(self.motivo("Importe IVA 3,00 € 0", ""), "E02-falta-campo")
        self.assertEqual(self.motivo("01/JUN/2026", "01/XXX/2026"), "E02-falta-campo")
        self.assertEqual(self.motivo("Consumo 20,00", "Consumo 21,00"), "E03-suma")
        self.assertEqual(self.motivo("Importe IVA 3,00", "Importe IVA 4,00"), "E03-suma")
        self.assertEqual(self.motivo("oct dic feb abr", "Recargo nuevo 0,00 €"), "E04-linea-desconocida")
        self.assertEqual(self.motivo("oct dic feb abr", "Consumo 0,00 €"), "E04-linea-desconocida")
        self.assertEqual(self.motivo("05 de agosto", "05 de julio"), "E05-fechas")
        self.assertEqual(self.motivo("12/08/2026", "01/08/2026"), "E05-fechas")
        self.assertEqual(self.motivo("20 m³ (", "19 m³ ("), "E07-consumo")
        self.assertEqual(self.motivo("990 m³ ", ""), "E07-consumo")


DIGI = f"""
FACTURA Número: ABCD0000000001
Periodo de consumo 01/07/2026 - 31/07/2026
Fecha de emisión 07/08/2026
Fecha de vencimiento 14/08/2026
Total a pagar (Impuestos incluidos): 18,15€
PRODUCTO O SERVICIO IMPORTE (I. I.)
__________________________________________
EN CASA Fibra Simple 1Gb 20,00 €
__________________________________________
Descuento DIGI&TU -1,85 €
__________________________________________
TOTAL FACTURA (I. I.) 18,15 €
IMPORTE (base imponible) 15,00 €
IMPUESTOS (21.00% IVA) 3,15 €
__________________________________________
FACTURA Número: ABCD0000000001
Fibra Simple 1Gb (01 jul - 31 jul) 1 16,53 €
TOTAL CUOTAS 16,53 €
{RELLENO}
"""


class Digi(unittest.TestCase):
    def motivo(self, viejo, nuevo):
        self.assertIn(viejo, DIGI)
        return extractor.extraer_digi(DIGI.replace(viejo, nuevo)).motivo

    def test_con_descuento(self):
        r = extractor.extraer_digi(DIGI)
        self.assertIsNone(r.motivo)
        self.assertEqual(r.campos, {
            "numero_factura": "ABCD0000000001", "inicio": date(2026, 7, 1), "fin": date(2026, 7, 31),
            "emision": date(2026, 8, 7), "cobro": date(2026, 8, 14), "dias": 31,
            "total": D("18.15"), "iva": D("3.15")})

    def test_sin_descuento_ni_vencimiento(self):
        t = DIGI.replace("Descuento DIGI&TU -1,85 €\n", "").replace("20,00 €", "18,15 €")
        r = extractor.extraer_digi(t.replace("Fecha de vencimiento 14/08/2026", ""))
        self.assertIsNone(r.motivo)
        self.assertNotIn("cobro", r.campos)

    def test_motivos(self):
        self.assertEqual(extractor.extraer_digi("corto").motivo, "E01-sin-texto")
        self.assertEqual(self.motivo("TOTAL FACTURA (", "SUMA ("), "E02-falta-campo")
        self.assertEqual(self.motivo("EN CASA Fibra Simple 1Gb 20,00 €", ""), "E02-falta-campo")
        self.assertEqual(self.motivo("Descuento DIGI&TU", "Recargo"), "E04-linea-desconocida")
        self.assertEqual(self.motivo("20,00 €", "21,00 €"), "E03-suma")
        self.assertEqual(self.motivo("15,00 €", "14,00 €"), "E03-suma")
        self.assertEqual(self.motivo("07/08/2026", "07/07/2026"), "E05-fechas")
        self.assertEqual(self.motivo("14/08/2026", "01/08/2026"), "E05-fechas")


NESS = f"""
Factura nº A/2026/000001
Fecha de factura: Fecha de vencimiento:
05/08/2026 12/08/2026 X/00000
Concepto Cantidad Precio Importe
TERMINO FIJO
Fecha inicio: 01/07/2026 - Fecha fin: 31/07/2026 30,00 días 0,500000 15,00 €
Subtotal 15,00 €
AGUA CALIENTE
Lectura anterior: 10,00 (real) - Fecha: 01/07/2026 1,50 m3 4,000000 6,00 €
Lectura actual: 11,50 (estimada) - Fecha: 15/07/2026
Nº contador: 00000000A/000000
Lectura anterior: 11,50 (estimada) - Fecha: 15/07/2026 0,50 m3 4,000000 2,00 €
Lectura actual: 12,00 (real) - Fecha: 31/07/2026
Subtotal 8,00 €
CALEFACCION
Subtotal 0,00 €
REFRIGERACION
Lectura anterior: 100,00 (real) - Fecha: 01/07/2026 70,00 kWh 0,100000 10% IVA (x) 7,00 €
Lectura actual: 170,00 (real) - Fecha: 31/07/2026
Regularización Termino Fijo por cambio 1,00 mes 2,00 2,00 €
Subtotal 9,00 €
Texto de otra columna Base imponible 32,00 €
IVA 10% 3.2000000001
Total 35,20 €
{RELLENO}
"""


class Ness(unittest.TestCase):
    def motivo(self, viejo, nuevo):
        self.assertIn(viejo, NESS)
        return extractor.extraer_ness(NESS.replace(viejo, nuevo)).motivo

    def test_completa_con_tramos_regularizacion_e_iva_sin_redondear(self):
        r = extractor.extraer_ness(NESS)
        self.assertIsNone(r.motivo)
        self.assertEqual(r.campos, {
            "numero_factura": "A/2026/000001", "inicio": date(2026, 7, 1), "fin": date(2026, 7, 31),
            "dias": 30, "emision": date(2026, 8, 5), "cobro": date(2026, 8, 12), "total": D("35.20"),
            "iva": D("3.20"), "cuota_fija": D("15.00"), "agua_caliente_m3": D("2.00"),
            "importe_agua_caliente": D("8.00"), "calefaccion_kwh": D("0"), "importe_calefaccion": D("0"),
            "refrigeracion_kwh": D("70.00"), "importe_refrigeracion": D("7.00"), "servicios": D("2.00")})

    def test_totales_con_punto_decimal(self):
        t = NESS.replace("Base imponible 32,00", "Importe base 32.00").replace("Total 35,20", "Total 35.20")
        r = extractor.extraer_ness(t.replace("IVA 10% 3.2000000001", "IVA 10% 3.2 €"))
        self.assertIsNone(r.motivo)
        self.assertEqual(r.campos["total"], D("35.20"))

    def test_motivos(self):
        self.assertEqual(extractor.extraer_ness("corto").motivo, "E01-sin-texto")
        self.assertEqual(self.motivo("Factura nº", "Recibo"), "E02-falta-campo")
        self.assertEqual(self.motivo("Subtotal 0,00 €\n", ""), "E02-falta-campo")
        self.assertEqual(self.motivo("Regularización Termino", "Recargo"), "E04-linea-desconocida")
        self.assertEqual(self.motivo("Subtotal 8,00", "Subtotal 9,00"), "E03-suma")
        self.assertEqual(self.motivo("Base imponible 32,00", "Base imponible 31,00"), "E03-suma")
        self.assertEqual(self.motivo("Total 35,20", "Total 36,20"), "E03-suma")
        self.assertEqual(self.motivo("30,00 días", "20,00 días"), "E05-fechas")
        self.assertEqual(self.motivo("05/08/2026 12/08/2026", "05/07/2026 12/08/2026"), "E05-fechas")


if __name__ == "__main__":
    unittest.main()
