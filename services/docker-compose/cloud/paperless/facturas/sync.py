#!/usr/bin/env python3
"""Sincroniza las facturas de suministros de Paperless-ngx con sus campos personalizados.

Toma los documentos de tipo «Factura» y corresponsal con lector (extractor.LECTORES) cuyo campo
«Versión del extractor» no sea la versión actual, los interpreta con extractor.py y
escribe los campos en una sola petición, fusionando los que ya tuviera el documento.
Si no la reconoce: etiqueta «Factura no reconocida», campo con el código de motivo, sin
borrar los datos que ya tuviera el documento, y aviso por ntfy solo al pasar a ese estado
(sin importes ni texto). Un error de la API nunca marca una factura como no reconocida.

Configuración por entorno (nunca por argumentos):
  PAPERLESS_URL         base de la API, p. ej. http://host:puerto
  PAPERLESS_TOKEN_FILE  fichero (600) con el token; en systemd, vía LoadCredential
  NTFY_URL              opcional; topic de ntfy para los avisos
  BACKUP_DIR            opcional; copia previa de los campos de cada documento
  LOCK_FILE             opcional; por defecto /tmp/facturas-sync.lock
Opciones: --dry-run, --doc ID, --reprocess-unrecognized.
Salida distinta de cero si algo falla, para que systemd marque la unidad.
"""
import argparse
import fcntl
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from decimal import Decimal

import extractor

TIPO = "Factura"
ETIQUETA_NO_RECONOCIDA = "Factura no reconocida"
C_VERSION = "Versión del extractor"
C_MOTIVO = "Motivo no reconocida"
MINUTOS_SIN_PROCESAR = 45

# clave del extractor -> (nombre del campo, tipo de Paperless-ngx)
CAMPOS = {
    "numero_factura": ("Número de factura", "string"),
    "inicio": ("Inicio del periodo", "date"),
    "fin": ("Fin del periodo", "date"),
    "emision": ("Fecha de emisión", "date"),
    "cobro": ("Fecha de cobro", "date"),
    "dias": ("Días facturados", "integer"),
    "total": ("Total", "monetary"),
    "energia": ("Energía", "monetary"),
    "cargos": ("Cargos", "monetary"),
    "servicios": ("Servicios y otros", "monetary"),
    "iva": ("IVA", "monetary"),
    "potencia_punta": ("Potencia punta (kW)", "float"),
    "potencia_valle": ("Potencia valle (kW)", "float"),
    "kwh_punta": ("kWh punta", "float"),
    "kwh_llano": ("kWh llano", "float"),
    "kwh_valle": ("kWh valle", "float"),
    "precio_energia": ("Precio medio energía (€/kWh)", "float"),
    "precio_energia_punta": ("Precio energía punta (€/kWh)", "float"),
    "precio_energia_llano": ("Precio energía llano (€/kWh)", "float"),
    "precio_energia_valle": ("Precio energía valle (€/kWh)", "float"),
    "precio_potencia_punta": ("Precio potencia punta (€/kW día)", "float"),
    "precio_potencia_valle": ("Precio potencia valle (€/kW día)", "float"),
    "consumo_m3": ("Consumo de agua (m³)", "float"),
    "importe_consumo": ("Importe del consumo de agua", "monetary"),
    "cuota_fija": ("Cuota de servicio fija", "monetary"),
    "cuotas_suplementarias": ("Cuotas suplementarias", "monetary"),
    "agua_caliente_m3": ("Agua caliente (m³)", "float"),
    "importe_agua_caliente": ("Importe del agua caliente", "monetary"),
    "calefaccion_kwh": ("Calefacción (kWh)", "float"),
    "importe_calefaccion": ("Importe de la calefacción", "monetary"),
    "refrigeracion_kwh": ("Refrigeración (kWh)", "float"),
    "importe_refrigeracion": ("Importe de la refrigeración", "monetary"),
}
EXTRA = {C_VERSION: "integer", C_MOTIVO: "string"}


class ErrorApi(Exception):
    pass


