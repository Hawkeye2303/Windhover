#!/bin/bash
# Builds the Linux (X11) version as a Flatpak (packaging/flatpak/).
#
#   tools/linux/build_flatpak.sh
#       From this folder as it is, and installs it for this user. Game data made before (README,
#       "Generate game data") is taken along: for yourself only.
#
#   tools/linux/build_flatpak.sh --bundle Windhover.flatpak [--with-game-data]
#       One file for others, and its .sha256 beside it; nothing is installed. It is made from the last commit's files
#       only, so nothing else in this folder gets in. The game's texts aren't in git: without
#       --with-game-data the regex builders and Find upgrades say that their data is missing.
#
# Needs flatpak with Flathub added for this user, and flatpak-builder (or its Flatpak,
# org.flatpak.Builder). The runtime comes from Flathub by itself.
set -euo pipefail
id=io.github.hawkeye2303.Windhover
root=$(cd "$(dirname "$0")/../.." && pwd)
work="${XDG_CACHE_HOME:-$HOME/.cache}/windhover-flatpak"
bundle="" game_data=""
while [ $# -gt 0 ]; do
  case $1 in
    --bundle) bundle=$(realpath -m -- "${2:?--bundle needs a file name}"); shift ;;
    --with-game-data) game_data=1 ;;
    *) echo "unknown: $1" >&2; exit 2 ;;
  esac
  shift
done
[ -z "$game_data" ] || [ -n "$bundle" ] || { echo "--with-game-data goes with --bundle" >&2; exit 2; }

if command -v flatpak-builder >/dev/null; then builder=(flatpak-builder)
else builder=(flatpak run org.flatpak.Builder); fi
mkdir -p "$work"
common=(--user --install-deps-from=flathub --force-clean --disable-rofiles-fuse --state-dir="$work/state")
manifest=packaging/flatpak/$id.yml

if [ -z "$bundle" ]; then
  cd "$work"
  exec "${builder[@]}" "${common[@]}" --install "$work/build" "$root/$manifest"
fi

clean=$(mktemp -d "$work/clean.XXXXXX")
trap 'rm -rf -- "$clean"' EXIT
mkdir "$clean/source"
git -C "$root" archive HEAD | tar -x -C "$clean/source"
if [ -n "$game_data" ]; then
  cp -r "$root/data/regex_own" "$root/data/currency_names.json" "$clean/source/data/"
fi
cd "$work"
"${builder[@]}" "${common[@]}" --repo="$clean/repo" "$clean/build" "$clean/source/$manifest"
mkdir -p "$(dirname "$bundle")"
flatpak build-bundle --runtime-repo=https://dl.flathub.org/repo/flathub.flatpakrepo \
  "$clean/repo" "$bundle" "$id"
cd "$(dirname "$bundle")"
sha256sum "$(basename "$bundle")" > "$bundle.sha256"
echo "$bundle"
