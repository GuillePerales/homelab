# Política de los docker-compose.yml (Conftest). En modo bloqueo: un incumplimiento hace fallar el CI.
# Las excepciones, con su motivo, van en ../exceptions.yaml.
package main

import rego.v1

# "carpeta:servicio", con la carpeta relativa a services/docker-compose.
# Conftest da la ruta absoluta o la relativa según dónde esté: vale lo que sigue al prefijo.
clave(nombre) := sprintf("%s:%s", [partes[count(partes) - 1], nombre]) if {
	partes := split(data.conftest.file.dir, "services/docker-compose/")
}

exceptuado(nombre, regla) if data.excepciones[clave(nombre)][regla]

# Carpetas que no corren en ningún host: no se revisan hasta que salgan de la lista
no_desplegada if {
	partes := split(data.conftest.file.dir, "services/docker-compose/")
	data.no_desplegados[partes[count(partes) - 1]]
}

deny contains msg if {
	not no_desplegada
	some nombre, svc in input.services
	some regla, motivo in hallazgos(svc)
	not exceptuado(nombre, regla)
	msg := sprintf("%s [%s] %s", [clave(nombre), regla, motivo])
}

# Cada compose declara en qué hosts corre (x-homelab.hosts): lo usa el despliegue
hosts_validos := {"docker-main", "docker-aux", "nas-01"}

deny contains msg if {
	not no_desplegada
	not host_declarado
	msg := sprintf("%s [sin-host] falta x-homelab.hosts o tiene un host desconocido", [data.conftest.file.dir])
}

host_declarado if {
	count(input["x-homelab"].hosts) > 0
	every host in input["x-homelab"].hosts {
		host in hosts_validos
	}
}

hallazgos(svc) := {regla: motivo |
	some par in [
		["privilegiado", privilegiado(svc)],
		["red-host", red_host(svc)],
		["pid-host", pid_host(svc)],
		["capacidades", capacidades(svc)],
		["socket-docker", socket_docker(svc)],
		["sin-limite-memoria", sin_limite_memoria(svc)],
		["sin-no-new-privileges", sin_no_new_privileges(svc)],
	]
	[regla, motivo] := par
	motivo != ""
}

default privilegiado(_) := ""

privilegiado(svc) := "corre con privileged" if svc.privileged == true

default red_host(_) := ""

red_host(svc) := "usa la red del host" if svc.network_mode == "host"

default pid_host(_) := ""

pid_host(svc) := "usa los PID del host" if svc.pid == "host"

default capacidades(_) := ""

capacidades(svc) := sprintf("añade capacidades: %s", [concat(", ", svc.cap_add)]) if count(svc.cap_add) > 0

default socket_docker(_) := ""

socket_docker(svc) := "monta el socket de Docker" if {
	some volumen in svc.volumes
	expone_socket(origen(volumen))
}

expone_socket(ruta) if contains(ruta, "docker.sock")

# Montar una carpeta que contiene el socket lo expone igual
expone_socket(ruta) if ruta in {"/", "/run", "/run/", "/var/run", "/var/run/"}

# Sintaxis corta ("origen:destino:modo") y larga ({source, target})
origen(volumen) := split(volumen, ":")[0] if is_string(volumen)

origen(volumen) := volumen.source if is_object(volumen)

default sin_limite_memoria(_) := "no tiene límite de memoria"

sin_limite_memoria(svc) := "" if svc.mem_limit

sin_limite_memoria(svc) := "" if svc.deploy.resources.limits.memory

default sin_no_new_privileges(_) := "no tiene no-new-privileges"

sin_no_new_privileges(svc) := "" if {
	some opcion in svc.security_opt
	opcion in {"no-new-privileges", "no-new-privileges:true", "no-new-privileges=true"}
}
