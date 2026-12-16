"""The Path of Building worker: `python -m windhover.pob.worker --pob <folder> --parent <pid>`.

A separate, below-normal-priority process that loads the user's installed PoB (pob/lua_host.py,
pob/lua/headless.lua) and answers one JSON request per line on stdin with one JSON line on
stdout: {"id": n, "method": "...", "params": {...}} → {"id": n, "ok": true, "result": ...} or
{"id": n, "ok": false, "error": "..."}. The first line it writes is {"ready": true, ...} once
PoB has started (or {"ready": false, "error": ...}).

It ends when stdin closes (the app closed it or ended) and when the app's process is gone
(a thread waits on the parent's process handle, so even a calculation that hangs can't keep
it alive). The app also puts it in a Windows job object that kills it with the app
(pob/client.py). It never writes files, never uses the network (PoB's are switched off in
headless.lua) and never touches the game, the clipboard or input.
"""
import argparse
import ctypes
import json
import os
import sys
import threading
from pathlib import Path

LUA_DIR = Path(__file__).resolve().parent / "lua"
BELOW_NORMAL_PRIORITY_CLASS = 0x4000
SYNCHRONIZE = 0x00100000
INFINITE = 0xFFFFFFFF


def lower_priority() -> None:
    if sys.platform == "win32":
        kernel32 = ctypes.WinDLL("kernel32")
        kernel32.GetCurrentProcess.restype = ctypes.c_void_p
        kernel32.SetPriorityClass.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        kernel32.SetPriorityClass(kernel32.GetCurrentProcess(), BELOW_NORMAL_PRIORITY_CLASS)


def exit_with_parent(parent_pid: int) -> None:
    """Ends this process as soon as the app's process ends (also after a crash)."""
    if sys.platform != "win32" or not parent_pid:
        return
    kernel32 = ctypes.WinDLL("kernel32")
    kernel32.OpenProcess.restype = ctypes.c_void_p
    kernel32.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
    kernel32.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    handle = kernel32.OpenProcess(SYNCHRONIZE, False, parent_pid)
    if not handle:
        os._exit(3)          # the app is already gone

    def wait() -> None:
        kernel32.WaitForSingleObject(handle, INFINITE)
        os._exit(0)

    threading.Thread(target=wait, name="parent-watch", daemon=True).start()


def start_pob(folder: Path):
    """Boots PoB headless in this process. Returns (host, ping result)."""
    from .lua_host import LuaHost
    os.chdir(folder)                    # PoB loads its files by relative path
    host = LuaHost(folder)
    root = folder.as_posix().replace("\\", "/").replace('"', '\\"')
    host.run(f'package.path = "{root}/lua/?.lua;{root}/lua/?/init.lua;" .. package.path\n'
             f'package.cpath = "{root}/?.dll;" .. package.cpath', "paths")
    host.run_file(LUA_DIR / "headless.lua")
    bridge = (LUA_DIR / "bridge.lua").as_posix().replace('"', '\\"')
    host.run(f'local b = dofile("{bridge}")\n'
             'function windhover_dispatch(text) return b.handle_json(text) end', "bridge")
    ping = json.loads(host.call("windhover_dispatch", json.dumps({"method": "ping"})))
    return host, ping.get("result", {})


def serve(host, inp, out) -> None:
    for line in inp:
        line = line.strip()
        if not line:
            continue
        try:
            request = json.loads(line)
            ident = request.get("id")
            answer = json.loads(host.call("windhover_dispatch", json.dumps(
                {"method": request.get("method"), "params": request.get("params") or {}})))
        except Exception as exc:            # a broken request or a Lua error: answer it
            ident = locals().get("ident")
            answer = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
        answer["id"] = ident
        out.write(json.dumps(answer) + "\n")
        out.flush()


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--pob", required=True)
    parser.add_argument("--parent", type=int, default=0)
    args = parser.parse_args(argv)
    # Our answers get their own copy of stdout; anything else written to stdout (PoB's
    # messages, a DLL's printf) goes to stderr, so it can't break the protocol.
    out = os.fdopen(os.dup(1), "w", encoding="utf-8", newline="\n")
    os.dup2(2, 1)
    sys.stdout = sys.stderr
    inp = open(sys.stdin.fileno(), encoding="utf-8", closefd=False)
    lower_priority()
    exit_with_parent(args.parent)
    try:
        host, ping = start_pob(Path(args.pob))
    except Exception as exc:
        out.write(json.dumps({"ready": False, "error": f"{type(exc).__name__}: {exc}"}) + "\n")
        out.flush()
        return 2
    out.write(json.dumps({"ready": True, **ping}) + "\n")
    out.flush()
    serve(host, inp, out)
    os._exit(0)          # skip Lua/DLL teardown: nothing to save, and it can be slow


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
