#!/bin/bash
# Builds the LuaJIT that Path of Building's Flatpak uses (its code needs newer Lua syntax than
# most distributions' LuaJIT) into .deps/lib. Needs git, make and a C compiler.
set -e
commit=a4c064539ea931274d407e1249b4bb575424a0f4
root=$(cd "$(dirname "$0")/../.." && pwd)
src="$root/.deps/luajit-src"
[ -d "$src" ] || git clone -q https://github.com/LuaJIT/LuaJIT.git "$src"
git -C "$src" checkout -q "$commit"
make -C "$src/src" -j"$(nproc)" BUILDMODE=dynamic TARGET_SONAME=libluajit-5.1.so.2 >/dev/null
mkdir -p "$root/.deps/lib"
install -m 644 "$src/src/libluajit.so" "$root/.deps/lib/libluajit-5.1.so.2"
echo "built $root/.deps/lib/libluajit-5.1.so.2"
