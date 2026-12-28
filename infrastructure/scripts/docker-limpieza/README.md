# docker-limpieza

Limpieza semanal de Docker en el NAS: borra las imágenes sin contenedor y la caché de build con más de una semana. No toca contenedores ni volúmenes. Si falla, avisa a ntfy. Los LXC hacen lo mismo con el timer `docker-limpieza` de Ansible; TrueNAS no se gestiona con Ansible y aquí va como cron.

El filtro `until` mira cuándo se creó la imagen, no cuándo se descargó.

## Instalación (una vez, en el NAS)

Con el script ya en `main` y en el `git-storage`, ejecutarlo a mano, revisar `/var/log/docker-limpieza.log` y crear el cron de TrueNAS (usuario `root`), los domingos a las 05:30:

```sh
/bin/bash /mnt/vault/git-storage/homelab/infrastructure/scripts/docker-limpieza/docker-limpieza.sh
```

Para retirarlo: borrar el cron.
