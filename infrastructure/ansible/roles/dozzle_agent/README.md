# dozzle_agent

Despliega el agente de Dozzle en los hosts Docker del grupo `dozzle_agents` (hoy docker-main) con el
compose del repo en `/opt/dozzle-agent`. Deja que el hub de docker-aux ([dozzle](../dozzle/README.md))
lea los logs de los contenedores de ese host.

- Escucha en el 7007 de su IP en srv-net (`dozzle_agent_container_ip`, en el `host_vars`) y no
  publica ningún puerto en el host.
- **Certificado propio**, el mismo que el hub: el agente rechaza a quien no lo presente. Cómo
  repartirlo y rotarlo, en [dozzle](../dozzle/README.md#certificado).
- docker-aux no lleva agente: ahí está el hub y lee su propio host.
- Lee Docker por [socket-proxy](../socket_proxy/README.md), sin montar el socket. Dozzle no da soporte
  a un proxy delante del agente: tras actualizarlo, comprobar que el hub sigue viendo los logs.
- El NAS (TrueNAS es un appliance, sin Ansible) no usa el rol: su agente lo aplica
  [despliegue-nas](../../../scripts/despliegue-nas/README.md) con el mismo compose.
- Al final comprueba que el agente sigue `running` y sin reinicios.

Uso:

    ansible-playbook playbooks/monitoring.yml --tags socket_proxy,dozzle_agent --limit docker-main