class Api:
    def __init__(self, url, token, dry):
        self.url, self.token, self.dry = url.rstrip("/"), token, dry

    def pedir(self, metodo, ruta, cuerpo=None):
        url = ruta if ruta.startswith("http") else f"{self.url}{ruta}"
        datos = json.dumps(cuerpo).encode() if cuerpo is not None else None
        req = urllib.request.Request(url, data=datos, method=metodo, headers={
            "Authorization": f"Token {self.token}",
            "Accept": "application/json; version=9",
            "Content-Type": "application/json"})
        ultimo = None
        for intento in range(3):
            try:
                with urllib.request.urlopen(req, timeout=20) as r:
                    return json.load(r)
            except urllib.error.HTTPError as e:
                if e.code < 500:
                    raise ErrorApi(f"{metodo} {ruta.split('?')[0]}: HTTP {e.code}") from None
                ultimo = f"HTTP {e.code}"
            except (urllib.error.URLError, TimeoutError) as e:
                ultimo = type(e).__name__
            time.sleep(2 ** intento)
        raise ErrorApi(f"{metodo} {ruta.split('?')[0]}: {ultimo}")

    def paginas(self, ruta):
        while ruta:
            r = self.pedir("GET", ruta)
            yield from r["results"]
            ruta = r.get("next")
            if ruta:  # solo ruta y consulta, siempre contra PAPERLESS_URL: el token no sale a otro host
                p = urllib.parse.urlsplit(ruta)
                ruta = f"{p.path}?{p.query}"

    def por_nombre(self, recurso, nombre, crear=None):
        q = urllib.parse.urlencode({"name__iexact": nombre})
        for x in self.paginas(f"/api/{recurso}/?{q}"):
            if x["name"].lower() == nombre.lower():
                return x["id"]
        if crear is None or self.dry:
            return None
        return self.pedir("POST", f"/api/{recurso}/", {"name": nombre, **crear})["id"]


def valor(tipo, v):
    if tipo == "monetary":
        return f"EUR{Decimal(v):.2f}"
    if tipo == "date":
        return v.isoformat()
    if tipo == "float":
        return float(v)
    return v


def aviso(msg):
    url = os.environ.get("NTFY_URL")
    if not url:
        return
    req = urllib.request.Request(url, data=msg.encode(), headers={
        "Title": "Facturas de suministros", "Priority": "3", "Tags": "warning"})
    try:
        urllib.request.urlopen(req, timeout=10).close()
    except Exception:
        pass


def copia_previa(doc):
    d = os.environ.get("BACKUP_DIR")
    if not d:
        return
    os.makedirs(d, mode=0o700, exist_ok=True)
    ruta = os.path.join(d, f"{doc['id']}-{int(time.time())}.json")
    with open(ruta, "w") as f:
        json.dump({"id": doc["id"], "tags": doc["tags"], "custom_fields": doc["custom_fields"]}, f)


