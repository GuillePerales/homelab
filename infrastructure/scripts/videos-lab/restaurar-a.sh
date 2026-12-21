#!/usr/bin/env bash
# Receta A (fase 4) para un título PAL entrelazado, dentro del LXC videos-lab:
# desentrelaza a 50 fps (bwdif), escala x2 con Lanczos, codifica en HEVC con la GPU (cq 28) y pasa el audio a AAC.
# Salida en MP4 (etiqueta hvc1, para Apple) con faststart.
# Escribe en <salida>.part, comprueba el resultado contra el máster y solo entonces lo renombra.
#
# Uso: restaurar-a.sh <entrada.mkv> <salida.mp4>
# Código de salida: 0 bien, 1 falló la codificación, 2 falló la comprobación
set -uo pipefail

entrada=$1
salida=$2
parte="$salida.part"

t0=$SECONDS
if ! ffmpeg -nostdin -v error -y -i "$entrada" -map 0:v:0 -map '0:a?' \
  -vf "bwdif=mode=send_field,scale=iw*2:ih*2:flags=lanczos,setdar=4/3,format=yuv420p" \
  -r 50 -fps_mode cfr \
  -c:v hevc_nvenc -preset p5 -rc vbr -cq 28 -b:v 0 -bf 0 -tag:v hvc1 \
  -c:a aac -b:a 192k -movflags +faststart -f mp4 "$parte"; then
  rm -f "$parte"
  echo "codificar: falló"
  exit 1
fi
seg=$((SECONDS - t0))

dur() { ffprobe -v error -show_entries format=duration -of csv=p=0 "$1" | head -1; }
paq() { ffprobe -v error -count_packets -select_streams v:0 -show_entries stream=nb_read_packets -of csv=p=0 "$1" | head -1 | tr -d ','; }
adur() { ffprobe -v error -select_streams a:0 -show_entries packet=pts_time -of csv=p=0 "$1" | tail -1 | tr -d ','; }

d_in=$(dur "$entrada"); d_out=$(dur "$parte")
f_in=$(paq "$entrada"); f_out=$(paq "$parte")
a_in=$(adur "$entrada"); a_out=$(adur "$parte")
tam_in=$(stat -c %s "$entrada"); tam_out=$(stat -c %s "$parte")

fallos=""
awk -v a="$d_in" -v b="$d_out" 'BEGIN{d=a-b; if(d<0)d=-d; exit !(d<=0.1)}' || fallos="$fallos duración($d_in/$d_out)"
# Esperados: 50 fps sobre la línea de tiempo del máster (en títulos dañados rellena los huecos repitiendo el último fotograma)
awk -v a="$d_in" -v b="$f_out" 'BEGIN{r=b/(50*a); exit !(r>=0.99 && r<=1.01)}' || fallos="$fallos fotogramas($f_in/$f_out)"
if [ -n "$a_in" ]; then
  awk -v a="$a_in" -v b="${a_out:-0}" 'BEGIN{d=a-b; if(d<0)d=-d; exit !(d<=0.2)}' || fallos="$fallos audio($a_in/$a_out)"
fi
awk -v a="$tam_in" -v b="$tam_out" 'BEGIN{r=b/a; exit !(r>=0.8 && r<=6)}' || fallos="$fallos tamaño($tam_in/$tam_out)"

if [ -n "$fallos" ]; then
  mv "$parte" "$salida.fallo"
  echo "comprobar:$fallos"
  exit 2
fi
mv "$parte" "$salida"
echo "ok ${seg}s dur=${d_in} fotogramas=${f_in}->${f_out} MB=$((tam_in / 1000000))->$((tam_out / 1000000))"
