"""Extractor de facturas de luz de Iberdrola a partir del texto que guarda Paperless-ngx.

Función pura y solo librería estándar. `extraer(texto)` devuelve un `Resultado`:
con `campos` si todas las comprobaciones pasan, o con `motivo` (un código corto, sin
valores ni texto de la factura) si no la reconoce. Las reglas se anclan a la etiqueta,
no a la posición. Importes con Decimal: miles con punto, decimales con coma.
"""
import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation

VERSION = 1
TOLERANCIA = Decimal("0.02")
MIN_LETRAS = 200

NUM = r"-?\d{1,3}(?:\.\d{3})*,\d{2}|-?\d+,\d{2}"
FECHA = r"(\d{2})/(\d{2})/(\d{4})"


@dataclass
class Resultado:
    campos: dict = field(default_factory=dict)
    motivo: str | None = None


def _dinero(s: str) -> Decimal:
    return Decimal(s.replace(".", "").replace(",", "."))


def _numero(s: str) -> Decimal:
    return Decimal(s.replace(".", "").replace(",", ".")) if "," in s else Decimal(s.replace(".", ""))


def _fecha(d, m, a) -> date | None:
    try:
        return date(int(a), int(m), int(d))
    except ValueError:
        return None


MESES = ("enero febrero marzo abril mayo junio julio agosto septiembre octubre noviembre diciembre").split()


def _resumen(texto: str) -> str:
    """Bloque del resumen: desde «ENERGÍA.....» hasta la fecha prevista de cobro.
    El detalle posterior repite las mismas etiquetas y no se debe sumar."""
    m = re.search(r"^[ \t]*ENERG[IÍ]A[ \t]*\.{3,}", texto, re.I | re.M)
    if not m:
        return ""
    resto = texto[m.start():]
    f = re.search(r"FECHA PREVISTA DE COBRO", resto, re.I)
    return resto[:f.start()] if f else resto[:1500]


def _una(resumen: str, etiqueta: str):
    """Suma de los importes de las líneas `etiqueta ..... 12,34 €` del resumen. Puede
    haber texto de otra columna a continuación del importe."""
    patron = re.compile(rf"^[ \t]*(?:{etiqueta})(?![^\W\d_])[^\n€]*?[ .\t]({NUM})[ \t]*€", re.I | re.M)
    v = [_dinero(m.group(1)) for m in patron.finditer(resumen)]
    return sum(v, Decimal(0)) if v else None


def _fecha_tras(texto: str, etiqueta: str):
    m = re.search(rf"{etiqueta}\D{{0,40}}?{FECHA}", texto, re.I)
    return _fecha(*m.groups()) if m else None


def _periodo_y_numero(texto: str):
    # Debajo de «PERIODO DE FACTURACIÓN: Nº FACTURA:» va una línea «dd/mm/aaaa - dd/mm/aaaa NÚMERO».
    m = re.search(rf"^[ \t]*{FECHA}[ \t]*-[ \t]*{FECHA}[ \t]+([A-Z0-9]{{17}})\b", texto, re.I | re.M)
    if not m:
        return None, None, None
    g = m.groups()
    return _fecha(*g[:3]), _fecha(*g[3:6]), g[6]


def _dias_y_emision(texto: str):
    # Debajo de «DIAS FACTURADOS: FECHA DE EMISIÓN:» va «31 05 de noviembre de 2026».
    m = re.search(r"D[IÍ]AS FACTURADOS:?\s*FECHA DE EMISI[OÓ]N:?\s*(\d{1,3})\s+(\d{1,2}) de ([a-z]+) de (\d{4})",
                  texto, re.I)
    if not m or m.group(3).lower() not in MESES:
        return None, None
    return int(m.group(1)), _fecha(m.group(2), MESES.index(m.group(3).lower()) + 1, m.group(4))


def _potencias(texto: str):
    punta = re.search(r"potencia\s+punta\D{0,30}?(\d+,\d+)", texto, re.I)
    valle = re.search(r"potencia\s+valle\D{0,30}?(\d+,\d+)", texto, re.I)
    return (_numero(punta.group(1)) if punta else None,
            _numero(valle.group(1)) if valle else None)


