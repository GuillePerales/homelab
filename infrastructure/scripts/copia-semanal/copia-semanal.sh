#!/bin/bash
# Copia semanal de pve-lab: tira de pve-main el repo restic (SFTP de solo lectura) y el
# datastore de PBS (remoto con rol de lectura), limpia y verifica. pve-main no tiene acceso
# para escribir aquí. Avisa a ntfy del resultado; si todo va bien, da señal de vida a Gatus,
# que alerta cuando pasan 8 días sin ella.
# Lo lanza copia-semanal.timer (playbooks/copia-semanal.yml).
# Configuración privada (no versionada): /etc/copia-semanal.env
#   PVE_MAIN, SSH_KEY, NTFY_URL, GATUS_URL (URL del endpoint externo), GATUS_TOKEN
set -uo pipefail
export HOME=/root

ENV_FILE="${ENV_FILE:-/etc/copia-semanal.env}"
# shellcheck source=/dev/null
source "$ENV_FILE"

export RESTIC_PASSWORD_FILE=/root/.restic-pass RESTIC_FROM_PASSWORD_FILE=/root/.restic-pass
export RESTIC_REPOSITORY=/mnt/backup/restic
export RESTIC_FROM_REPOSITORY="sftp:copia-ro@${PVE_MAIN}:/mnt/backup-restic/vault"
SFTP="sftp.command=ssh -i ${SSH_KEY} -o IdentitiesOnly=yes -o BatchMode=yes -o ConnectTimeout=15 copia-ro@${PVE_MAIN} -s sftp"

aviso() { curl -s -m 10 -H "Priority: $1" -H "Tags: $2" -H "Title: $3" -d "$4" "$NTFY_URL" >/dev/null || true; }

fallos=()
paso() { # paso <nombre> <comando…>
  local nombre=$1
  shift
  echo "$(date -Is) == $nombre"
  "$@" || { echo "$(date -Is) $nombre falló"; fallos+=("$nombre"); return 1; }
}

# Misma retención que restic-pull.sh, con el mismo freno: si de una vez fuera a olvidar
# demasiados snapshots (origen manipulado), no toca nada.
olvidar() {
  local n total=0 datos=(--tag nocturno --group-by host --keep-daily 30 --keep-weekly 12 --keep-monthly 6)
  local pbs=(--tag pbs --group-by host --keep-daily 7)
  for grupo in datos pbs; do
    local -n args=$grupo
    n=$(restic forget "${args[@]}" --dry-run --json |
      python3 -c 'import json,sys; print(sum(len(g["remove"] or []) for g in json.loads(sys.stdin.read() or "[]") or []))') || return 1
    total=$((total + n))
  done
  echo "snapshots que caducan: $total (máximo ${MAX_OLVIDAR:-40})"
  [ "$total" -le "${MAX_OLVIDAR:-40}" ] || return 90
  restic forget "${datos[@]}" && restic forget "${pbs[@]}" && restic prune
}

limpiar_pbs() {
  proxmox-backup-manager prune-job run prune-root && proxmox-backup-manager prune-job run prune-lab
}

exec 9>/run/copia-semanal.lock
flock -n 9 || { echo "ya hay una copia en marcha"; exit 0; }

if ! mountpoint -q /mnt/backup; then
  aviso high warning "Copia semanal pve-lab" "/mnt/backup no está montado; no se copia"
  exit 1
fi

# Sin copia correcta no se limpia: la retención no debe correr sobre algo a medias
paso "restic copy" restic copy --no-lock -o "$SFTP" && paso "restic forget" olvidar
paso "restic check" restic check --read-data-subset=5%
paso "pbs pull" proxmox-backup-manager pull pve-main pve pve && paso "pbs prune" limpiar_pbs
paso "pbs gc" proxmox-backup-manager garbage-collection start pve
paso "pbs verify" proxmox-backup-manager verify pve --ignore-verified true --outdated-after 30

if [ "${#fallos[@]}" -gt 0 ]; then
  aviso high warning "Copia semanal pve-lab fallida" "Pasos con error: ${fallos[*]}. Ver: journalctl -u copia-semanal en pve-lab"
  exit 1
fi
aviso low white_check_mark "Copia semanal pve-lab correcta" "restic y PBS copiados y verificados. $(df -h --output=used,avail /mnt/backup | tail -1 | awk '{print $1" usados, "$2" libres"}')"
curl -fsS -m 10 -X POST -H "Authorization: Bearer ${GATUS_TOKEN}" "${GATUS_URL}?success=true" >/dev/null ||
  echo "$(date -Is) Gatus no ha recibido la señal"
