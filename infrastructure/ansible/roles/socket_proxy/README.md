# socket_proxy

Despliega [socket-proxy](../../../../services/docker-compose/monitoring/socket-proxy/docker-compose.yml)
en los hosts Docker (`docker_hosts`) en `/opt/socket-proxy`. Da la API de Docker en solo lectura a
diun, Dozzle y su agente y Homarr, que así no montan `docker.sock`.

- Crea la red interna `socket-net`: **va antes** que cualquiera de sus consumidores, también al
  reconstruir un host.
- No publica puertos ni tiene IP en srv-net.
- No permite escribir, pero sí leer el `inspect` (variables de entorno incluidas) y los logs de todos
  los contenedores del host.
- El del NAS (TrueNAS es un appliance, sin Ansible) se despliega a mano con el mismo compose.

Uso:

    ansible-playbook playbooks/monitoring.yml --tags socket_proxy
