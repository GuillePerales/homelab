# finextract

Timers de systemd en docker-main que lanzan las tareas de Finextract del compose
(`services/docker-compose/cloud/finextract`, perfil `tareas`) con `docker compose run --rm`:

- **`finextract-vigilar`** (cada 15 minutos): importa los extractos nuevos de la carpeta del NAS, los mueve a
  `importados/` o `fallidos/`, audita la base y avisa por ntfy con cifras. Sin nada nuevo no hace ni avisa nada.
  Antes comprueba el fichero centinela `.nas-montado`: si el NFS no está montado, no hace nada.
- **`finextract-recordar`** (día 28 de cada mes): recordatorio de descargar los extractos.
- **`finextract-precios`** (cada día a las 19:00, `finextract_precios_on_calendar`): pide a una fuente pública el
  último precio de cada activo de las operaciones y lo guarda con su fecha. Solo salen a Internet los identificadores
  de los activos, nunca importes. Si algún activo falla conserva su último precio, avisa por ntfy solo con cifras y
  la unidad queda como fallida en systemd. No monta la carpeta de extractos ni depende del NFS.

- **`finextract-aviso-balance`** (día 3 de cada mes, `finextract_aviso_balance_on_calendar`): avisa de si falta guardar
  la foto del último trimestre o el balance está al día, sin importes y con enlace a la web.

La web no es de este rol: la despliega el compose. Las tareas van en el perfil `tareas` y sin IP propia para
que, si el NAS se cuelga, la web siga en pie. La contraseña, el tema de ntfy y la cuenta de los csv están en el
`.env` del host, nunca en el repo.

Uso:

    ansible-playbook playbooks/finextract.yml --check --diff
    ansible-playbook playbooks/finextract.yml
    # a mano en docker-main:
    systemctl start finextract-vigilar.service; journalctl -u finextract-vigilar -f
