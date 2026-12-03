"""Extractor de facturas de suministros (luz, agua, calefacción e internet) a partir del texto que guarda Paperless-ngx.

Función pura y solo librería estándar. `extraer(texto)` devuelve un `Resultado`:
con `campos` si todas las comprobaciones pasan, o con `motivo` (un código corto, sin
valores ni texto de la factura) si no la reconoce. Las reglas se anclan a la etiqueta,
no a la posición. Importes con Decimal: miles con punto, decimales con coma.
"""
import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation

VERSION = 2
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


MILES = r"\d{1,3}(?:\.\d{3})+(?:,\d+)?|\d+(?:,\d+)?"  # cantidad, con o sin punto de miles
CANT = rf"({MILES})"
PRECIO = r"(\d+,\d+)"


def _precio_medio(pares) -> Decimal | None:
    """pares (cantidad, importe) -> importe total / cantidad total, con 6 decimales."""
    cantidad = sum((c for c, _ in pares), Decimal(0))
    if not cantidad:
        return None
    return (sum((i for _, i in pares), Decimal(0)) / cantidad).quantize(Decimal("0.000001"))


def _precio_potencia(texto: str, tramo: str) -> Decimal | None:
    """€/kW y día de un tramo en Iberdrola: «Punta 4,6 kW x 30 días x 0,1 €/kW día 13,80 €»."""
    patron = (rf"{tramo}[ \t]+{CANT}[ \t]*kW[ \t]*x[ \t]*(\d+)[ \t]*d[ií]as[ \t]*x[ \t]*"
              rf"{PRECIO}[ \t]*€/kW[ \t]*d[ií]a[ \t]+({NUM})[ \t]*€")
    return _precio_medio([(_numero(m[1]) * int(m[2]), _dinero(m[4]))
                          for m in re.finditer(patron, texto, re.I)])


def _lineas_energia(texto: str) -> list:
    """(kWh, precio, importe) de las líneas «Energía consumida … N kWh x P €/kWh I €»."""
    patron = (rf"^[ \t]*Energ[ií]a consumida(?:[ \t]*\([^)\n]*\))?[ \t]+{CANT}[ \t]*kWh[ \t]*x[ \t]*"
              rf"{PRECIO}[ \t]*€/kWh[ \t]+({NUM})[ \t]*€")
    return [(_numero(m[1]), _numero(m[2]), _dinero(m[3])) for m in re.finditer(patron, texto, re.I | re.M)]


def _consumo_incoherente(declarado: tuple, lineas: list) -> bool:
    """El consumo declarado y las líneas de energía deben leerse los dos y coincidir (con 2 kWh
    de margen), y cada línea cumplir kWh x precio = importe. Sin ninguno de los dos, la factura
    no tiene consumo y se admite."""
    if any(abs(kwh * precio - importe) > TOLERANCIA for kwh, precio, importe in lineas):
        return True
    facturado = sum((kwh for kwh, _, _ in lineas), Decimal(0))
    if None in declarado:
        return bool(facturado)
    return abs(facturado - sum(declarado)) > 2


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
    lineas = _lineas_energia(texto)
    if _consumo_incoherente((punta, llano, valle), lineas):
        return Resultado(motivo="E07-consumo")
    pp, pv = _potencias(texto)
    campos = {
        "numero_factura": numero, "inicio": inicio, "fin": fin, "emision": emision,
        "cobro": cobro, "dias": dias,
        "total": total, "energia": energia + descuentos, "cargos": cargos,
        "servicios": servicios, "iva": iva,
        "potencia_punta": pp, "potencia_valle": pv,
        "kwh_punta": punta, "kwh_llano": llano, "kwh_valle": valle,
        "precio_energia": _precio_medio([(kwh, importe) for kwh, _, importe in lineas]),
        "precio_potencia_punta": _precio_potencia(texto, "Punta"),
        "precio_potencia_valle": _precio_potencia(texto, "Valle"),
    }
    return Resultado(campos={k: v for k, v in campos.items() if v is not None})


