#!/usr/bin/env bash
# Volcado diario de la base de datos de Forgejo con `forgejo dump`, sin repositorios (viven en el NAS, con
# snapshots). Queda junto a los datos de Forgejo: entra en el backup de PBS y en la copia externa.
# Solo da el volcado por bueno, y borra los de más de 7 días, si el fichero se lee entero y lleva la base.
# Lo lanza forgejo-dump.timer; si falla, forgejo-dump-fallo.service avisa a ntfy.
set -euo pipefail

BACKUPS="${BACKUPS:-/opt/appdata/forgejo/config/backups}"   # dentro del contenedor: /data/backups
PARCIAL=forgejo-db-parcial.tar.gz
FINAL="forgejo-db-$(date +%F).tar.gz"

# Un volcado a medias, de ahora o de una ejecución cortada, no se guarda
limpiar() { rm -f "${BACKUPS:?}/${PARCIAL:?}"; }
trap limpiar EXIT
limpiar

docker exec -u git forgejo forgejo dump --skip-repository --skip-log --type tar.gz --file "/data/backups/$PARCIAL"

contenido=$(tar -tzf "$BACKUPS/$PARCIAL")
grep -qx 'forgejo-db.sql' <<<"$contenido" || { echo "el volcado no lleva forgejo-db.sql" >&2; exit 1; }

mv "$BACKUPS/$PARCIAL" "$BACKUPS/$FINAL"
find "${BACKUPS:?}" -maxdepth 1 -name 'forgejo-db-*.tar.gz' -mtime +7 -delete
echo "ok: $FINAL, $(stat -c %s "$BACKUPS/$FINAL") bytes"
