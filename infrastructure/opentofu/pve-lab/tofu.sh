#!/usr/bin/env bash
# Lanza tofu contra pve-lab con su token y la frase del estado de
# infrastructure/secrets/opentofu.yaml descifrados al vuelo.
# Uso: PROXMOX_VE_ENDPOINT=https://<pve-lab>:8006 ./tofu.sh <subcomando de tofu> [args]
set -euo pipefail
cd "$(dirname "$0")"
: "${PROXMOX_VE_ENDPOINT:?exporta PROXMOX_VE_ENDPOINT=https://<pve-lab>:8006}"
export PROXMOX_VE_INSECURE=${PROXMOX_VE_INSECURE:-true}
secrets=../../secrets/opentofu.yaml
TF_VAR_proxmox_api_token_id=$(sops -d --extract '["pve_lab_token_id"]' "$secrets")
TF_VAR_proxmox_api_token_secret=$(sops -d --extract '["pve_lab_token_secret"]' "$secrets")
TF_VAR_state_passphrase=$(sops -d --extract '["opentofu_state_passphrase"]' "$secrets")
export TF_VAR_proxmox_api_token_id TF_VAR_proxmox_api_token_secret TF_VAR_state_passphrase
exec tofu "$@"
