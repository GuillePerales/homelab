#!/usr/bin/env bash
# disco-host: resumen de uso de disco de un equipo del homelab, por SSH y de solo lectura.
# Uso: disco-host <alias-ssh> [ruta] [niveles]   (el alias es el de ~/.ssh/config)
#   disco-host nas-01                      sistemas de ficheros, ZFS, Docker y carpetas de /
#   disco-host nas-01 /mnt/tank/data 2     desglose de una ruta a 2 niveles
#   disco-host todos                       los equipos de HOSTS en ~/.config/disco-host.env
set -u

ENV_FILE="${ENV_FILE:-$HOME/.config/disco-host.env}"
# Configuración privada (no versionada): HOSTS="alias1 alias2 ..." (alias de ~/.ssh/config). Ver el .env.example
HOSTS=""
# shellcheck source=/dev/null
[[ -f $ENV_FILE ]] && source "$ENV_FILE"   # ver disco-host.env.example

uso() { sed -n '2,8p' "$0" | sed 's/^# \{0,1\}//'; echo "Equipos de 'todos': ${HOSTS:-(sin configurar: $ENV_FILE)}"; exit "${1:-0}"; }

[[ $# -lt 1 || $1 == -h || $1 == --help ]] && uso 0

if [[ $1 == todos ]]; then
  [[ -n $HOSTS ]] || { echo "HOSTS vacío: crea $ENV_FILE (ver disco-host.env.example)" >&2; exit 2; }
  for h in $HOSTS; do
    "$0" "$h" "${2:-/}" "${3:-1}"; echo
  done
  exit 0
fi

host=$1; ruta=${2:-/}; niveles=${3:-1}
[[ $niveles =~ ^[1-4]$ ]] || { echo "niveles debe ser 1-4" >&2; exit 2; }
[[ $ruta =~ ^[A-Za-z0-9_./@:+-]+$ ]] || { echo "ruta con caracteres no permitidos" >&2; exit 2; }

# Script remoto: solo lectura (df, zpool/zfs list, docker system df, du).
ssh -o BatchMode=yes -o ConnectTimeout=8 "$host" bash -s -- "$ruta" "$niveles" <<'REMOTO' || { echo "FALLO: no se pudo consultar $host" >&2; exit 1; }
ruta=$1; niveles=$2
echo "== $(hostname)  ($(date +%F\ %H:%M))"

echo; echo "-- Sistemas de ficheros"
df -hT -x tmpfs -x devtmpfs -x overlay -x squashfs -x efivarfs 2>/dev/null | awk 'NR==1 || $1 !~ /^boot-pool\/ROOT\//'

if command -v zpool >/dev/null; then
  echo; echo "-- Pools ZFS"
  zpool list -o name,size,alloc,free,cap,health 2>/dev/null
  echo; echo "-- Datasets (nivel 1, con snapshots)"
  zfs list -o space -d 1 2>/dev/null | grep -v '^boot-pool/ROOT'
fi

if command -v docker >/dev/null; then
  echo; echo "-- Docker"
  docker system df 2>/dev/null
fi

echo; echo "-- Carpetas más grandes de $ruta ($niveles nivel/es)"
du -xh --max-depth="$niveles" "$ruta" 2>/dev/null | sort -rh | head -25
REMOTO
