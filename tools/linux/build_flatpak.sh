#!/bin/bash
# Builds the Flatpak and installs it for this user. Needs, once:
#   flatpak install --user flathub org.flatpak.Builder org.freedesktop.Sdk//26.08
set -e
root=$(cd "$(dirname "$0")/../.." && pwd)
work="${XDG_CACHE_HOME:-$HOME/.cache}/windhover-flatpak"
mkdir -p "$work" && cd "$work"
flatpak run org.flatpak.Builder --user --install --force-clean --disable-rofiles-fuse \
  --state-dir="$work/state" "$work/build" "$root/packaging/flatpak/io.github.hawkeye2303.Windhover.yml"
