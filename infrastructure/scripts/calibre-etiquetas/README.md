# calibre-etiquetas

Etiqueta cada noche los libros nuevos de Calibre-Web NextGen, para que caigan en las estanterías con reglas.
Sin IA ni servicios externos.

- **Nuevo** es el libro que no está en `estado.json`.
- Primero traduce las etiquetas que trae el fichero (`vocabulario.json`). Si el autor tiene al menos dos libros
  que coinciden, hereda lo común. El siglo solo sale de «Título original» en los créditos.
- Solo añade etiquetas. Quita como serie las colecciones editoriales de la lista.
- Lo dudoso lleva `Por revisar`. Al terminar avisa a ntfy.
- No hace nada si el contenedor no está sano o hay ficheros en la ingesta.
- No reescribe los ficheros de los libros.

## Instalación (una vez, en el NAS)

Con el script en `main`, `git -C /mnt/vault/git-storage/homelab pull --ff-only`. Dar por procesada la biblioteca
actual y simular:

```sh
S=/mnt/vault/git-storage/homelab/infrastructure/scripts/calibre-etiquetas/calibre-etiquetas.py
/usr/bin/python3 -B $S /mnt/vault/apps/calibre-etiquetas --sembrar
/usr/bin/python3 -B $S /mnt/vault/apps/calibre-etiquetas --simular
```

Cron de TrueNAS (usuario `root`), cada noche:

```sh
/usr/bin/python3 -B /mnt/vault/git-storage/homelab/infrastructure/scripts/calibre-etiquetas/calibre-etiquetas.py /mnt/vault/apps/calibre-etiquetas >> /var/log/calibre-etiquetas.log 2>&1
```

## Vuelta atrás

Desactivar el cron. `registro.jsonl` guarda las etiquetas y la serie anteriores de cada libro. `copias/` guarda
las 7 últimas bases previas a un cambio: restaurar una se lleva también los libros añadidos después, así que es
solo para una base dañada.

## Pruebas

```sh
cd infrastructure/scripts/calibre-etiquetas && python3 -B -m unittest
```