def _linea(texto: str, patron: str):
    """Primer grupo de la primera línea que cumple el patrón, como Decimal."""
    m = re.search(rf"^[ \t]*{patron}", texto, re.I | re.M)
    return _numero(m.group(1)) if m else None


def _fecha_octopus(texto: str, etiqueta: str):
    m = re.search(rf"{etiqueta}:\s*(\d{{2}})-(\d{{2}})-(\d{{2}}(?:\d{{2}})?)\b", texto, re.I)
    if not m:
        return None
    d, mes, a = m.groups()
    return _fecha(d, mes, a if len(a) == 4 else "20" + a)


def extraer_octopus(texto: str) -> Resultado:
    """Octopus Energy: se lee el detalle. El reparto es el mismo que en Iberdrola:
    energía = potencia + energía activa; cargos = bono social + impuesto eléctrico;
    servicios = alquiler de equipos."""
    if len(re.findall(r"[^\W\d_]", texto)) < MIN_LETRAS:
        return Resultado(motivo="E01-sin-texto")
    p = re.search(r"Periodo:\s*(\d{2})-(\d{2})-(\d{4})\s+a\s+(\d{2})-(\d{2})-(\d{4})(?:\s*\((\d{1,3})\s*d[ií]as\))?",
                  texto, re.I)
    inicio, fin = (_fecha(*p.groups()[:3]), _fecha(*p.groups()[3:6])) if p else (None, None)
    dias = int(p.group(7)) if p and p.group(7) else None
    n = re.search(r"Factura:[ \t]*([0-9A-Z-]{8,20})\b", texto)
    numero = n.group(1) if n else None
    emision = _fecha_octopus(texto, r"Fecha de emisi[oó]n")
    cobro = _fecha_octopus(texto, r"Fecha de cargo")
    imp = rf"({NUM})[ \t]*€"
    potencia = _linea(texto, rf"Potencia[ \t]+{imp}")
    activa = _linea(texto, rf"Energ[ií]a Activa[ \t]+{imp}")
    otros = _linea(texto, rf"Otros conceptos[ \t]+{imp}")
    bono = _linea(texto, rf"Bono Social[ \t]+\d+[ \t]*d[ií]as[^\n]*[ \t]{imp}")
    alquiler = _linea(texto, rf"Alquiler de Equipos[ \t]+\d+[ \t]*d[ií]as[^\n]*[ \t]{imp}")
    impuesto = _linea(texto, rf"Impuesto[^\n]*%[ \t]*{imp}")
    iva = _linea(texto, rf"IVA[^\n]*%[ \t]*{imp}")
    total = _linea(texto, rf"Total factura[ \t]+{imp}")
    if None in (inicio, fin, numero, emision, total, potencia, activa, bono, alquiler, impuesto, iva):
        return Resultado(motivo="E02-falta-campo")
    if abs(potencia + activa + bono + alquiler + impuesto + iva - total) > TOLERANCIA:
        return Resultado(motivo="E03-suma")
    if otros is not None and abs(bono + alquiler - otros) > TOLERANCIA:
        return Resultado(motivo="E04-linea-desconocida")  # hay otro concepto que no se lee
    if not (inicio < fin) or (dias is not None and abs((fin - inicio).days - dias) > 1):
        return Resultado(motivo="E05-fechas")
    if emision < fin or (cobro is not None and cobro < emision):
        return Resultado(motivo="E05-fechas")
    kwh = rf"{CANT}[ \t]*"
    campos = {
        "numero_factura": numero, "inicio": inicio, "fin": fin, "emision": emision,
        "cobro": cobro, "dias": dias, "total": total, "energia": potencia + activa,
        "cargos": bono + impuesto, "servicios": alquiler, "iva": iva,
        "potencia_punta": _linea(texto, rf"Punta[ \t]+{kwh}kW\b"),
        "potencia_valle": _linea(texto, rf"Valle[ \t]+{kwh}kW\b"),
        "kwh_punta": _linea(texto, rf"Punta[ \t]+{kwh}kWh"),
        "kwh_llano": _linea(texto, rf"Llano[ \t]+{kwh}kWh"),
        "kwh_valle": _linea(texto, rf"Valle[ \t]+{kwh}kWh"),
    }
    tramos = ("punta", "llano", "valle")
    for t in tramos:
        campos[f"precio_energia_{t}"] = _linea(
            texto, rf"{t}[ \t]+(?:{MILES})[ \t]*kWh[ \t]+{PRECIO}[ \t]*€/kWh")
    consumos = [campos[f"kwh_{t}"] for t in tramos]
    precios = [campos[f"precio_energia_{t}"] for t in tramos]
    if None in consumos:
        return Resultado(motivo="E07-consumo")
    if None not in precios and abs(sum(c * p for c, p in zip(consumos, precios)) - activa) > 3 * TOLERANCIA:
        return Resultado(motivo="E07-consumo")
    if sum(consumos):
        campos["precio_energia"] = (activa / sum(consumos)).quantize(Decimal("0.000001"))
    for t in ("punta", "valle"):
        campos[f"precio_potencia_{t}"] = _linea(
            texto, rf"{t}[ \t]+\d+(?:,\d+)?[ \t]*kW[ \t]*\*[ \t]*\d+[ \t]*d[ií]as[ \t]+{PRECIO}[ \t]*€/")
    return Resultado(campos={k: v for k, v in campos.items() if v is not None})


