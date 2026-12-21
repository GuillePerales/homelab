#!/usr/bin/env bash
# Apaga un nodo Proxmox a demanda cuando lleva un rato sin uso. Lo lanza un timer de systemd cada
# 5 minutos (playbooks/apagado-inactividad.yml), que escribe su configuración en el entorno.
#
# "En uso": hay /run/no-apagar, una VM o un LXC encendido, una tarea de Proxmox activa (copias y
# consolas web incluidas), la copia semanal, una conexión SSH (con o sin terminal), una sesión en la consola física,
# actividad reciente en la web o apt/dpkg en marcha. Si algo no se puede comprobar, no apaga.
#
# Tras INACTIVIDAD_MIN minutos sin uso avisa por ntfy y apaga en la pasada siguiente.
# Con WOL_IFAZ no apaga si luego no podría despertarse: la interfaz sin `Wake-on: g` o, con
# WOL_MODULO, un driver cargado que no es el de DKMS (p. ej. tras actualizar el kernel).
# Cancelar: touch /run/no-apagar (se borra solo al reiniciar).
# Con SIMULACRO=1 no avisa ni apaga: solo registra lo que haría (journalctl -t apagado-inactividad).
set -uo pipefail

NTFY_URL="${NTFY_URL:-}"
SIMULACRO="${SIMULACRO:-1}"
INACTIVIDAD_MIN="${INACTIVIDAD_MIN:-60}"
ARRANQUE_MIN="${ARRANQUE_MIN:-30}"
WEB_MIN="${WEB_MIN:-15}"
WOL_IFAZ="${WOL_IFAZ:-}"
WOL_MODULO="${WOL_MODULO:-}"
DIR_SYS="${DIR_SYS:-/sys}"
ESTADO="${ESTADO:-/run/apagado-inactividad}"
BLOQUEO="${BLOQUEO:-/run/no-apagar}"
LOG_WEB="${LOG_WEB:-/var/log/pveproxy/access.log}"
# Usuario de la API cuyas consultas no cuentan como uso: la monitorización no para nunca
WEB_IGNORAR="${WEB_IGNORAR:-prometheus@pve!exporter}"

registrar() { echo "$*"; }

avisar() { # título, mensaje
  if [[ $SIMULACRO == 1 || -z $NTFY_URL ]]; then
    registrar "aviso no enviado: $1: $2"
  elif ! curl -fsS -m 10 -H "Title: $1" -H "Priority: 2" -d "$2" "$NTFY_URL" >/dev/null; then
    registrar "ntfy no responde: $1: $2"
    return 1
  fi
}

reiniciar_cuenta() { rm -f "$ESTADO/desde" "$ESTADO/avisado"; }

# Escribe el motivo si el nodo está en uso. Devuelve 2 si algo no se puede comprobar.
en_uso() {
  local salida nodo

  [[ -e $BLOQUEO ]] && { echo "existe $BLOQUEO"; return 0; }

  salida="$(qm list)" || { echo "qm list falla"; return 2; }
  grep -qw running <<<"$salida" && { echo "hay VM encendidas"; return 0; }
  salida="$(pct list)" || { echo "pct list falla"; return 2; }
  grep -qw running <<<"$salida" && { echo "hay LXC encendidos"; return 0; }

  # oneshot: mientras corre está en "activating", no en "active"
  salida="$(systemctl show -P ActiveState copia-semanal.service)" || { echo "systemctl falla"; return 2; }
  [[ $salida == activ* ]] && { echo "copia semanal en marcha"; return 0; }

  nodo="$(hostname -s)" || { echo "hostname falla"; return 2; }
  salida="$(pvesh get "/nodes/$nodo/tasks" --source active --output-format json)" ||
    { echo "no se pueden leer las tareas de Proxmox"; return 2; }
  [[ "$(tr -d '[:space:]' <<<"$salida")" != "[]" ]] && { echo "hay tareas de Proxmox activas"; return 0; }

  salida="$(ss -Htn state established '( sport = :22 )')" || { echo "ss falla"; return 2; }
  [[ -n $salida ]] && { echo "hay conexiones SSH"; return 0; }

  pgrep -x login >/dev/null && { echo "hay una sesión en consola"; return 0; }
  pgrep -x 'apt|apt-get|dpkg' >/dev/null && { echo "apt o dpkg en marcha"; return 0; }

  # Una pestaña de la web abierta consulta sin parar: cuenta como uso a propósito
  if [[ -e $LOG_WEB ]]; then
    local corte
    corte="$(date -d "-$WEB_MIN min" +%Y%m%d%H%M%S)" || { echo "date falla"; return 2; }
    # Cada línea lleva el usuario en $3 y la fecha en $4: [dd/mm/aaaa:HH:MM:SS
    salida="$(awk -v corte="$corte" -v ignorar="$WEB_IGNORAR" '
      $3 != ignorar {
        split(substr($4, 2), f, "[/:]")
        if (f[3] f[2] f[1] f[4] f[5] f[6] >= corte) n++
      }
      END { print n + 0 }' "$LOG_WEB")" || { echo "no se puede leer $LOG_WEB"; return 2; }
    if ((salida > 0)); then
      echo "actividad en la web en los últimos $WEB_MIN min"
      return 0
    fi
  fi
  return 1
}

