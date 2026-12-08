# OpenTofu — pve-lab

VM de `pve-lab`, el nodo Proxmox a demanda que está fuera del clúster. Módulo aparte de [`../proxmox`](../proxmox/README.md), con su propio token y su propio estado cifrado.

| Recurso | Fichero | Qué es |
|---|---|---|
| VM 300 `k3s-01` | `k3s-vms.tf` | Nodo de K3s, importado (`imports.tf`) |

- **Fuera del `tofu-plan` del CI:** con el nodo apagado, el plan fallaría. Se lanza a mano desde el portátil, con `pve-lab` encendido.
- La VM lleva `prevent_destroy` y no tiene bloque `clone`; `started` e `initialization` se ignoran. No aplicar ningún plan que no diga `0 to destroy`.
- Credenciales: `pve_lab_token_id` y `pve_lab_token_secret` en `infrastructure/secrets/opentofu.yaml`. La frase del estado es la misma que en `../proxmox`.

```bash
export PROXMOX_VE_ENDPOINT=https://<pve-lab>:8006
./tofu.sh init
./tofu.sh plan
./tofu.sh apply
```