MESES_CORTOS = "ENE FEB MAR ABR MAY JUN JUL AGO SEP OCT NOV DIC".split()
# Etiqueta con la que empieza cada línea con importe del resumen del agua
ETIQUETAS_AGUA = {
    "importe_consumo": r"Consumo",
    "cuota_fija": r"Cuota de servicio fija",
    "cuotas_suplementarias": r"Cuotas suplementarias",
    "base": r"Base \w+ al tipo del \d+ ?% de IVA",
    "iva": r"Importe IVA",
    "total": r"Total factura \(IVA[^)\n]*\)",
}


def _resumen_agua(texto: str) -> str:
    """Desde el último rótulo «RESUMEN DE … FACTURA» anterior al total hasta la línea del total.
    El rótulo se repite y antes hay otros textos."""
    totales = list(re.finditer(rf"^[ \t]*{ETIQUETAS_AGUA['total']}[^\n]*", texto, re.I | re.M))
    if not totales:
        return ""
    fin = totales[-1]
    rotulos = list(re.finditer(r"RESUMEN DE[^\n]{0,20}FACTURA", texto[:fin.start()], re.I))
    return texto[rotulos[-1].end():fin.end()] if rotulos else ""


def _importes_agua(resumen: str):
    """({clave: importe}, desconocida). Toda línea con un importe en euros tiene que empezar por
    una etiqueta conocida y no repetida; la gráfica intercalada no lleva el símbolo del euro."""
    importes, desconocida = {}, False
    for linea in resumen.splitlines():
        if not re.search(rf"(?:{NUM})[ \t]*€", linea):
            continue
        for clave, etiqueta in ETIQUETAS_AGUA.items():
            m = re.match(rf"[ \t]*{etiqueta}[ \t]+({NUM})[ \t]*€", linea, re.I)
            if m and clave not in importes:
                importes[clave] = _dinero(m.group(1))
                break
        else:
            desconocida = True
    return importes, desconocida


def _periodo_agua(texto: str):
    """(inicio, fin, resto de la línea) de la fila «dd/MES/aaaa - dd/MES/aaaa lecturas…»."""
    fecha = r"(\d{1,2})/([A-Z]{3})/(\d{4})"
    m = re.search(rf"Periodo facturado[^\n]*\n\s*{fecha}[ \t]*-[ \t]*{fecha}([^\n]*)", texto, re.I)
    if not m:
        return None, None, ""
    g = m.groups()
    fechas = [_fecha(d, MESES_CORTOS.index(mes.upper()) + 1, a) if mes.upper() in MESES_CORTOS else None
              for d, mes, a in (g[0:3], g[3:6])]
    return fechas[0], fechas[1], g[6]


