#!/usr/bin/env bash
# Copia externa del homelab, desde nas-01: restic a un repo local en el pool de SSD y
# después rclone sync de ese repo a Proton Drive. Restic directo contra Proton se
# atascaba: tras un 502 el fichero queda a medias en Proton (422) y la copia aborta.
# Así restic nunca falla por la red y la subida se puede reintentar sin romper el repo.
# La lanza cada noche un cron de TrueNAS y avisa a ntfy del resultado.
# Configuración privada (no versionada): /mnt/vault/secrets/backup-offsite.env
set -euo pipefail

ENV_FILE="${ENV_FILE:-/mnt/vault/secrets/backup-offsite.env}"
# shellcheck source=/dev/null
source "$ENV_FILE"   # RESTIC_REPOSITORY (local), RCLONE_DEST, RESTIC_PASSWORD_FILE, NTFY_URL, NTFY_TOPIC, DOCKER_MAIN_SSH, DOCKER_MAIN_KEY

export RESTIC_REPOSITORY RESTIC_PASSWORD_FILE
export RESTIC_CACHE_DIR=/mnt/vault/cache/restic
# rclone propio, por delante del de TrueNAS: el del sistema (1.67.0, en /usr de solo lectura)
# arrastra fallos del backend de Proton que las versiones ≥1.75.1 mejoran (reintentos,
# subidas corruptas tras un reintento). Se instala a mano en RCLONE_DIR, que sobrevive a
# las actualizaciones de TrueNAS: zip de downloads.rclone.org/vX.Y.Z/ comprobado contra su
# SHA256SUMS e `install -m 0755 rclone "$RCLONE_DIR/"`. Si no existe, se usa el del sistema.
RCLONE_DIR="${RCLONE_DIR:-/mnt/vault/cache/bin}"
if [ -x "$RCLONE_DIR/rclone" ]; then export PATH="$RCLONE_DIR:$PATH"; fi
SCRIPT_DIR="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"
STAGING=/mnt/vault/cache/backup-staging
LOG=/var/log/backup-offsite.log

PATHS=(
  /mnt/tank/media/photos        # Immich: originales y volcados diarios de su BD (backups/)
  /mnt/tank/media/videos        # vídeos familiares: imágenes de los DVD y ficheros (y luego los másteres)
  /mnt/tank/media/ebooks        # biblioteca de Calibre (2 GB); sin esto no estaba en ninguna copia
  /mnt/vault/documents
  /mnt/vault/git-storage
  /mnt/vault/secrets
  /mnt/vault/apps               # configuración y BDs de los servicios de docker-nas
  /mnt/tank/backups             # k3s, arr, configs y bases de datos; el datastore de PBS va excluido
  "$STAGING"                    # /opt/appdata de docker-main, traído por SSH
)
notify() {  # notify <prioridad> <etiquetas> <título> <mensaje>
  curl -s -m 10 -H "Priority: $1" -H "Tags: $2" -H "Title: $3" -d "$4" \
    "$NTFY_URL/$NTFY_TOPIC" >/dev/null || true
}

fail() {
  notify 4 rotating_light "Backup externo fallido" \
    "La copia a Proton Drive ha fallado en el paso «${STEP:-?}». Log: $LOG en nas-01."
}
# Al salir con error, y no con «trap … ERR»: ese no se hereda dentro de las funciones y un
# fallo del forget del domingo o de la segunda subida se quedaba sin aviso.
al_salir() {
  local salida=$?
  [ "$salida" -eq 0 ] || fail
}
trap al_salir EXIT

# Vigilante de temperatura: uno de los SSD de vault va en una bahía con poco aire y llegó
# a 67 °C con la primera copia. Si alguno pasa de TEMP_PAUSE, el proceso se congela
# (SIGSTOP) y sigue (SIGCONT) cuando bajan de TEMP_RESUME. Se puede ajustar en el .env.
read -ra TEMP_DISKS <<<"${TEMP_DISKS:-/dev/sda /dev/sdb}"
TEMP_PAUSE="${TEMP_PAUSE:-58}"
TEMP_RESUME="${TEMP_RESUME:-48}"
# El SSD se calienta y enfría en segundos (57 → 46 °C en 30 s): sin una pausa mínima el proceso
# alternaba pausa y reanudación cada medio minuto y mandaba un aviso por ciclo (301 el 2026-12-11).
# Solo avisa la primera pausa de cada paso; el resumen sale al terminar.
TEMP_MIN_PAUSA="${TEMP_MIN_PAUSA:-180}"

max_temp() {
  local d t m=0
  for d in "${TEMP_DISKS[@]}"; do
    t=$(smartctl -A "$d" 2>/dev/null | awk '$1 == 194 {print $10}')
    [ "${t:-0}" -gt "$m" ] && m=$t
  done
  echo "$m"
}

