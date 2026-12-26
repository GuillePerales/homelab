#!/usr/bin/env bash
# Pone al día la copia de respaldo del vault en nas-01 con `git pull --ff-only` y avisa a ntfy
# si falla. La copia no se edita: si alguien la toca y choca, el pull falla sin pisar nada.
# La lanza cada noche un cron de TrueNAS, antes de backup-offsite. Ver README.md.
set -uo pipefail

REPO="${REPO:-/mnt/vault/documents/personal/vault}"
KEY_DIR="${KEY_DIR:-/mnt/vault/secrets/vault-pull}"   # clave (solo lectura) y known_hosts
ENV_FILE="${ENV_FILE:-/mnt/vault/secrets/infra-config-backup.env}"   # solo NTFY_URL y NTFY_TOPIC
LOG="${LOG:-/var/log/vault-pull.log}"

# git corre como el dueño de la copia: como root dejaría ficheros que Syncthing y SMB no podrían tocar
owner=$(stat -c %u "$REPO") || owner=""
group=$(stat -c %g "$REPO") || group=""
as_owner=()
if [ "$(id -u)" = "0" ] && [ -n "$owner" ] && [ "$owner" != "0" ]; then
  as_owner=(setpriv --reuid="$owner" --regid="$group" --clear-groups)
fi

# Sin hooks: el repo trae core.hookspath y aquí no debe ejecutarse nada suyo.
# insteadOf usa la clave SSH sin cambiar la configuración de la copia.
if out=$("${as_owner[@]}" env HOME=/tmp \
    GIT_SSH_COMMAND="ssh -i $KEY_DIR/clave -o IdentitiesOnly=yes -o BatchMode=yes -o ConnectTimeout=15 -o UserKnownHostsFile=$KEY_DIR/known_hosts" \
    git -C "$REPO" -c core.hooksPath=/dev/null -c 'url.git@github.com:.insteadOf=https://github.com/' \
    pull --ff-only origin main 2>&1); then
  echo "$(date -Is) ok: $(tail -n 1 <<<"$out")" >>"$LOG"
  exit 0
fi

echo "$(date -Is) FALLO: $out" >>"$LOG"
# shellcheck source=/dev/null
source "$ENV_FILE"
curl -s -m 10 -H "Priority: 3" -H "Tags: warning" -H "Title: vault-pull: la copia del NAS no se actualiza" \
  -d "$(tail -n 4 <<<"$out")" "$NTFY_URL/$NTFY_TOPIC" >/dev/null || true
exit 1