def extraer_agua(texto: str) -> Resultado:
    """Canal de Isabel II (factura bimestral). La factura no declara los días y cada periodo
    empieza el día en que acaba el anterior."""
    if len(re.findall(r"[^\W\d_]", texto)) < MIN_LETRAS:
        return Resultado(motivo="E01-sin-texto")
    inicio, fin, lecturas = _periodo_agua(texto)
    n = re.search(r"viviendas?[ \t]+\d+[ \t]+(\d{12})\b[^\n]*?(\d{1,2}) de ([a-z]+) de (\d{4})", texto, re.I)
    numero, emision = None, None
    if n and n.group(3).lower() in MESES:
        numero = n.group(1)
        emision = _fecha(n.group(2), MESES.index(n.group(3).lower()) + 1, n.group(4))
    importes, desconocida = _importes_agua(_resumen_agua(texto))
    obligatorios = ("importe_consumo", "cuota_fija", "base", "iva", "total")
    if None in (inicio, fin, numero, emision) or any(k not in importes for k in obligatorios):
        return Resultado(motivo="E04-linea-desconocida" if desconocida else "E02-falta-campo")
    base = importes.pop("base")
    suma = importes["importe_consumo"] + importes["cuota_fija"] + importes.get("cuotas_suplementarias", Decimal(0))
    if abs(suma - base) > TOLERANCIA or abs(base + importes["iva"] - importes["total"]) > TOLERANCIA:
        return Resultado(motivo="E03-suma")
    if desconocida:
        return Resultado(motivo="E04-linea-desconocida")
    c = re.search(rf"importe[^\n]{{0,120}}del d[ií]a {FECHA}", texto, re.I)
    cobro = _fecha(*c.groups()) if c else None
    if not (inicio < fin) or emision < fin or (cobro is not None and cobro < emision):
        return Resultado(motivo="E05-fechas")
    m3 = [_numero(x) for x in re.findall(rf"(?<![\d.,])({MILES})[ \t]*m[³3]?(?![^\W\d_])", lecturas)]
    if len(m3) != 3:  # lectura anterior, actual y consumo
        return Resultado(motivo="E07-consumo")
    primera = m3[0] == 0 and m3[2] == 0  # primera tras el alta: el contador ya marcaba y no se cobra
    if m3[1] - m3[0] != m3[2] and not primera:
        return Resultado(motivo="E07-consumo")
    campos = {"numero_factura": numero, "inicio": inicio, "fin": fin, "emision": emision, "cobro": cobro,
              "dias": (fin - inicio).days, "consumo_m3": m3[2], **importes}
    return Resultado(campos={k: v for k, v in campos.items() if v is not None})


