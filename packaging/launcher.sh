#!/bin/sh
# Firmament: unpacks the app and its own Python once per version, puts it in the menu (Linux), and runs it in this terminal.
set -eu
mac=$([ "$(uname)" = Darwin ] && echo 1 || true)
if [ -n "$mac" ]; then data=$HOME/Library/Application\ Support/Firmament; else data=${XDG_DATA_HOME:-$HOME/.local/share}/firmament; fi
data=${FIRMAMENT_DATA:-$data}
versions=$data/app
home=$versions/@VERSION@
if [ ! -d "$home" ]; then
  echo "Preparant Firmament. Només passa el primer cop."
  mkdir -p "$versions"
  part=$home.$$.part
  mkdir "$part"
  tail -n +@LINES@ "$0" | tar -xzf - -C "$part"
  "$part/python/bin/python3" -IS -c 'import os, sys; os.rename(*sys.argv[1:])' "$part" "$home" 2>/dev/null || { [ -d "$home" ] && rm -rf "$part"; }  # another start got there first
  for old in "$versions"/*; do
    [ "$old" = "$home" ] && continue
    case $old in *.part) continue ;; esac
    ps -eww -o args= | grep -F "$old/" | grep -vqF "grep -F" || rm -rf "$old"  # an encode started by it keeps its files
  done
  if [ -z "${FIRMAMENT_DATA:-}$mac" ]; then
    menu=${XDG_DATA_HOME:-$HOME/.local/share}/applications
    mkdir -p "$menu"
    printf '%s\n' '[Desktop Entry]' 'Type=Application' 'Name=Firmament' 'Comment=Encodes de vídeo' "Exec=\"$home/firmament.sh\"" \
      "Icon=$home/firmament.svg" 'Terminal=true' 'Categories=AudioVideo;Video;' > "$menu/firmament.desktop"
  fi
fi
export FIRMAMENT_DATA="$data"
exec "$home/firmament.sh" "$@"
