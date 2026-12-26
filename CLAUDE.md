# Homelab

## Verificar un cambio

Lo mismo que corre el CI (`.github/workflows/lint.yml`, `.woodpecker/tofu-plan.yml`). Ejecutar lo que afecte al cambio y enseñar la salida:

- YAML: `yamllint -d relaxed services/docker-compose infrastructure/ansible .woodpecker .github`
- Ansible: `ANSIBLE_CONFIG=$PWD/infrastructure/ansible/ansible.cfg ansible-lint infrastructure/ansible/` (sin el `ANSIBLE_CONFIG`, desde la raíz no encuentra los roles)
- OpenTofu: `cd infrastructure/opentofu/proxmox && tofu fmt -check -recursive && tofu init -backend=false && tofu validate`
- Compose: `docker compose config -q` en la carpeta del servicio tocado (con `--env-file .env.example` si lo tiene; el job `compose-validate` del CI rellena las variables que falten)
- Política de compose: `conftest verify -p security/policy && git ls-files 'services/docker-compose/*docker-compose.yml' | xargs conftest test -p security/policy -d security/exceptions.yaml` (bloquea; las excepciones van con su motivo)
- Secretos: `bash infrastructure/scripts/sops-env/sops-env.sh check` (todo `sops.env` cifrado)
- README: `bash infrastructure/scripts/readme-check/readme-check.sh`
- Todo junto (yamllint, shellcheck, gitleaks, sops, README, ansible-lint): `pre-commit run --all-files`

Tras desplegar, lo anterior no basta: la skill `verify` comprueba el servicio en marcha.

## Gotchas

- Cada compose desplegado declara sus hosts en `x-homelab.hosts` (lo exige la política). Al mover o añadir un servicio, actualizarlo.
- Repo **público**. El README y README-es son el escaparate de portfolio: tienen que reflejar el estado real del repo (servicios, fases, arquitectura) y nunca llevan IPs, rutas del NAS, puertos expuestos, usuarios ni dominios internos. `readme-check.sh` lo comprueba en pre-commit y en el CI.
- Los `.env` reales no están en el repo: los secretos van cifrados con SOPS + age en `sops.env` junto a cada compose.
- `tofu plan` necesita el token de Proxmox; en local basta con `validate`.
