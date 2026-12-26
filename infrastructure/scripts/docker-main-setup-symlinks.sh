#!/bin/bash
# infrastructure/scripts/docker-main-setup-symlinks.sh
# Crea en docker-main el enlace /opt/appdata/<svc>/compose/docker-compose.yml al
# compose del repo (clon del NAS montado por NFS). El .env real va junto al enlace
# y los datos en /opt/appdata/<svc>/data (o config/). Los ficheros que el compose monta
# con ruta relativa (./fichero) también se enlazan: Compose los busca junto al enlace.
# Despliegue:
#   cd /opt/appdata/<svc>/compose && docker compose -p <svc> up -d
# Los servicios del rol compose_copia (diun) no van aquí: su compose es una copia.
# Gatus y Forgejo tienen aún un docker-compose.yml propio; Portainer vive en /opt/portainer.
# Una imagen construida aquí (build: .) necesita el Dockerfile como fichero normal, no enlace:
# BuildKit no lee un Dockerfile enlazado fuera del contexto. Se copia a mano (cambia poco).
# El clon del NAS se actualiza desde el NAS (el LXC no puede escribir en él):
#   git -C /mnt/vault/git-storage/homelab pull --ff-only https://github.com/GuillePerales/homelab.git main
GIT_ROOT="/mnt/nas/git-storage/homelab/services/docker-compose"
APPDATA_ROOT="/opt/appdata"

declare -A SERVICES=(
  ["agenda"]="cloud/agenda"
  ["paperless"]="cloud/paperless"
  ["salud"]="cloud/salud"
  ["finextract"]="cloud/finextract"
  ["homarr"]="monitoring/homarr"
  ["ntfy"]="monitoring/ntfy"
  ["seerr"]="media/seerr"
  ["woodpecker"]="devops/woodpecker"
)

# Ficheros montados con ruta relativa, además del compose
declare -A EXTRA_FILES=(
  ["agenda"]="agenda.py"
  ["salud"]="salud.py informe.py"
)

for svc in "${!SERVICES[@]}"; do
  target="${GIT_ROOT}/${SERVICES[$svc]}/docker-compose.yml"
  link="${APPDATA_ROOT}/${svc}/compose/docker-compose.yml"
  mkdir -p "${APPDATA_ROOT}/${svc}/compose"
  ln -sfn "$target" "$link"
  echo "✓ $link → $target"
  for f in ${EXTRA_FILES[$svc]:-}; do
    ln -sfn "${GIT_ROOT}/${SERVICES[$svc]}/$f" "${APPDATA_ROOT}/${svc}/compose/$f"
    echo "✓ ${APPDATA_ROOT}/${svc}/compose/$f"
  done
done
