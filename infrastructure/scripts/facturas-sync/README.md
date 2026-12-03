# facturas-sync

Temporizador de systemd que ejecuta `services/docker-compose/cloud/paperless/facturas/sync.py` cada 5 minutos en `docker-main`.

Instalación (la hace una persona, con revisión previa en seco):

1. Copiar `extractor.py` y `sync.py` a `/opt/facturas-sync/`.
2. Crear `/etc/facturas-sync/` (700), con `facturas-sync.env` (a partir del ejemplo, 600) y `token` (600), el token del usuario de Paperless-ngx con permisos mínimos. El token no se pasa por el chat ni por argumentos.
3. Copiar los tres ficheros `.service`/`.timer` a `/etc/systemd/system/`, `systemctl daemon-reload`.
4. Antes de activar el temporizador, una prueba en seco con un documento (`sync.py --dry-run --doc ID`), cargando el env y apuntando `PAPERLESS_TOKEN_FILE` al fichero del token. Solo imprime ids y códigos de motivo; revisar el resultado.
5. `systemctl enable --now facturas-sync.timer` y vigilar `journalctl -u facturas-sync`.

Si una versión añade campos personalizados y el usuario del script no puede crearlos, crearlos antes en la web con el nombre y el tipo exactos de `sync.CAMPOS`: sin ellos la ejecución falla antes de procesar nada.

Al actualizar el código: copiar los ficheros nuevos con el temporizador parado y, si sube `extractor.VERSION` (se reprocesan todas las facturas), repasar antes `sync.py --dry-run`.

El aviso de fallo se repite como mucho cada 6 horas; para forzar uno nuevo, borrar `/var/lib/facturas-sync/aviso-fallo`.

Nota: `python3 -s` y no `-I`, porque `-I` quita del `sys.path` la carpeta del script y `sync.py` no encontraría `extractor.py`.
