# compose_copia

Servicios de docker-main que se levantaban a mano y ahora despliega Ansible: copia el compose del repo a
`/opt/appdata/<servicio>/compose/`, en lugar del enlace al clon del NAS. El `.env` y los datos no se tocan,
y un `up` a mano desde esa carpeta sigue funcionando.

- El compose nuevo se valida antes en `docker-compose.nuevo.yml`; si falta una variable, no se sustituye nada.
- Para añadir un servicio: un play en `monitoring.yml`, su etiqueta en `despliegue_local_etiquetas` y quitarlo de
  `docker-main-setup-symlinks.sh`. Los ficheros montados con ruta
  relativa van en `compose_copia_ficheros`; lo que no esté en la lista no se toca.
- Con `compose_copia_datos`, si cambia alguna imagen se para el servicio y se guardan esas carpetas en
  `/opt/appdata/<servicio>/copias/` (las 2 últimas). Para volver a la versión anterior: revertir en git, parar el
  servicio y restaurar la copia (`tar -xzf <copia> -C /opt/appdata/<servicio>`, con la carpeta actual apartada).
- Vuelta atrás al enlace: `ln -sfn /mnt/nas/git-storage/homelab/services/docker-compose/<ruta>/docker-compose.yml
  /opt/appdata/<servicio>/compose/docker-compose.yml`, con el clon del NAS al día.
