#!/bin/sh
# Starts the unpacked app: the menu points here. Only its own Python, and the encodes it starts inherit that.
home=$(dirname "$(readlink -f "$0")")
unset PYTHONHOME PYTHONPATH
export PYTHONNOUSERSITE=1 PYTHONUTF8=1 FIRMAMENT_DATA="${FIRMAMENT_DATA:-$(dirname "$(dirname "$home")")}"
cd "$home/app" && exec "$home/python/bin/python3" -B -u -m server "$@"
