#!/usr/bin/env bash
# usage: packages.sh PACKAGE...   Installs Ubuntu packages on GitHub's runner. Some days its mirror takes 20 minutes for what is a matter of
# seconds: a download that takes more than two is left for Ubuntu's own. Only downloading has a limit: an installation cut in the middle leaves dpkg broken.
set -euo pipefail
mirrors=/etc/apt/apt-mirrors.txt
download() {
  sudo timeout --kill-after=10 "$1" apt-get update -q &&
    sudo timeout --kill-after=10 "$1" apt-get install -qy --no-install-recommends --download-only "${@:2}"
}
if ! download 120 "$@"; then
  if [ -f "$mirrors" ]; then
    echo "::notice::The package mirror is slow or down: trying Ubuntu's own"
    echo https://archive.ubuntu.com/ubuntu/ | sudo tee "$mirrors" > /dev/null
  else
    echo "::warning::The packages are slow or do not come, and there is no $mirrors to change: trying again"
  fi
  download 300 "$@"
fi
sudo apt-get install -qy --no-install-recommends "$@"
