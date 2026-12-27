# despliegue_local

El host se actualiza solo desde `main`: un timer lanza `despliegue-local`, que si hay cambios en `services/`
o `infrastructure/` aplica con `monitoring.yml` las etiquetas de `despliegue_local_etiquetas`, una a una.

- Cada noche `despliegue-deriva` pasa en modo `--check` las etiquetas de `despliegue_local_deriva_etiquetas`,
  incluidas las que se aplican a mano, y avisa a ntfy de las que difieren de `main`. No cambia nada.
- Sin claves ni secretos: los roles conservan las contraseñas del host. Un rol nuevo con secreto se aplica antes a mano.
- Un fallo avisa a ntfy y no se reintenta. Para repetir: borrar `/opt/despliegue/aplicado` y lanzar `systemctl start despliegue-local`.
- El timer está apagado por defecto (`despliegue_local_activo`).
- El script y este rol no se actualizan solos.
- Un despliegue manual desde una rama se pisa en el siguiente cambio de `main`.
- `git revert` no borra un contenedor nuevo ni deshace cambios de datos.
