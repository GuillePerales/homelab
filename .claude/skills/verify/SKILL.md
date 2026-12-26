---
name: verify
description: Comprobar que un servicio funciona después de desplegarlo, actualizarlo o cambiar su compose, .env o red. Usar antes de dar el cambio por terminado.
---

# Verificar un servicio desplegado

`CLAUDE.md` («Verificar un cambio») valida los ficheros antes de desplegar. Esto comprueba el servicio ya en marcha. Todo es de solo lectura: si algo falla, se informa y se propone el arreglo, no se aplica aquí.

`<host>`, `<svc>` (proyecto de compose), `<ip>` y `<puerto>` salen de la documentación privada y del `.env` del host. El repo es público: no escribirlos aquí ni en la PR.

## 1. Contenedores e imagen

```bash
ssh <host> 'ids=$(docker ps -aq --filter label=com.docker.compose.project=<svc>)
[ -n "$ids" ] || { echo "sin contenedores para <svc>"; exit 1; }
docker inspect -f "{{.Name}} {{.State.Status}} salud={{if .State.Health}}{{.State.Health.Status}}{{else}}sin-healthcheck{{end}} reinicios={{.RestartCount}} desde={{.State.StartedAt}} {{.Config.Image}}" $ids'
```

Pasa si están todos los servicios del compose en `running`, `healthy` los que tengan healthcheck, `reinicios` no sube entre dos lecturas separadas un minuto y la imagen es la del tag del compose desplegado. Muchos servicios no tienen healthcheck: `running` solo no basta, hace falta el paso 3.

Un stack gestionado por Portainer guarda su propia copia del compose: comprobar la imagen, no el fichero del repo.

## 2. Logs desde el último arranque

```bash
ssh <host> 'for c in $(docker ps -aq --filter label=com.docker.compose.project=<svc>); do
  echo "== $c"; docker logs --since "$(docker inspect -f "{{.State.StartedAt}}" $c)" $c 2>&1 | grep -iE "error|fatal|panic|denied|refused" | tail -n 10
done'
```

Explicar cada línea que salga o darla por ruido conocido con el motivo. No copiar tokens ni contraseñas a la respuesta.

## 3. El servicio responde

```bash
curl -sS -m 10 -o /dev/null -w '%{http_code} %{time_total}s\n' http://<ip>:<puerto>/<ruta>
```

Lanzarlo desde un equipo distinto del host del contenedor: con macvlan el host puede no llegar a sus propios contenedores. Pasa con el código esperado (200, o 302/401 si pide sesión). Si hay endpoint de salud, usar ese. Si el servicio no tiene web, ejecutar su operación principal en modo de prueba o mirar su última pasada en los logs.

Salida por Gluetun: si Gluetun se ha reiniciado, hay que recrear la app; comprobar además que la IP pública desde la app no es la de casa.

## 4. Vigilancia

El servicio tiene su entrada en la configuración de Gatus (plantilla: `services/docker-compose/monitoring/gatus/endpoints.example.yaml`) y sale en verde:

```bash
curl -sS -m 10 http://<gatus>:8080/api/v1/endpoints/statuses |
  python3 -c 'import json,sys
for e in json.load(sys.stdin):
    if "<svc>" in e["name"].lower(): print(e["name"], e["results"][-1]["success"], e["results"][-1]["timestamp"])'
```

Sin salida no hay entrada con ese nombre. Si es nuevo y no está, falta. Si no tiene sentido vigilarlo, decirlo.

## Resultado

Una línea por paso con `pasa`, `falla` o `sin comprobar` (y por qué), junto al comando y su salida. Con un paso en `falla` o `sin comprobar`, el cambio no está terminado.
