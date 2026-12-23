#!/usr/bin/env bash
# The number of the next version, from the tags vX.Y.Z and the titles merged since the last one.
# usage: packaging/version.sh auto|patch|minor|major       (auto: minor if there is a feat, patch if not)
set -euo pipefail
last="$(git tag --list 'v*' --merged HEAD --sort=-v:refname | grep -xE 'v[0-9]+\.[0-9]+\.[0-9]+' | head -1 || true)"
# This commit already has its version: a run that was cut is finished, not repeated with another number.
if [ -n "$last" ] && [ "$(git rev-parse "$last^{commit}")" = "$(git rev-parse HEAD)" ]; then echo "${last#v}"; exit; fi
IFS=. read -r major minor patch <<< "${last:-v0.0.0}"
major="${major#v}"
bump="$1"
if [ "$bump" = auto ]; then
  if git log --format=%s "${last:+$last..}HEAD" | grep -E '^feat(\([^)]*\))?!?: ' > /dev/null; then bump=minor; else bump=patch; fi
fi
case "$bump" in
  major) echo "$((major + 1)).0.0" ;;
  minor) echo "$major.$((minor + 1)).0" ;;
  patch) echo "$major.$minor.$((patch + 1))" ;;
  *) echo "auto, patch, minor or major" >&2; exit 2 ;;
esac
