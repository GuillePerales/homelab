# finextract

Timers de systemd en docker-main que lanzan las tareas de Finextract del compose
(`services/docker-compose/cloud/finextract`, perfil `tareas`) con `docker compose run --rm`:

- **`finextract-vigilar`** (cada 15 minutos): importa los extractos nuevos de la carpeta del NAS, los mueve a
  `importados/` o `fallidos/`, audita la base y avisa por ntfy con cifras. Sin nada nuevo no hace ni avisa nada.
  Antes comprueba el fichero centinela `.nas-montado`: si el NFS no está montado, no hace nada.
- **`finextract-recordar`** (día 28 de cada mes): recordatorio de descargar los extractos.

La web no es de este rol: la despliega el compose. Las tareas van en el perfil `tareas` y sin IP propia para
que, si el NAS se cuelga, la web siga en pie. La contraseña, el tema de ntfy y la cuenta de los csv están en el
`.env` del host, nunca en el repo.

Uso:

    ansible-playbook playbooks/finextract.yml --check --diff
    ansible-playbook playbooks/finextract.yml
    # a mano en docker-main:
    systemctl start finextract-vigilar.service; journalctl -u finextract-vigilar -f
