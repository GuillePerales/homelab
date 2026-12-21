#!/usr/bin/env bash
# Cola de la fase 5: un título cada vez, en orden de nombre (disco y título), saltando los ya hechos.
# Uso: cola-a.sh [patrón]   (sin espacios: "0-*" para el disco 0, "1-08*" para un título; sin patrón, todos)
patron=${1:-*}
ent=/mnt/familiares
sal=/mnt/mejorados
reg=$sal/_registro.tsv
[ -f "$reg" ] || printf 'fecha\ttitulo\tresultado\n' >"$reg"

cd "$ent" || exit 1
for f in $patron.mkv; do
  [ -f "$f" ] || continue
  out="${f%.mkv}.mp4"
  if [ -f "$sal/$out" ]; then echo "salto $f (ya existe)"; continue; fi
  res=$(/usr/local/bin/restaurar-a.sh "$ent/$f" "$sal/$out" 2>&1 | tail -1)
  printf '%s\t%s\t%s\n' "$(date +%F\ %T)" "$f" "$res" >>"$reg"
  echo "$f: $res"
done
echo FIN
