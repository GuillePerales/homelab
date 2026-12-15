# forgejo-dump

Temporizador de systemd que vuelca cada día la base de datos de Forgejo en `docker-main` y avisa a ntfy si falla. Sustituye al cron `/etc/cron.d/forgejo-dump`, que descartaba los errores.

Instalación, como root en `docker-main`:

1. Copiar `forgejo-dump.sh` a `/usr/local/sbin/` (755) y los tres ficheros `.service`/`.timer` a `/etc/systemd/system/`.
2. Crear `/etc/forgejo-dump.env` (600) a partir del ejemplo.
3. `systemctl daemon-reload` y `systemctl start forgejo-dump.service`: tiene que terminar bien y dejar el volcado de hoy.
4. `systemctl start forgejo-dump-fallo.service`: tiene que llegar el aviso de prueba.
5. Borrar `/etc/cron.d/forgejo-dump` y `systemctl enable --now forgejo-dump.timer`.

El aviso salta si la ejecución falla o agota su tiempo, no si el temporizador está parado o el host apagado.