def extraer_digi(texto: str) -> Resultado:
    """Digi (fibra, mensual). El resumen de la primera página lleva los importes con impuestos:
    cuota de fibra, descuento si lo hay y total. El periodo incluye sus dos extremos."""
    if len(re.findall(r"[^\W\d_]", texto)) < MIN_LETRAS:
        return Resultado(motivo="E01-sin-texto")
    n = re.search(r"FACTURA N[uú]mero:[ \t]*([A-Z0-9]{8,20})\b", texto, re.I)
    numero = n.group(1) if n else None
    p = re.search(rf"Periodo de consumo\s+{FECHA}[ \t]*-[ \t]*{FECHA}", texto, re.I)
    inicio, fin = (_fecha(*p.groups()[:3]), _fecha(*p.groups()[3:])) if p else (None, None)
    emision = _fecha_tras(texto, r"Fecha de emisi[oó]n")
    cobro = _fecha_tras(texto, r"Fecha de vencimiento")
    bloque = re.search(r"SERVICIO[ \t]+IMPORTE[^\n]*\n(.*?)^[ \t]*TOTAL FACTURA[^\n€]*?(" + NUM + r")[ \t]*€",
                       texto, re.I | re.M | re.S)
    base = _linea_dinero(texto, r"IMPORTE \(base imponible\)")
    iva = _linea_dinero(texto, r"IMPUESTOS \([^)\n]*IVA\)")
    if None in (numero, inicio, fin, emision, base, iva) or not bloque:
        return Resultado(motivo="E02-falta-campo")
    total = _dinero(bloque.group(2))
    cuotas, descuentos, desconocida = [], Decimal(0), False
    for linea in bloque.group(1).splitlines():
        m = re.search(rf"({NUM})[ \t]*€", linea)
        if not m:
            continue
        if re.match(r"[ \t]*Descuento\b", linea, re.I):
            descuentos -= abs(_dinero(m.group(1)))  # el descuento resta aunque se imprima sin signo
        elif re.search(r"\bFibra\b", linea, re.I):
            cuotas.append(_dinero(m.group(1)))
        else:
            desconocida = True
    if desconocida:
        return Resultado(motivo="E04-linea-desconocida")
    if not cuotas:
        return Resultado(motivo="E02-falta-campo")
    if abs(sum(cuotas, descuentos) - total) > TOLERANCIA or abs(base + iva - total) > TOLERANCIA:
        return Resultado(motivo="E03-suma")
    if not (inicio < fin) or emision < fin or (cobro is not None and cobro < emision):
        return Resultado(motivo="E05-fechas")
    campos = {"numero_factura": numero, "inicio": inicio, "fin": fin, "emision": emision, "cobro": cobro,
              "dias": (fin - inicio).days + 1, "total": total, "iva": iva}
    return Resultado(campos={k: v for k, v in campos.items() if v is not None})


def _linea_dinero(texto: str, etiqueta: str):
    m = re.search(rf"^[ \t]*{etiqueta}[ \t]*({NUM})[ \t]*€", texto, re.I | re.M)
    return _dinero(m.group(1)) if m else None


# NESS: los totales usan coma o punto decimal según la factura
NUM_NESS = r"-?\d+[.,]\d{2}"
IVA_NESS = r"-?\d+(?:[.,]\d+)?"  # en algunas facturas el IVA sale sin redondear o con un decimal
# base, IVA y total (el pie puede llevar delante texto de otra columna)
TOTALES_NESS = (r"(?:Base imponible|Importe base)", r"\bIVA[ \t]+\d+[ \t]*%", r"(?<![^\W\d_])Total")
# sección de la factura -> (consumo, importe)
SECCIONES_NESS = {
    "TERMINO FIJO": (None, "cuota_fija"),
    "AGUA CALIENTE": ("agua_caliente_m3", "importe_agua_caliente"),
    "CALEFACCION": ("calefaccion_kwh", "importe_calefaccion"),
    "REFRIGERACION": ("refrigeracion_kwh", "importe_refrigeracion"),
}


def _decimal(s: str) -> Decimal:
    return Decimal(s.replace(",", "."))


