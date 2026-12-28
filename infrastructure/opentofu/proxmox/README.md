# OpenTofu — Proxmox

Infraestructura del clúster Proxmox como código con OpenTofu y el provider [`bpg/proxmox`](https://registry.opentofu.org/providers/bpg/proxmox).

## Importar antes que crear

Los recursos existían antes de la IaC, así que se **importan** (bloques `import` en `imports.tf`) en lugar de crearse. La prueba de que el código describe la realidad es un `plan` sin cambios reales.

| Recurso | Fichero | Qué es |
|---|---|---|
| VM 100 `fw-01` | `vm.tf` | OPNsense (firewall y router) |
| CT 200 `docker-main` | `containers.tf` | LXC privilegiado con Docker |
| CT 201 `docker-aux` | `containers.tf` | LXC no privilegiado con Docker |

La VM `k3s-01` vive en `pve-lab`, fuera del clúster, y se gestiona en [`../pve-lab`](../pve-lab/README.md).

Límites conocidos:

- Las líneas `lxc.*` en crudo de los contenedores (AppArmor, dispositivos, bind mounts) no existen en el provider: solo `root@pam` con contraseña puede escribirlas. Viven fuera de OpenTofu.
- El import de bpg no rellena `vm_id` ni algunos ajustes propios del provider (`timeout_start`, `reboot_after_update`): el primer `plan` los muestra como cambios solo de estado.
- La VM del firewall lleva `reboot_after_update = false` y todos los recursos `prevent_destroy`.

## Credenciales

Usuario de Proxmox dedicado con dos tokens (`privsep`), cifrados con SOPS en `infrastructure/secrets/opentofu.yaml`:

| Token | Rol | Dónde se usa |
|---|---|---|
| `plan` | `PVEAuditor` (solo lectura) | CI (`.woodpecker/tofu-plan.yml`) |
| `apply` | Rol propio limitado a VMs, LXC y almacenamiento | Solo en los equipos de administración |

## Estado

El estado (`terraform.tfstate`) se versiona **cifrado** en este directorio con la encryption nativa de OpenTofu (`encryption.tf`: AES-GCM con clave PBKDF2, obligatoria también para los planes guardados). La frase está en `infrastructure/secrets/opentofu.yaml` (`opentofu_state_passphrase`) y en el secreto `tofu_state_passphrase` del CI.

Git no bloquea el estado como haría un backend remoto: los `apply` se hacen desde un equipo de administración, de uno en uno (un único escritor a la vez): antes de cada uno, `git pull`, y después se sube el estado. El estado modificado se commitea en la misma rama que el cambio de código. Si algún día hay dos escritores, el paso es un backend con bloqueo (`tofu init -migrate-state`).

## Uso

```bash
export PROXMOX_VE_ENDPOINT=https://<nodo>:8006
tofu init
./tofu.sh plan plan     # token de solo lectura
./tofu.sh apply apply   # token de escritura
```

## Flujo de un cambio

El estado vive en el repo, así que el `apply` se hace en la rama **antes** del merge y el estado nuevo viaja en la misma PR:

1. Rama, cambio en los `.tf`, push y PR. Woodpecker pasa `fmt`, `validate` y un `plan` de comprobación con el token de solo lectura.
2. `git rebase origin/main` y push, para planificar sobre el estado más reciente.
3. `./tofu.sh pr`: plan con el token de escritura (el mismo del apply) y comentario en la PR con el resumen. Se niega si la rama no incluye `origin/main`, si no está subida o si hay cambios sin commitear. En la PR solo van las direcciones de los recursos y la acción; el plan completo se queda en la terminal porque el repo es público.
4. Revisar el impacto en el comentario, no solo el diff del código.
5. `./tofu.sh apply apply`: vuelve a planificar y pide confirmación. Si el plan no coincide con el del comentario, se contesta `no` y se vuelve al paso 2.
6. Commit del estado en la rama, push y merge en cuanto se pueda.

El plan del CI puede diferir en algún atributo del de `./tofu.sh pr`: el token de solo lectura no ve todo lo que ve el de escritura. El que manda es el del paso 3.

**Si `main` avanza después del apply** (otro cambio con estado): el estado cifrado no se puede fusionar. Se toma el de `main` (`git checkout origin/main -- terraform.tfstate`), se repite el `apply` (es idempotente: lo ya aplicado no cambia) y se commitea el estado resultante.

**Si la PR se cierra sin merge después del apply**, la infraestructura real tiene cambios que `main` no describe. Se deshace con otra rama desde `main`: `./tofu.sh apply apply` sobre el código de `main` devuelve los recursos a lo declarado, y su estado va en esa PR.

## Deriva

`.woodpecker/tofu-deriva.yml` lanza cada noche `tofu plan -detailed-exitcode` sobre `main` con el token de solo lectura. Si hay cambios avisa a ntfy (`homelab-actualizaciones`) y, si el plan falla, a `homelab-alertas`. No aplica nada: se decide entre llevar el cambio al código o hacer `apply`.

Entre el `apply` de una rama y su merge, `main` va por detrás y el aviso es esperado. `pve-lab` queda fuera por ser un servidor a demanda.

`tofu.sh` descifra el token y la frase del estado con SOPS al vuelo y lo pasa como `TF_VAR_*`; el endpoint llega por entorno para no publicar direcciones internas.
