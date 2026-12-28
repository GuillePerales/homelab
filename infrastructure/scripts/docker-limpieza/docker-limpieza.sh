#!/usr/bin/env bash
# Limpieza semanal de Docker en nas-01, el equivalente al timer docker-limpieza de los LXC:
# imágenes sin contenedor y caché de build con más de una semana. Nunca contenedores ni
# volúmenes. La lanza un cron de TrueNAS. Ver README.md.
set -uo pipefail

UNTIL="${UNTIL:-168h}"
ENV_FILE="${ENV_FILE:-/mnt/vault/secrets/infra-config-backup.env}"   # solo NTFY_URL y NTFY_TOPIC
LOG="${LOG:-/var/log/docker-limpieza.log}"

if out=$(docker image prune -af --filter "until=$UNTIL" 2>&1 &&
    docker builder prune -f --filter "until=$UNTIL" 2>&1); then
  echo "$(date -Is) ok: $(grep -i '^total' <<<"$out" | tr '\n' ' ')" >>"$LOG"
  exit 0
fi

echo "$(date -Is) FALLO: $out" >>"$LOG"
# shellcheck source=/dev/null
source "$ENV_FILE"
curl -s -m 10 -H "Priority: 3" -H "Tags: warning" -H "Title: docker-limpieza: fallo en el NAS" \
  -d "$(tail -n 4 <<<"$out")" "$NTFY_URL/$NTFY_TOPIC" >/dev/null || true
exit 1