# Devuelve 1 y escribe el motivo si el nodo no se podría despertar por Wake-on-LAN.
wol_listo() {
  local salida ruta cargada disco

  [[ -z $WOL_IFAZ ]] && return 0
  salida="$(ethtool "$WOL_IFAZ")" || { echo "ethtool $WOL_IFAZ falla"; return 1; }
  grep -Eq '^[[:space:]]*Wake-on: g$' <<<"$salida" || { echo "$WOL_IFAZ no está en Wake-on: g"; return 1; }

  [[ -z $WOL_MODULO ]] && return 0
  ruta="$(modinfo -n "$WOL_MODULO")" || { echo "modinfo $WOL_MODULO falla"; return 1; }
  [[ $ruta == */updates/dkms/* ]] || { echo "el módulo $WOL_MODULO no es el de DKMS"; return 1; }
  disco="$(modinfo -F srcversion "$WOL_MODULO")" || { echo "modinfo $WOL_MODULO falla"; return 1; }
  cargada="$(cat "$DIR_SYS/module/$WOL_MODULO/srcversion")" || { echo "$WOL_MODULO no está cargado"; return 1; }
  [[ -n $cargada && $cargada == "$disco" ]] || { echo "el $WOL_MODULO cargado no es el de DKMS"; return 1; }
}

main() {
  local ahora encendido motivo rc desde

  mkdir -p "$ESTADO" || exit 1
  ahora="$(date +%s)"
  read -r encendido _ </proc/uptime
  encendido="${encendido%.*}"
  if ((encendido < ARRANQUE_MIN * 60)); then
    reiniciar_cuenta
    registrar "arrancado hace menos de $ARRANQUE_MIN min"
    return 0
  fi

  motivo="$(en_uso)"
  rc=$?
  if ((rc == 2)); then
    reiniciar_cuenta
    registrar "no se puede comprobar: $motivo"
    if [[ ! -e $ESTADO/error-avisado ]]; then
      avisar "$(hostname -s): apagado automatico parado" "No se puede comprobar si esta en uso: $motivo. No se apagara."
      touch "$ESTADO/error-avisado"
    fi
    return 0
  fi
  rm -f "$ESTADO/error-avisado"
  if ((rc == 0)); then
    reiniciar_cuenta
    registrar "en uso: $motivo"
    return 0
  fi

  [[ -s $ESTADO/desde ]] || echo "$ahora" >"$ESTADO/desde"
  desde="$(<"$ESTADO/desde")"
  if ((ahora - desde < INACTIVIDAD_MIN * 60)); then
    registrar "sin uso desde hace $(((ahora - desde) / 60)) min"
    return 0
  fi

  if ! motivo="$(wol_listo)"; then
    rm -f "$ESTADO/avisado"
    registrar "no se apaga: $motivo"
    if [[ ! -e $ESTADO/wol-avisado ]] &&
      avisar "$(hostname -s): no se apaga, sin Wake-on-LAN" "Sin uso, pero no se podria despertar: $motivo."; then
      touch "$ESTADO/wol-avisado"
    fi
    return 0
  fi
  rm -f "$ESTADO/wol-avisado"

  if [[ ! -e $ESTADO/avisado ]]; then
    avisar "$(hostname -s): se apagara en 5 minutos" "Sin uso desde hace $INACTIVIDAD_MIN min. Para cancelarlo: touch $BLOQUEO"
    touch "$ESTADO/avisado"
    registrar "aviso de apagado; se apaga en la siguiente pasada"
    return 0
  fi

  if [[ $SIMULACRO == 1 ]]; then
    registrar "SIMULACRO: aquí se apagaría"
    reiniciar_cuenta
    return 0
  fi
  registrar "apagando por inactividad"
  systemctl poweroff
}

main "$@"
