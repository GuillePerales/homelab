# despliegue-nas

Al fusionar una PR que cambia el compose de un servicio de la lista, `nas-01` lo aplica solo (cron de TrueNAS
cada 10 min) y avisa a ntfy. Es el equivalente del rol `despliegue_local` sin Ansible, que no se instala en TrueNAS.

- Usa su propio clon (`/mnt/vault/apps/despliegue-nas/homelab`): no hace pull en el `git-storage`, de donde
  los cron del NAS ejecutan scripts como root.
- Copia el compose a `/mnt/vault/apps/<servicio>/`, en lugar del enlace al `git-storage`. El `.env` y los datos
  no se tocan y un `up` a mano desde esa carpeta sigue funcionando.
- Con `datos`, si cambia la imagen para el servicio y copia esos ficheros a `<servicio>/copias/` (las 2 últimas).
- Un fallo no se reintenta hasta que cambie el compose. Para repetir: borrar `estado.json`.
- El script no se actualiza solo: hace falta un `git pull` en el `git-storage`.

La lista está en `SERVICIOS`, al principio del script. Antes de añadir uno: sin ficheros montados con ruta
relativa, con `.env` en su carpeta y con `datos` si tiene base de datos.

Fuera de la lista, se despliegan a mano:

| Servicio | Por qué |
|---|---|
| `immich`, `romm` | Varios contenedores con Postgres o MariaDB: actualizar pide leer las notas y una copia de la base |
| `qbittorrent`, `mularr` | Comparten la red de su Gluetun: recrear uno obliga a recrear el otro en orden |
| `jellyfin` | Su compose se gestiona desde Portainer |
| `syncthing` | Un fallo se propaga a los ficheros sincronizados |
| `pbs` | Guarda las copias de Proxmox y va con `privileged` |
| `portainer-agent` | Su versión va a la par del servidor de Portainer |
| `beszel-agent` | Su compose está en otra carpeta y con `sops.env` |
| `jdownloader` | Está parado: aplicarlo lo arrancaría |

Las copias quedan propiedad de `root`: al restaurar, devolver el dueño original (`chown`).

**Riesgo:** lo que llegue a `main` se ejecuta como root en el NAS.

## Deriva

Con `--deriva` no aplica nada: avisa a ntfy de los servicios, también los manuales, que un `up` con el compose de
`main` recrearía. Cron de TrueNAS (usuario `root`), a las 05:30:

```sh
/usr/bin/python3 -B /mnt/vault/git-storage/homelab/infrastructure/scripts/despliegue-nas/despliegue-nas.py /mnt/vault/apps/despliegue-nas --deriva >> /var/log/despliegue-nas.log 2>&1
```

## Instalación (una vez)

1. Con el script en `main`, `git -C /mnt/vault/git-storage/homelab pull --ff-only`.
2. Simular, que no cambia ningún servicio:

   ```sh
   /usr/bin/python3 -B /mnt/vault/git-storage/homelab/infrastructure/scripts/despliegue-nas/despliegue-nas.py \
     /mnt/vault/apps/despliegue-nas --simular
   ```

3. Cron de TrueNAS (usuario `root`), cada 10 min:

   ```sh
   /usr/bin/python3 -B /mnt/vault/git-storage/homelab/infrastructure/scripts/despliegue-nas/despliegue-nas.py /mnt/vault/apps/despliegue-nas >> /var/log/despliegue-nas.log 2>&1
   ```

## Vuelta atrás

Desactivar el cron. Para un servicio: `git revert` de la PR (lo aplica solo) y, si cambió los datos, parar el
servicio y restaurar los ficheros de `copias/`. Para volver al enlace:
`ln -sfn /mnt/vault/git-storage/homelab/services/docker-compose/<ruta>/docker-compose.yml /mnt/vault/apps/<servicio>/docker-compose.yml`.
