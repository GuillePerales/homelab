# fichas-lectura

Crea y mantiene en el vault una ficha por cada libro empezado en Calibre-Web, con sus subrayados y notas. Lee las bases de Calibre-Web Automated 5 en solo lectura y sube los cambios a `main` del vault.

Escribe solo el bloque entre las marcas `cwa:inicio` y `cwa:fin`, y los campos `cwa_id`, `progreso`, `seguimiento`, `fecha-fin`, `paginas-leidas` y `minutos-leidos` (la suma de las sesiones de lectura que ha recibido Calibre-Web). Si faltan, añade la sinopsis y la editorial de Calibre, sin pisar lo que haya. `paginas` sale de Calibre; si no las tiene, se estima a partir del texto del EPUB (1800 caracteres por página) y se marca con `paginas-estimadas`, y cuando Calibre las calcula sustituyen a la estimación. `paginas-leidas` es ese total por el porcentaje leído. Una ficha borrada se vuelve a crear mientras el libro siga empezado.

## Instalación (una vez, en el NAS, como root)

1. Clave y huella de GitHub:

   ```sh
   d=/mnt/vault/secrets/fichas-lectura
   mkdir -p "$d" && chmod 700 "$d" && ssh-keygen -q -t ed25519 -N '' -C fichas-lectura@nas -f "$d/clave"
   ssh-keyscan -t ed25519 github.com > "$d/known_hosts"
   ssh-keygen -lf "$d/known_hosts"   # comparar con la huella que publica GitHub
   ```

2. Añadir `clave.pub` al repo del vault como *deploy key* **con** permiso de escritura.
3. Clon propio (`<url>` es la URL SSH del repo del vault):

   ```sh
   GIT_SSH_COMMAND="ssh -i $d/clave -o UserKnownHostsFile=$d/known_hosts" git -c core.symlinks=false clone <url> "$d/repo"
   git -C "$d/repo" config vault.role lectura
   git -C "$d/repo" config core.symlinks false
   git -C "$d/repo" config user.name fichas-lectura
   git -C "$d/repo" config user.email fichas-lectura@nas
   ```

4. Con el script en el `git-storage`, probarlo con `--dry-run` y después con `--publicar`.
5. Cron de TrueNAS (usuario `root`, `*/15 * * * *`):

   ```sh
   /usr/bin/python3 -B /mnt/vault/git-storage/homelab/infrastructure/scripts/fichas-lectura/fichas-lectura.py --publicar
   ```

Para retirarlo: borrar el cron, la deploy key y la carpeta.

## Pruebas

`python3 -B infrastructure/scripts/fichas-lectura/test_fichas_lectura.py`
