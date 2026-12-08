#!/bin/bash
# Copia el repo restic de vault (nas-01, solo lectura por SFTP) al HDD local de pve-main.
# La copia la tira pve-main con una clave SSH que solo permite leer: el NAS no puede
# borrarla aunque se comprometa. Misma contraseña que el repo de origen.
# Uso: restic-pull.sh [copy|check|forget]. Avisa a ntfy si falla (y del resultado del check).
# Instalado en pve-main como /usr/local/bin/restic-pull.sh; cron en restic-pull.cron.
# Configuración privada (no versionada): /etc/restic-pull.env (ver restic-pull.env.example)
set -uo pipefail
export HOME=/root

ENV_FILE="${ENV_FILE:-/etc/restic-pull.env}"
# shellcheck source=/dev/null
source "$ENV_FILE"   # NAS_HOST, NAS_REPO, SSH_KEY, NTFY_URL

export RESTIC_PASSWORD_FILE=/root/.restic-pass RESTIC_FROM_PASSWORD_FILE=/root/.restic-pass
export RESTIC_REPOSITORY=/mnt/backup-restic/vault
export RESTIC_FROM_REPOSITORY="sftp:root@${NAS_HOST}:${NAS_REPO}"
S="sftp.command=ssh -i ${SSH_KEY} -o IdentitiesOnly=yes -o BatchMode=yes -o ConnectTimeout=15 root@${NAS_HOST} -s sftp"
modo=${1:-copy}
aviso() { curl -s -m 10 -H "Priority: $1" -H "Tags: $2" -H "Title: $3" -d "$4" "$NTFY_URL" >/dev/null || true; }
exec 9>/run/restic-pull.lock
# forget y check (domingos) esperan a que acabe lo anterior en vez de saltarse la semana
espera=0; [ "$modo" = copy ] || espera=14400
flock -w "$espera" 9 || { echo "$(date -Is) ya hay una ejecución"; exit 0; }
echo "$(date -Is) inicio $modo"
if ! mountpoint -q /mnt/backup-restic; then
  aviso high warning "Copia local pve-main" "/mnt/backup-restic no está montado; no se copia"; exit 1
fi
# Misma retención que backup-offsite.sh: si aquí fuera más corta, copy volvería a traer lo borrado.
# Freno: si de una vez fuera a olvidar más de MAX_OLVIDAR snapshots, no toca nada y avisa. Protege
# de un NAS comprometido que meta snapshots falsos para que caduquen los buenos.
olvidar() {
  local n total=0 datos=(--tag nocturno --group-by host --keep-daily 30 --keep-weekly 12 --keep-monthly 6)
  local pbs=(--tag pbs --group-by host --keep-daily 7)
  for grupo in datos pbs; do
    local -n args=$grupo
    n=$(restic forget "${args[@]}" --dry-run --json |
      python3 -c 'import json,sys; print(sum(len(g["remove"] or []) for g in json.loads(sys.stdin.read() or "[]") or []))') || return 1
    total=$((total + n))
  done
  echo "snapshots que caducan: $total (máximo ${MAX_OLVIDAR:-20})"
  if [ "$total" -gt "${MAX_OLVIDAR:-20}" ]; then return 90; fi
  restic forget "${datos[@]}" && restic forget "${pbs[@]}" && nice -n 19 ionice -c3 restic prune
}
case $modo in
  copy)  nice -n 19 ionice -c3 restic copy --no-lock -o "$S"; rc=$? ;;
  check) nice -n 19 ionice -c3 restic check --read-data-subset=5%; rc=$? ;;
  forget) olvidar; rc=$? ;;
  *) echo "modo desconocido"; exit 2 ;;
esac
echo "$(date -Is) fin $modo rc=$rc"
if [ $rc -ne 0 ]; then aviso high warning "Copia local pve-main falló ($modo)" "restic $modo terminó con código $rc; ver /var/log/restic-pull.log en pve-main"; fi
[ "$modo" = check ] && [ $rc -eq 0 ] && aviso low white_check_mark "Copia local pve-main: check OK" "restic check del 5% sin errores"
exit $rc
