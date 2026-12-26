package main

import rego.v1

seguro := {"mem_limit": "128m", "security_opt": ["no-new-privileges:true"]}

avisos(svc, excepciones) := resultado if {
	resultado := deny with input as {"x-homelab": {"hosts": ["docker-main"]}, "services": {"app": svc}}
		with data.conftest.file.dir as "services/docker-compose/grupo/app"
		with data.excepciones as excepciones
}

test_servicio_seguro_sin_avisos if count(avisos(seguro, {})) == 0

test_privilegiado if {
	"grupo/app:app [privilegiado] corre con privileged" in avisos(object.union(seguro, {"privileged": true}), {})
}

test_red_y_pid_del_host if {
	count(avisos(object.union(seguro, {"network_mode": "host", "pid": "host"}), {})) == 2
}

test_red_de_otro_servicio_no_avisa if {
	count(avisos(object.union(seguro, {"network_mode": "service:vpn"}), {})) == 0
}

test_capacidades if {
	"grupo/app:app [capacidades] añade capacidades: NET_ADMIN" in avisos(object.union(seguro, {"cap_add": ["NET_ADMIN"]}), {})
}

test_socket_en_solo_lectura_tambien_avisa if {
	count(avisos(object.union(seguro, {"volumes": ["/var/run/docker.sock:/var/run/docker.sock:ro"]}), {})) == 1
}

test_carpeta_que_contiene_el_socket if {
	every origen in ["/", "/run", "/var/run"] {
		count(avisos(object.union(seguro, {"volumes": [sprintf("%s:/host:ro", [origen])]}), {})) == 1
	}
}

test_socket_en_sintaxis_larga if {
	volumen := {"type": "bind", "source": "/var/run/docker.sock", "target": "/var/run/docker.sock"}
	count(avisos(object.union(seguro, {"volumes": [volumen]}), {})) == 1
}

test_sin_limite_ni_no_new_privileges if count(avisos({}, {})) == 2

test_limite_en_deploy if {
	svc := {"security_opt": ["no-new-privileges:true"], "deploy": {"resources": {"limits": {"memory": "1g"}}}}
	count(avisos(svc, {})) == 0
}

test_excepcion_solo_de_su_regla if {
	svc := object.union(seguro, {"privileged": true, "network_mode": "host"})
	excepciones := {"grupo/app:app": {"privilegiado": "motivo"}}
	avisos(svc, excepciones) == {"grupo/app:app [red-host] usa la red del host"}
}

test_excepcion_con_ruta_absoluta if {
	avisos_absolutos := deny with input as {"x-homelab": {"hosts": ["docker-main"]}, "services": {"app": object.union(seguro, {"privileged": true})}}
		with data.conftest.file.dir as "/srv/repo/services/docker-compose/grupo/app"
		with data.excepciones as {"grupo/app:app": {"privilegiado": "motivo"}}
	count(avisos_absolutos) == 0
}

test_carpeta_no_desplegada_no_avisa if {
	resultado := deny with input as {"services": {"app": {"privileged": true}}}
		with data.conftest.file.dir as "services/docker-compose/grupo/app"
		with data.no_desplegados as {"grupo/app": "motivo"}
	count(resultado) == 0
}

test_carpeta_fuera_de_la_lista_si_avisa if {
	resultado := deny with input as {"x-homelab": {"hosts": ["nas-01"]}, "services": {"app": seguro}}
		with data.conftest.file.dir as "services/docker-compose/grupo/otra"
		with data.no_desplegados as {"grupo/app": "motivo"}
		with input.services.app.privileged as true
	count(resultado) == 1
}

test_sin_host_o_desconocido if {
	every compose in [{}, {"x-homelab": {"hosts": []}}, {"x-homelab": {"hosts": ["otro"]}}] {
		resultado := deny with input as compose
			with data.conftest.file.dir as "services/docker-compose/grupo/app"
		count(resultado) == 1
	}
}
