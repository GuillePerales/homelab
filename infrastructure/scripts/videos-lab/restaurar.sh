#!/usr/bin/env bash
# Restaura un vídeo PAL entrelazado dentro del LXC videos-lab: desentrelaza a 50 fps, escala x2 con
# Real-ESRGAN y codifica en HEVC con la GPU; el audio se copia. Trabaja por trozos para que los
# fotogramas no llenen el disco. Imprime los segundos gastados en cada fase.
#
# Uso: restaurar.sh <entrada> <salida.mkv> [segundos]
set -euo pipefail

entrada=$1
salida=$2
total=${3:-$(ffprobe -v error -show_entries format=duration -of csv=p=0 "$entrada")}
total=${total%.*}
trozo=10
re=/opt/realesrgan

tmp=$(mktemp -d /var/tmp/restaurar.XXXXXX)
trap 'rm -rf "$tmp"' EXIT

t_extraer=0
t_escalar=0
t_codificar=0
n=0
for ((ini = 0; ini < total; ini += trozo)); do
  dur=$((total - ini < trozo ? total - ini : trozo))
  mkdir "$tmp/in" "$tmp/out"
  parte=$(printf '%s/parte%05d.mkv' "$tmp" "$n")

  t=$SECONDS
  ffmpeg -nostdin -v error -ss "$ini" -t "$dur" -i "$entrada" -vf bwdif=mode=send_field "$tmp/in/%08d.png"
  t_extraer=$((t_extraer + SECONDS - t))

  t=$SECONDS
  "$re/realesrgan-ncnn-vulkan" -i "$tmp/in" -o "$tmp/out" -m "$re/models" -n realesr-animevideov3 -s 2 -f png \
    >"$tmp/escalado.log" 2>&1 || { cat "$tmp/escalado.log" >&2; exit 1; }
  t_escalar=$((t_escalar + SECONDS - t))

  t=$SECONDS
  ffmpeg -nostdin -v error -framerate 50 -i "$tmp/out/%08d.png" -vf setdar=4/3,format=yuv420p \
    -c:v hevc_nvenc -preset p5 -rc vbr -cq 22 -b:v 0 -bf 0 "$parte"
  t_codificar=$((t_codificar + SECONDS - t))

  echo "file '$parte'" >>"$tmp/lista.txt"
  rm -rf "$tmp/in" "$tmp/out"
  n=$((n + 1))
done

ffmpeg -nostdin -v error -y -f concat -safe 0 -i "$tmp/lista.txt" -t "$total" -i "$entrada" \
  -map 0:v:0 -map 1:a? -c copy "$salida"
echo "video=${total}s extraer=${t_extraer}s escalar=${t_escalar}s codificar=${t_codificar}s"
