#!/usr/bin/env bash
# Exportación nocturna de Paperless-ngx a documents/paperless/export (NAS), antes de la copia a Proton (04:30).
# El exportador deja los documentos originales, sus metadatos y la base de datos en un formato que se restaura
# con document_importer en una instancia vacía. Avisa a ntfy si falta el montaje del NAS o si algo falla,
# y deja una marca con la fecha del último éxito en /var/lib/paperless-export/ultimo-ok y en el textfile
# collector de node_exporter: si pasan más de 26 h sin éxito, avisa Prometheus (ExportacionPaperlessAtrasada).
# Configuración privada: /etc/paperless-export.env, con permisos 600 (NTFY_URL con el topic y
# PAPERLESS_EXPORT_PASSPHRASE). Lo lanza paperless-export.timer.
# La frase cifra las contraseñas de las cuentas de correo y los tokens, que si no van en claro en manifest.json;
# los documentos no se cifran. Para restaurar: document_importer ../export --passphrase '<frase>'
set -euo pipefail

ENV_FILE="${ENV_FILE:-/etc/paperless-export.env}"
# shellcheck source=/dev/null
source "$ENV_FILE"   # NTFY_URL=http://<ip-de-ntfy>/homelab-alertas

BASE=/mnt/nas/paperless
STATE=/var/lib/paperless-export
TEXTFILE_DIR="${TEXTFILE_DIR:-/var/lib/node_exporter/textfile}"
mkdir -p "$STATE"

aviso() { curl -s -m 10 -H "Priority: $1" -H "Tags: $2" -H "Title: $3" -d "$4" "$NTFY_URL" >/dev/null || true; }
fallo() { aviso 4 rotating_light "Exportación de Paperless fallida" "Falló en el paso «${PASO:-?}». Log: journalctl -u paperless-export en docker-main."; }
trap fallo ERR

PASO="frase de cifrado"
[ -n "${PAPERLESS_EXPORT_PASSPHRASE:-}" ] || { echo "falta PAPERLESS_EXPORT_PASSPHRASE en $ENV_FILE"; false; }

PASO="centinela del montaje"
# Con nofail el CT vería un directorio vacío del disco si el NFS no está: sin centinela no se exporta
[ -e "$BASE/.nas-montado" ] || { echo "falta $BASE/.nas-montado"; false; }
findmnt -n -T "$BASE" -o FSTYPE | grep -q '^nfs' || { echo "$BASE no es NFS"; false; }

PASO="contenedores en marcha"
for c in paperless-ngx paperless-db paperless-broker; do
  [ "$(docker inspect -f '{{.State.Running}}' "$c")" = true ] || { echo "$c parado"; false; }
done

PASO="cola de consumo vacía"
# Medios y base deben coincidir: se espera a que no haya tareas en curso ni ficheros por consumir (máx. 15 min)
for i in $(seq 1 90); do
  en_curso=$(docker exec paperless-db psql -U paperless -d paperless -Atc \
    "select count(*) from documents_paperlesstask where status in ('PENDING','STARTED')")
  por_consumir=$(find "$BASE/consume" -type f ! -name '.*' | wc -l)
  [ "$en_curso" = 0 ] && [ "$por_consumir" = 0 ] && break
  [ "$i" = 90 ] && { echo "cola no vacía: $en_curso en curso, $por_consumir por consumir"; false; }
  sleep 10
done

PASO="document_exporter"
docker exec paperless-ngx document_exporter ../export --delete --no-thumbnail --no-progress-bar \
  --passphrase "$PAPERLESS_EXPORT_PASSPHRASE"

PASO="comprobar el resultado"
# manifest.json lo reescribe el exportador cada vez: debe ser de esta ejecución
[ -n "$(find "$BASE/export/manifest.json" -mmin -30 2>/dev/null)" ] || { echo "manifest.json no es reciente"; false; }
docs=$(docker exec paperless-db psql -U paperless -d paperless -Atc "select count(*) from documents_document")
ficheros=$(find "$BASE/export" -type f ! -name 'manifest.json' ! -name 'metadata.json' | wc -l)
echo "exportados: $docs documentos en la base, $ficheros ficheros en export/"

PASO="marca de éxito"
date -Is > "$STATE/ultimo-ok"
echo "documentos=$docs ficheros=$ficheros" >> "$STATE/ultimo-ok"

PASO="métrica para Prometheus"
# Se escribe aparte y se renombra: node_exporter no debe leer el fichero a medias
tmp=$(mktemp "$TEXTFILE_DIR/.paperless_export.XXXXXX")
echo "paperless_export_ultimo_exito_timestamp_seconds $(date +%s)" > "$tmp"
chmod 644 "$tmp"
mv "$tmp" "$TEXTFILE_DIR/paperless_export.prom"
echo "ok"