def marcar_aviso(doc_id):
    """True la primera vez que se avisa de un documento sin procesar (marca en BACKUP_DIR/avisados)."""
    d = os.environ.get("BACKUP_DIR")
    if not d:
        return True
    os.makedirs(d, mode=0o700, exist_ok=True)
    ruta = os.path.join(d, f"avisado-{doc_id}")
    if os.path.exists(ruta):
        return False
    open(ruta, "w").close()
    return True


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--doc", type=int)
    ap.add_argument("--reprocess-unrecognized", action="store_true")
    a = ap.parse_args()

    lock = open(os.environ.get("LOCK_FILE", "/tmp/facturas-sync.lock"), "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        print("otra ejecución en curso")
        return 0

    with open(os.environ["PAPERLESS_TOKEN_FILE"]) as f:
        token = f.read().strip()
    api = Api(os.environ["PAPERLESS_URL"], token, a.dry_run)

    ids = {}
    for clave, (nombre, tipo) in CAMPOS.items():
        extra = {"data_type": tipo}
        ids[nombre] = api.por_nombre("custom_fields", nombre, extra)
    for nombre, tipo in EXTRA.items():
        ids[nombre] = api.por_nombre("custom_fields", nombre, {"data_type": tipo})
    t_no = api.por_nombre("tags", ETIQUETA_NO_RECONOCIDA, {})
    tipo_id = api.por_nombre("document_types", TIPO)
    lectores = {}
    for nombre, lector in extractor.LECTORES.items():
        corr_id = api.por_nombre("correspondents", nombre)
        if corr_id:
            lectores[corr_id] = lector
        else:
            print(f"aviso: no se ve el corresponsal {nombre}")
    if not (tipo_id and lectores):
        print("falta el tipo o el corresponsal")
        return 1

    def facturas(**extra):
        for corr_id in lectores:
            q = urllib.parse.urlencode({"document_type__id": tipo_id, "correspondent__id": corr_id,
                                        "page_size": 100, **extra})
            yield from api.paginas(f"/api/documents/?{q}")

    if a.doc:
        docs = [api.pedir("GET", f"/api/documents/{a.doc}/")]
    else:
        docs = facturas()

    propios = {ids[n] for n, _ in CAMPOS.values()} | {ids[C_MOTIVO]}  # campos que escribe el extractor
    fallos = ok = noreco = sin_cambio = 0
    for doc in docs:
        actuales = {c["field"]: c["value"] for c in doc["custom_fields"]}
        era_no = t_no in doc["tags"]
        if not a.doc and actuales.get(ids[C_VERSION]) == extractor.VERSION                 and not (era_no and a.reprocess_unrecognized):
            sin_cambio += 1
            continue
        lector = lectores.get(doc.get("correspondent"))
        if lector is None:
            print(f"doc {doc['id']}: corresponsal sin lector, no se toca")
            continue
        try:
            res = lector(doc.get("content") or "")
        except Exception:  # un documento raro no bloquea a los demás
            res = extractor.Resultado(motivo="E06-error-extractor")
        try:
            if res.motivo:
                noreco += 1
                print(f"doc {doc['id']}: no reconocida ({res.motivo})")
                if a.dry_run:
                    continue
                copia_previa(doc)
                fusion = dict(actuales)  # no se borra nada: puede haber datos puestos a mano
                fusion[ids[C_MOTIVO]] = res.motivo
                fusion[ids[C_VERSION]] = extractor.VERSION
                tags = list(dict.fromkeys(doc["tags"] + [t_no]))
                api.pedir("PATCH", f"/api/documents/{doc['id']}/", {
                    "tags": tags, "custom_fields": [{"field": k, "value": v} for k, v in fusion.items()]})
                if not era_no:
                    aviso(f"Factura no reconocida: documento {doc['id']}, motivo {res.motivo}")
            else:
                ok += 1
                print(f"doc {doc['id']}: ok ({len(res.campos)} campos)")
                if a.dry_run:
                    continue
                copia_previa(doc)
                # En una que estaba sin reconocer, lo que el extractor no encuentre puede ser manual
                quitar = {ids[C_MOTIVO]} if era_no else propios
                fusion = {k: v for k, v in actuales.items() if k not in quitar}
                for clave, v in res.campos.items():
                    nombre, tipo = CAMPOS[clave]
                    fusion[ids[nombre]] = valor(tipo, v)
                fusion[ids[C_VERSION]] = extractor.VERSION
                tags = [t for t in doc["tags"] if t != t_no]
                api.pedir("PATCH", f"/api/documents/{doc['id']}/", {
                    "tags": tags, "custom_fields": [{"field": k, "value": v} for k, v in fusion.items()]})
        except ErrorApi as e:
            fallos += 1
            print(f"doc {doc['id']}: error de API, no se toca ({e})")

    # Aviso si una factura lleva demasiado sin versión de extractor (la sincronización no avanza)
    if not a.doc and not a.dry_run:
        ahora = datetime.now(timezone.utc)
        for doc in facturas():
            act = {c["field"]: c["value"] for c in doc["custom_fields"]}
            if act.get(ids[C_VERSION]) is None:  # incluye las que fallan una y otra vez
                añadido = datetime.fromisoformat(doc["added"].replace("Z", "+00:00"))
                if (ahora - añadido).total_seconds() > MINUTOS_SIN_PROCESAR * 60:
                    if marcar_aviso(doc["id"]):
                        aviso(f"Documento {doc['id']} lleva más de {MINUTOS_SIN_PROCESAR} min sin procesar")

    print(f"ok={ok} no_reconocidas={noreco} sin_cambio={sin_cambio} errores={fallos}")
    return 1 if fallos else 0


if __name__ == "__main__":
    sys.exit(main())