def _detalle_ness(texto: str):
    """(importes y consumos, periodos del término fijo, motivo). Cada línea con importe se
    clasifica por su comienzo y la sección en la que está; cada «Subtotal» tiene que sumar las
    líneas desde el anterior. Las regularizaciones y el alta van a «servicios», estén donde estén."""
    datos = {clave: Decimal(0) for par in SECCIONES_NESS.values() for clave in par if clave}
    datos["servicios"] = Decimal(0)
    periodos, seccion, pendientes, subtotales = [], None, [], 0
    for linea in texto.splitlines():
        linea = linea.strip()
        titulo = linea.upper().replace("É", "E").replace("Ó", "O")
        if titulo in SECCIONES_NESS:
            seccion = titulo
            continue
        m = re.search(rf"({NUM_NESS})[ \t]*€$", linea)
        if not m or seccion is None or any(re.search(rf"{t}[ \t]+{IVA_NESS}", linea, re.I) for t in TOTALES_NESS):
            continue
        importe = _decimal(m.group(1))
        if re.match(r"Subtotal\b", linea, re.I):
            if abs(sum(pendientes, Decimal(0)) - importe) > TOLERANCIA:
                return None, None, "E03-suma"
            pendientes, subtotales = [], subtotales + 1
            continue
        consumo, destino = SECCIONES_NESS[seccion]
        fijo = re.match(rf"Fecha\b[^:\d]*:[ \t]*{FECHA}[ \t]*-[ \t]*Fecha\b[^:\d]*:[ \t]*{FECHA}[ \t]+"
                        r"(\d+(?:[.,]\d+)?)[ \t]*d[ií]as\b", linea, re.I)
        lectura = re.match(rf"Lectura anterior:.*?Fecha:[ \t]*{FECHA}[ \t]+(\d+(?:[.,]\d+)?)[ \t]", linea, re.I)
        if re.match(r"(?:Regularizaci[oó]n|Alta del servicio)\b", linea, re.I):
            destino = "servicios"
        elif fijo and consumo is None:
            periodos.append((_fecha(*fijo.groups()[:3]), _fecha(*fijo.groups()[3:6]), _decimal(fijo.group(7))))
        elif lectura and consumo:
            datos[consumo] += _decimal(lectura.group(4))
        else:
            return None, None, "E04-linea-desconocida"
        datos[destino] += importe
        pendientes.append(importe)
    if pendientes or subtotales < len(SECCIONES_NESS):
        return None, None, "E02-falta-campo"
    return datos, periodos, None


def extraer_ness(texto: str) -> Resultado:
    """NESS (agua caliente, calefacción y refrigeración de la aerotermia central, mensual).
    Los consumos suman todas las líneas de lectura de su sección."""
    if len(re.findall(r"[^\W\d_]", texto)) < MIN_LETRAS:
        return Resultado(motivo="E01-sin-texto")
    n = re.search(r"Factura n[º°o.]+[ \t]*([A-Z0-9][A-Z0-9/-]{4,29})", texto, re.I)
    f = re.search(rf"Fecha de factura:[^\n]*\n\s*{FECHA}[ \t]+{FECHA}", texto, re.I)
    emision, cobro = (_fecha(*f.groups()[:3]), _fecha(*f.groups()[3:])) if f else (None, None)
    base, iva, total = (re.search(rf"{t}[ \t]+({valor})(?![.,]?\d)", texto, re.I)
                        for t, valor in zip(TOTALES_NESS, (NUM_NESS, IVA_NESS, NUM_NESS)))
    datos, periodos, motivo = _detalle_ness(texto)
    if motivo:
        return Resultado(motivo=motivo)
    if None in (n, emision, base, iva, total) or not periodos or any(None in p for p in periodos):
        return Resultado(motivo="E02-falta-campo")
    base, iva, total = (_decimal(m.group(1)).quantize(Decimal("0.01")) for m in (base, iva, total))
    suma = sum((datos[k] for k in datos if k == "servicios" or k == "cuota_fija" or k.startswith("importe_")),
               Decimal(0))
    if abs(suma - base) > TOLERANCIA or abs(base + iva - total) > TOLERANCIA:
        return Resultado(motivo="E03-suma")
    inicio, fin = min(p[0] for p in periodos), max(p[1] for p in periodos)
    dias = (fin - inicio).days  # cada periodo empieza el día en que acaba el anterior
    if not (inicio < fin) or emision < fin or cobro < emision or abs(dias - sum(p[2] for p in periodos)) > 1:
        return Resultado(motivo="E05-fechas")
    return Resultado(campos={"numero_factura": n.group(1), "inicio": inicio, "fin": fin, "dias": dias,
                             "emision": emision, "cobro": cobro, "total": total, "iva": iva, **datos})


# corresponsal de Paperless-ngx -> lector
LECTORES = {"Iberdrola": extraer, "Octopus": extraer_octopus, "Canal de Isabel II": extraer_agua,
            "Digi": extraer_digi,
            "NESS": extraer_ness}
