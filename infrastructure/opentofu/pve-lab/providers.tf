# El endpoint (PROXMOX_VE_ENDPOINT) y PROXMOX_VE_INSECURE llegan por entorno para no
# publicar direcciones internas. El token es propio de pve-lab, que está fuera del clúster.
provider "proxmox" {
  api_token = "${var.proxmox_api_token_id}=${var.proxmox_api_token_secret}"
}
