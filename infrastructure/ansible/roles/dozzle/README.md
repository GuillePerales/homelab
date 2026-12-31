# dozzle

Despliega el hub de Dozzle en docker-aux (grupo `monitoring`) con el compose del repo en
`/opt/dozzle`. Dozzle enseña en una web los logs de los contenedores **en vivo**, sin guardar
nada; para el historial haría falta Loki, que no está desplegado.

- **Hosts que ve:** docker-aux por [socket-proxy](../socket_proxy/README.md), y docker-main y el NAS por sus agentes
  (`dozzle_remote_agents` en el `host_vars` de docker-aux; rol `dozzle_agent`).
- **Login obligatorio** (`DOZZLE_AUTH_PROVIDER=simple`): los logs pueden llevar tokens y URLs con
  passkey. El usuario `admin` se crea la primera vez con el propio comando `generate` de Dozzle; la
  contraseña llega por entorno (`DOZZLE_ADMIN_PASS`, de un fichero local fuera del repo) y por la
  entrada estándar, no por la línea de comandos. En el host solo queda su hash en
  `/srv/dozzle/data/users.yml`, que no se vuelve a generar. Para cambiarla: borrar ese fichero y
  relanzar el rol con la nueva.
- **Sin socket de Docker:** lee por socket-proxy, que no deja escribir. Los logs de todos los
  contenedores siguen a la vista, así que el login no es opcional y el hub solo vive en srv-net.
  Por `tcp://` Dozzle no muestra CPU, RAM ni disco del host.
- Al final comprueba que el contenedor está `healthy` y que sin sesión la API responde 401.

## Certificado

El hub y los agentes comparten un par Ed25519 propio, cifrado con SOPS en
`infrastructure/secrets/dozzle.yaml`. El agente solo acepta a quien lo presente. Caduca a los 5 años.

Los ficheros `dozzle_cert.pem` y `dozzle_key.pem` (clave en `0600`, de root) van en la carpeta `certs`
del stack de cada host: la del hub, la de cada agente y la del agente del NAS, cuyo `.env` lleva además
`DOZZLE_CERT_DIR`. Ansible no los copia; desde el equipo de administración, por host y fichero:

    sops -d --extract '["dozzle_cert_pem"]' infrastructure/secrets/dozzle.yaml |
      ssh <host> 'umask 022; cat > <carpeta>/dozzle_cert.pem'
    sops -d --extract '["dozzle_key_pem"]' infrastructure/secrets/dozzle.yaml |
      ssh <host> 'umask 077; cat > <carpeta>/dozzle_key.pem'

Para rotarlo: generar otro par (`openssl req -x509 -newkey ed25519 -nodes -days 1825`), cifrarlo en el
mismo fichero, copiarlo y **recrear a mano** los contenedores (`docker compose -p <proyecto> up -d
--force-recreate`): como el compose no cambia, el despliegue automático no hace nada.

Si un despliegue automático falló por faltar el par, no se reintenta solo: borrar `estado.json`
(`despliegue-nas`) o el fichero `aplicado` (`despliegue_local`).

Uso:

    DOZZLE_ADMIN_PASS=… ansible-playbook playbooks/monitoring.yml --tags socket_proxy,dozzle