with_temp_guard() {  # with_temp_guard <comando…>
  "$@" &
  local pid=$! paused=0 t desde=0 pausas=0 segundos=0
  while kill -0 "$pid" 2>/dev/null; do
    sleep 30
    t=$(max_temp)
    if [ "$paused" = 0 ] && [ "$t" -ge "$TEMP_PAUSE" ]; then
      kill -STOP "$pid" && paused=1 && desde=$SECONDS && pausas=$((pausas + 1))
      echo "$(date -Is) pausa: SSD a $t °C"
      [ "$pausas" -eq 1 ] && notify 3 thermometer "Backup externo en pausa" \
        "Un SSD de vault está a $t °C. La copia sigue cuando baje de $TEMP_RESUME °C (y tras $TEMP_MIN_PAUSA s como mínimo)."
    elif [ "$paused" = 1 ] && [ "$t" -le "$TEMP_RESUME" ] && [ $((SECONDS - desde)) -ge "$TEMP_MIN_PAUSA" ]; then
      kill -CONT "$pid" && paused=0 && segundos=$((segundos + SECONDS - desde))
      echo "$(date -Is) sigue: SSD a $t °C"
    fi
  done
  [ "$paused" = 1 ] && segundos=$((segundos + SECONDS - desde))
  [ "$pausas" -gt 1 ] && notify 2 thermometer "Backup externo: resumen de pausas" \
    "$pausas pausas por temperatura, $((segundos / 60)) min en pausa."
  wait "$pid"
}

# Vigilante de atascos: a veces una petición a Proton se queda colgada sin error y rclone
# espera para siempre (el 2026-10-24 estuvo 2 h quieta en el 69 %; el 2026-10-25, 9 h en
# el 58 % tras un 502). Si en STALL_MIN minutos no avanza, se corta y se relanza; sync sigue
# por donde iba. El avance se pregunta a rclone por su interfaz de control (bytes subidos,
# ficheros comprobados o transferidos y errores): los bytes leídos del proceso no valen,
# porque cuentan también lo que llega por la red y una conexión colgada sigue recibiendo.
STALL_MIN="${STALL_MIN:-15}"
UPLOAD_ATTEMPTS="${UPLOAD_ATTEMPTS:-5}"
RC_ADDR="${RC_ADDR:-127.0.0.1:5572}"

rclone_progress() {  # suma de contadores de rclone; vacío si no responde (al arrancar o al acabar)
  rclone rc --url "http://$RC_ADDR" core/stats 2>/dev/null | python3 -c '
import sys, json
s = json.load(sys.stdin)
print(sum(s.get(k, 0) for k in ("bytes", "checks", "transfers", "errors")))' 2>/dev/null || true
}

with_stall_guard() {  # with_stall_guard <comando de rclone…> (se le añade --rc)
  local try pid last now quiet
  for try in $(seq 1 "$UPLOAD_ATTEMPTS"); do
    "$@" --rc --rc-addr "$RC_ADDR" --rc-no-auth &
    pid=$! last=-1 quiet=0
    while kill -0 "$pid" 2>/dev/null; do
      sleep 60
      now=$(rclone_progress || true)   # con set -e, una consulta fallida no debe tumbar la copia
      if [ -z "$now" ] || [ "$now" != "$last" ]; then quiet=0 last=${now:--1}; else quiet=$((quiet + 1)); fi
      if [ "$quiet" -ge "$STALL_MIN" ]; then
        echo "$(date -Is) atascada $STALL_MIN min: se corta (intento $try de $UPLOAD_ATTEMPTS)"
        kill "$pid" 2>/dev/null || true; sleep 10; kill -9 "$pid" 2>/dev/null || true
        break
      fi
    done
    [ "$quiet" -ge "$STALL_MIN" ] && continue
    wait "$pid"; return
  done
  echo "$(date -Is) la subida se atascó en los $UPLOAD_ATTEMPTS intentos"
  return 1
}

# Una sola ejecución a la vez: la primera subida dura horas
exec 9>/run/backup-offsite.lock
if ! flock -n 9; then
  echo "$(date -Is) ya hay una copia en marcha" >>"$LOG"
  notify 3 warning "Backup externo saltado" \
    "La copia anterior sigue en marcha y la de ahora no se ejecuta. Log: $LOG en nas-01."
  exit 0
fi

exec >>"$LOG" 2>&1
echo "=== $(date -Is) inicio ($(rclone version 2>/dev/null | head -1))"

