# k3s-01 vive en pve-lab desde el 2026-12-04 y se gestiona en ../pve-lab. Sale de este
# estado sin destruir la VM original, que sigue apagada en pve-main.
removed {
  from = proxmox_virtual_environment_vm.k3s_01

  lifecycle {
    destroy = false
  }
}