def _consumos(texto: str):
    k = r"(\d{1,3}(?:\.\d{3})*(?:,\d+)?|\d+)\s*kWh"
    m = re.search(rf"Sus consumos[^\n]*?punta[^\d]{{0,20}}{k}[^\n]*?llano[^\d]{{0,20}}{k}[^\n]*?valle[^\d]{{0,20}}{k}",
                  texto, re.I | re.S)
    return tuple(_numero(x) for x in m.groups()) if m else (None, None, None)


# Etiquetas de importe conocidas del resumen. Una línea con importe y una etiqueta que
# no esté aquí hace la factura «no reconocida» aunque la suma cuadre.
ETIQUETAS = {
    "energia": r"(?:Energ[ií]a|Electricidad consumida)",
    "descuentos": r"(?:Descuento\w*|Bonificaci\w+)",
    "cargos": r"Cargos(?: normativos)?",
    "servicios": r"Servicios y otros conceptos",
    "iva": r"IVA(?: \d+ ?%)?|Impuesto sobre el valor a[ñn]adido",
    "total": r"TOTAL",
    "potencia": r"Potencia(?: contratada)?",
    "impuesto_electrico": r"Impuesto (?:especial |sobre la )?electricidad",
    "alquiler": r"Alquiler de (?:equipos|contador)",
}


def _importe_desconocido(resumen: str) -> bool:
    conocidas = re.compile("^[ \t]*(?:" + "|".join(ETIQUETAS.values()) + ")", re.I)
    linea = re.compile(rf"^[ \t]*[^\W\d_][^\n€]*?\.{{3,}}[ \t]*({NUM})[ \t]*€", re.M)
    return any(not conocidas.match(m.group(0)) for m in linea.finditer(resumen))


def extraer(texto: str) -> Resultado:
    if len(re.findall(r"[^\W\d_]", texto)) < MIN_LETRAS:
        return Resultado(motivo="E01-sin-texto")
    resumen = _resumen(texto)
    inicio, fin, numero = _periodo_y_numero(texto)
    dias, emision = _dias_y_emision(texto)
    total = _una(resumen, ETIQUETAS["total"])
    if None in (inicio, fin, numero, emision, total):
        return Resultado(motivo="E02-falta-campo")
    cobro = _fecha_tras(texto, r"FECHA PREVISTA DE COBRO")
    energia = _una(resumen, ETIQUETAS["energia"])
    descuentos = _una(resumen, ETIQUETAS["descuentos"]) or Decimal(0)
    cargos = _una(resumen, ETIQUETAS["cargos"])
    servicios = _una(resumen, ETIQUETAS["servicios"])
    iva = _una(resumen, ETIQUETAS["iva"])
    if None in (energia, cargos, iva):  # la línea de servicios no está en todas las facturas
        return Resultado(motivo="E02-falta-campo")
    if descuentos > 0:
        descuentos = -descuentos  # el descuento resta aunque se imprima sin signo
    if abs(energia + descuentos + cargos + (servicios or 0) + iva - total) > TOLERANCIA:
        return Resultado(motivo="E03-suma")
    if _importe_desconocido(resumen):
        return Resultado(motivo="E04-linea-desconocida")
    if not (inicio < fin) or (dias is not None and abs((fin - inicio).days - dias) > 1):
        return Resultado(motivo="E05-fechas")
    if emision < fin or (cobro is not None and cobro < emision):
        return Resultado(motivo="E05-fechas")
    punta, llano, valle = _consumos(texto)
    pp, pv = _potencias(texto)
    campos = {
        "numero_factura": numero, "inicio": inicio, "fin": fin, "emision": emision,
        "cobro": cobro, "dias": dias,
        "total": total, "energia": energia + descuentos, "cargos": cargos,
        "servicios": servicios, "iva": iva,
        "potencia_punta": pp, "potencia_valle": pv,
        "kwh_punta": punta, "kwh_llano": llano, "kwh_valle": valle,
    }
    return Resultado(campos={k: v for k, v in campos.items() if v is not None})
