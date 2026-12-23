#!/bin/sh
# Firmament: unpacks the app and its own Python once per version, puts it in the menu (Linux), and runs it in this terminal.
set -eu
mac=$([ "$(uname)" = Darwin ] && echo 1 || true)
if [ -n "$mac" ]; then data=$HOME/Library/Application\ Support/Firmament; else data=${XDG_DATA_HOME:-$HOME/.local/share}/firmament; fi
data=${FIRMAMENT_DATA:-$data}
versions=$data/app
home=$versions/@VERSION@
hex=[0-9a-f][0-9a-f][0-9a-f][0-9a-f]
hex=$hex$hex$hex$hex  # the name of a version: nothing else in that folder is ours to remove
if [ ! -d "$home" ]; then
  echo "Preparant Firmament. Només passa el primer cop."
  mkdir -p "$versions"
  for old in "$versions"/$hex.*.part; do  # left by a start that was cut
    pid=${old%.part}
    [ ! -d "$old" ] || kill -0 "${pid##*.}" 2>/dev/null || rm -rf "$old"
  done
  part=$home.$$.part
  mkdir "$part"
  tail -n +@LINES@ "$0" | tar -xzf - -C "$part" || { rm -rf "$part"; echo "El fitxer de Firmament és incomplet o el disc és ple. Torna'l a baixar." >&2; exit 1; }
  "$part/python/bin/python3" -IS -c 'import os, sys; os.rename(*sys.argv[1:])' "$part" "$home" 2>/dev/null || { [ -d "$home" ] && rm -rf "$part"; }  # another start got there first
  # An encode started by an old version keeps its files. Only the name is compared: ps may not print an accent of the path.
  if programs=$(ps -eww -o args= 2>/dev/null) && [ -n "$programs" ]; then
    for old in "$versions"/$hex; do
      [ "$old" = "$home" ] || [ ! -d "$old" ] && continue
      case $programs in *"/${old##*/}/"*) ;; *) rm -rf "$old" ;; esac
    done
  fi
  if [ -z "${FIRMAMENT_DATA:-}$mac" ]; then
    menu=${XDG_DATA_HOME:-$HOME/.local/share}/applications
    mkdir -p "$menu"
    printf '%s\n' '[Desktop Entry]' 'Type=Application' 'Name=Firmament' 'Comment=Encodes de vídeo' "Exec=\"$home/firmament.sh\"" \
      "Icon=$home/firmament.svg" 'Terminal=true' 'Categories=AudioVideo;Video;' > "$menu/firmament.desktop"
  fi
fi
export FIRMAMENT_DATA="$data"
exec "$home/firmament.sh" "$@"
