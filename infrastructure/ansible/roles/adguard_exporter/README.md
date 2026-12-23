# adguard_exporter

Despliega `adguard-exporter` (`v1.2.3`, versión fijada) en docker-aux con el compose del repo en
`/opt/adguard-exporter`.

- Entra en AdGuard Home con un usuario propio (`metricas`). La contraseña se pasa por entorno
  (`ADGUARD_EXPORTER_PASSWORD`), queda en el `.env` del host con `0600` y, si no se pasa y ya hay
  `.env`, se conserva.
- **Regla de firewall:** su IP al puerto 3000 de OPNsense.
- **Privacidad:** el exporter publica cada consulta (dominio y equipo); Prometheus las descarta.
- El host no llega a la IP del contenedor (el shim no la cubre): se comprueba desde Prometheus.