STEP="appdata de docker-main"
mkdir -p "$STAGING" "$RESTIC_CACHE_DIR"
# La clave solo puede ejecutar el tar (command= en authorized_keys de docker-main)
# tar sale con 1 si un fichero cambia mientras lo lee (un servicio escribiendo): el archivo
# está entero, así que se avisa y se sigue en vez de dejar la noche sin copia (2026-12-26).
# Cualquier otro código (2 de tar, 255 de ssh) o un fallo de gunzip abortan.
vivo=0
set +e
ssh -i "$DOCKER_MAIN_KEY" -o BatchMode=yes -o ConnectTimeout=15 \
  -o UserKnownHostsFile="$(dirname "$DOCKER_MAIN_KEY")/known_hosts" "$DOCKER_MAIN_SSH" \
  | gunzip >"$STAGING/docker-main-appdata.tar.tmp"
estados=("${PIPESTATUS[@]}")
set -e
[ "${estados[1]}" = 0 ] || exit "${estados[1]}"
case "${estados[0]}" in
  0) ;;
  1) vivo=1; echo "$(date -Is) appdata de docker-main: algún fichero cambió mientras se copiaba; se sigue" ;;
  *) exit "${estados[0]}" ;;
esac
mv "$STAGING/docker-main-appdata.tar.tmp" "$STAGING/docker-main-appdata.tar"
# Sin comprimir: un .tar.gz cambia entero cada noche y restic no puede deduplicarlo
# (1,4 GB nuevos al día por 230 MB de cambios). Restic ya comprime por su cuenta.
rm -f "$STAGING/docker-main-appdata.tar.gz"

STEP="restic backup"
# Límite de escritura en el repo local (KiB/s): a ~11 MB/s el SSD caliente se quedó en 52 °C
# Código 3 = snapshot guardado pero con ficheros que no se pudieron leer (p. ej. chunks que
# la recolección de basura de PBS borra mientras restic los lee, 2026-11-19). El snapshot
# vale: se sigue con check y subida y se avisa de que quedó incompleto. Otro código aborta.
incompleto=0
copiar() {  # copiar <etiqueta> <rutas…>
  local etiqueta=$1 rc=0
  shift
  # group-by: el snapshot padre se busca por etiqueta, aunque cambien las rutas
  with_temp_guard nice -n 19 ionice -c3 restic backup --exclude-file "$SCRIPT_DIR/excludes.txt" \
    --limit-upload "${RESTIC_LIMIT_UPLOAD:-10240}" --group-by host,tags --tag "$etiqueta" "$@" || rc=$?
  if [ "$rc" = 3 ]; then
    incompleto=1
    echo "$(date -Is) restic ($etiqueta): snapshot guardado con ficheros sin leer (código 3); se sigue"
  elif [ "$rc" != 0 ]; then
    return "$rc"   # sale con error y avisa con el STEP en curso
  fi
}
copiar nocturno "${PATHS[@]}"

STEP="restic forget"
# group-by host y no por rutas (lo normal en restic): los snapshots «nocturno» anteriores al
# 2026-12-09, que aún llevan PBS dentro, caducan junto a los nuevos. Por rutas formarían un
# grupo sin altas y no caducarían nunca. La misma retención, en restic-pull.sh.
restic forget --tag nocturno --group-by host --keep-daily 30 --keep-weekly 12 --keep-monthly 6
# Snapshots «pbs» anteriores al 2026-12-16 (ya no se crean): se conservan los 7 últimos hasta
# reescribir el historial
restic forget --tag pbs --group-by host --keep-daily 7
if [ "$(date +%u)" = 7 ]; then
  # Poda semanal: es local, pero los paquetes reescritos hay que volver a subirlos
  with_temp_guard restic prune --limit-upload "${RESTIC_LIMIT_UPLOAD:-10240}"
fi

STEP="restic check"
# Cada noche, antes de subir: estructura e índices del repo (rápido, no lee los datos). Si
# falla, el script aborta aquí y no replica en Proton un repo dañado. El día 1, además,
# se leen y verifican el 10 % de los datos.
if [ "$(date +%d)" = 01 ]; then
  restic check --read-data-subset=10%
else
  restic check
fi

