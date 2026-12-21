#!/usr/bin/env bash
# Lanza tofu con un token y la frase del estado de infrastructure/secrets/opentofu.yaml
# descifrados al vuelo.
# Uso: PROXMOX_VE_ENDPOINT=https://<nodo>:8006 ./tofu.sh plan|apply <subcomando de tofu> [args]
#   plan  -> token de solo lectura (opentofu@pve!plan)
#   apply -> token de escritura (opentofu@pve!apply)
# Y antes de cada apply, en la rama de la PR:
#   ./tofu.sh pr -> plan con el token de escritura y resumen sin valores en la PR
set -euo pipefail
cd "$(dirname "$0")"
mode=${1:?plan, apply o pr}
shift
case $mode in plan | apply | pr) ;; *) echo "modo: plan, apply o pr" >&2; exit 2 ;; esac

if [[ $mode == pr ]]; then
  # El plan que se revisa tiene que ser el del commit de la PR, sobre el main actual
  rama=$(git branch --show-current)
  [[ -n $rama && $rama != main ]] || { echo "pr: lánzalo en la rama de la PR, no en main" >&2; exit 2; }
  [[ $(gh pr view --json state -q .state 2>/dev/null) == OPEN ]] || { echo "pr: la rama $rama no tiene una PR abierta" >&2; exit 1; }
  git fetch -q origin main "$rama"
  git merge-base --is-ancestor origin/main HEAD || { echo "pr: la rama no incluye origin/main; haz git rebase origin/main, sube la rama y repite" >&2; exit 1; }
  [[ $(git rev-parse HEAD) == $(git rev-parse "origin/$rama") ]] || { echo "pr: HEAD no coincide con origin/$rama; sube la rama antes" >&2; exit 1; }
  git diff --quiet HEAD -- . || { echo "pr: hay cambios sin commitear en este directorio" >&2; exit 1; }
fi
token=$mode
[[ $mode == pr ]] && token=apply  # el mismo token que hará el apply: mismo plan
: "${PROXMOX_VE_ENDPOINT:?exporta PROXMOX_VE_ENDPOINT=https://<nodo>:8006}"
export PROXMOX_VE_INSECURE=${PROXMOX_VE_INSECURE:-true}
secrets=../../secrets/opentofu.yaml
TF_VAR_proxmox_api_token_id=$(sops -d --extract "[\"proxmox_${token}_token_id\"]" "$secrets")
TF_VAR_proxmox_api_token_secret=$(sops -d --extract "[\"proxmox_${token}_token_secret\"]" "$secrets")
TF_VAR_state_passphrase=$(sops -d --extract '["opentofu_state_passphrase"]' "$secrets")
export TF_VAR_proxmox_api_token_id TF_VAR_proxmox_api_token_secret TF_VAR_state_passphrase
[[ $mode == pr ]] || exec tofu "$@"

# pr: plan completo en la terminal; en la PR (repo público) solo direcciones y acciones
salida=$(mktemp)
trap 'rm -f "$salida"' EXIT
tofu plan -no-color -input=false | tee "$salida"
resumen=$(grep -E '^  # |^Plan:|^No changes' "$salida" || true)
[[ -n $resumen ]] || { echo "pr: no encuentro el resumen del plan; no publico nada" >&2; exit 1; }
gh pr comment --body-file - <<EOF
### \`tofu plan\` antes del apply

Commit \`$(git rev-parse --short HEAD)\` sobre \`origin/main\` \`$(git rev-parse --short origin/main)\`, con el token de escritura, desde el equipo de administración.

\`\`\`
$resumen
\`\`\`

Solo direcciones y acciones: el plan completo lleva configuración interna y se queda en local.
EOF
