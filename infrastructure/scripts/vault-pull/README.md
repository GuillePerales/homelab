# vault-pull

Mantiene al día la copia de respaldo del vault en el NAS: `git pull --ff-only` cada 15 minutos, con una clave de despliegue de solo lectura. Si falla, avisa a ntfy.

## Instalación (una vez, en el NAS)

1. Clave y huella de GitHub, propiedad del dueño de la copia:

   ```sh
   d=/mnt/vault/secrets/vault-pull   # apps no vale: el dueño de la copia no puede atravesarla
   mkdir -p "$d" && ssh-keygen -q -t ed25519 -N '' -C vault-pull@nas -f "$d/clave"
   ssh-keyscan -t ed25519 github.com > "$d/known_hosts"
   ssh-keygen -lf "$d/known_hosts"   # comparar con la huella que publica GitHub
   chown -R 3000:3000 "$d" && chmod 700 "$d" && chmod 600 "$d/clave"
   ```

2. Añadir `clave.pub` al repo del vault como *deploy key* **sin** permiso de escritura.
3. Con el script ya en `main` y en el `git-storage`, ejecutarlo a mano y revisar `/var/log/vault-pull.log`.
4. Cron de TrueNAS (usuario `root`), cada 15 minutos (`*/15 * * * *`; el servicio `tareas` lee esta copia):

   ```sh
   /bin/bash /mnt/vault/git-storage/homelab/infrastructure/scripts/vault-pull/vault-pull.sh
   ```

Para retirarlo: borrar el cron, la deploy key y la carpeta de la clave.