STEP="subida a Proton Drive"
# Un fichero cada vez y con reintentos: Proton responde con 502 sueltos. Los paquetes de
# restic no cambian una vez escritos, así que cada noche solo sube lo nuevo.
# max-delete: la poda semanal borra paquetes viejos de verdad, pero un repo local vacío o
# dañado haría que el sync vaciara también Proton; por encima de ese número aborta (tras
# subir, por --delete-after) y avisa. 2000 deja pasar la poda normal, que cada domingo suelta
# una semana de PBS (~14 GB, unos 900 paquetes más los reescritos). Para una poda grande, subir PROTON_MAX_DELETE en el .env.
# replace-existing-draft: si una subida anterior dejó el fichero a medias, se reemplaza.
upload_proton() {  # upload_proton [args extra de rclone, p. ej. --exclude]
  with_stall_guard nice -n 19 ionice -c3 rclone sync "$RESTIC_REPOSITORY" "$RCLONE_DEST" \
    --transfers 1 --checkers 2 --retries "${PROTON_RETRIES:-3}" --retries-sleep 30s \
    --low-level-retries 20 --protondrive-replace-existing-draft --stats 10m --stats-one-line -v \
    --delete-after --max-delete "${PROTON_MAX_DELETE:-2000}" "$@"
}
pendientes=()
log_start=$(wc -l <"$LOG")
if ! upload_proton; then
  # Tras un 400 o 502 suelto, Proton deja el fichero como borrador roto y todos los
  # reintentos dan 422 «ya existe» sobre él (2026-10-28, 10-30, 11-01 y 11-02: ~2 h
  # perdidas y fallo de la noche). Se borra solo ese borrador remoto, que la copia local
  # sigue teniendo, y se vuelve a subir una vez.
  mapfile -t rotos < <(tail -n +"$((log_start + 1))" "$LOG" \
    | sed -nE 's/.* ERROR : ([^ ]+): Failed to copy: (400|422|502).*/\1/p' | sort -u)
  [ "${#rotos[@]}" -gt 0 ] || false
  excluir=()
  for f in "${rotos[@]}"; do
    echo "$(date -Is) borrando el borrador roto en Proton: $f"
    # 2026-11-08: a veces Proton da 422 «ya existe» al subir y «no encontrado» al borrar
    # el mismo fichero (borrador invisible). Ese paquete se salta esta noche para que el
    # resto suba, y se reintenta la siguiente; el aviso final lo lista.
    if ! rclone deletefile "$RCLONE_DEST/$f"; then
      pendientes+=("$f")
      excluir+=(--exclude "/$f")
    fi
  done
  upload_proton "${excluir[@]}"
fi

STEP="comprobación de Proton Drive"
if [ "$(date +%d)" = 01 ]; then
  # Mismos ficheros y tamaños en los dos lados (no descarga el contenido)
  rclone check "$RESTIC_REPOSITORY" "$RCLONE_DEST" --size-only --one-way
fi

STEP="tamaño en Proton Drive"
# Cuánto ocupa la copia en Proton, medido con la misma sesión que la subida (un login manual
# con 2FA desde fuera del script falla). Solo lectura: los domingos, ya hecha la poda semanal,
# y el día 1 junto a la comprobación. Dentro de un if, para que un fallo no tumbe la copia.
if [ "$(date +%u)" = 7 ] || [ "$(date +%d)" = 01 ]; then
  if tam=$(rclone size "$RCLONE_DEST" --json 2>>"$LOG"); then
    bytes=$(printf '%s' "$tam" | sed -nE 's/.*"bytes": ?([0-9]+).*/\1/p')
    echo "$(date -Is) tamaño en Proton: ${bytes:-?} bytes ($(awk -v b="${bytes:-0}" 'BEGIN {printf "%.1f GiB", b / 2^30}'))"
  else
    echo "$(date -Is) no se pudo medir el tamaño en Proton (no afecta a la copia)"
  fi
fi

STEP="resumen"
SUMMARY=$(restic stats latest --tag nocturno --mode raw-data 2>/dev/null | awk '/Total Size/ {print $3, $4}' || true)
if [ "${#pendientes[@]}" -gt 0 ]; then
  notify 3 warning "Backup externo incompleto" "Copia local correcta, pero Proton rechaza ${#pendientes[@]} paquete(s) (borrador invisible): ${pendientes[*]}. Se reintentan la próxima noche."
  echo "$(date -Is) paquetes pendientes en Proton: ${pendientes[*]}"
elif [ "$incompleto" = 1 ]; then
  notify 3 warning "Backup externo incompleto" "Subida a Proton terminada, pero restic no pudo leer algunos ficheros (ver «error:» en $LOG). Último snapshot: ${SUMMARY:-?}."
elif [ "$vivo" = 1 ]; then
  notify 2 warning "Backup externo correcto, con un aviso" "Copia y subida terminadas, pero algún fichero de docker-main cambió mientras se copiaba (ver «file changed» en $LOG). Último snapshot: ${SUMMARY:-?}."
else
  notify 1 white_check_mark "Backup externo correcto" "Copia local y subida a Proton Drive terminadas. Último snapshot: ${SUMMARY:-?}."
fi
echo "=== $(date -Is) fin"
