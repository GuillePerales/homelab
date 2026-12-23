# apt_pendientes

Avisa de parches del sistema sin aplicar y de reinicios pendientes en los nodos Proxmox, los LXC
con Docker y la VM de K3s. Un timer diario ejecuta `scripts/apt-pendientes/apt-pendientes.py`, que
actualiza las listas, simula `apt-get dist-upgrade` y deja métricas `apt_pendientes_*` en el
textfile del node_exporter. **No instala nada.**

Alertas en `roles/prometheus/files/alerts-nodos.yml`: parches de seguridad más de 7 días, reinicio
pendiente más de 14 y script sin correr más de 3.

```bash
ansible-playbook playbooks/monitoring.yml --tags apt_pendientes --check --diff
ansible-playbook playbooks/monitoring.yml --tags apt_pendientes
```

Probar en un host sin instalar ni tocar nada:

```bash
ssh docker-aux python3 - --seco < ../scripts/apt-pendientes/apt-pendientes.py
```

Límite: el reinicio pendiente mira `/var/run/reboot-required` y el kernel instalado; no detecta
servicios que sigan usando una biblioteca ya actualizada.
