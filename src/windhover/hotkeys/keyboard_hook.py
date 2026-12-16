"""The keyboard hook helper: keeps this tool's hotkeys from reaching the game.

Why (verified 2026-12-05, docs/tos-audit-step2.md): RegisterHotKey stops the key-down
message, but Windows still marks the key as held (GetAsyncKeyState) and delivers its
raw-input key-up, so PoE2 still sees e.g. the D of Ctrl+Alt+D (a movement key). A
WH_KEYBOARD_LL hook that swallows the key hides it completely.

Runs as its own small process (`pythonw -m windhover.hotkeys.keyboard_hook <parent pid>
[--lock <name>]`, started by hotkeys/hook_client.py on the real interpreter, in a job object
Windows ends with the app: winjob.py) so the hook callback never waits for the app's
Python interpreter lock, its UI or its log parsing: nothing else runs here. Its main
thread owns the message loop and the hook; the callback only compares the key with the
configured hotkeys and returns at once.

Rules (CLAUDE.md section 3; tests/test_keyboard_hook.py checks them):
- The hook is installed only while the app says PoE2 is in front ("on"), removed on
  "off", and gone when the app closes this process's input (or the process ends).
- Only real key presses count: injected keys (other tools, our own Ctrl+Alt+C) pass.
  Our own keys are recognised twice over: Windows' injected flag, and OWN_INPUT_MARKER in
  their extra information (v0.51.7: every event this tool sends carries it, hotkeys/win32.py).
- One helper at a time (v0.56.3): with `--lock <name>` it holds the named mutex
  Local\\<name> (the app passes its pipe's name plus -keyboard-helper); when another helper
  holds it for more than LOCK_WAIT_MS it says "error another keyboard helper is running"
  and ends without a hook.
- It ends when its app ends (v0.56.3): a thread waits on the app's process (`<parent pid>`)
  and stops the message loop, which removes the hook; also when the app closes our input.
- Tests (v0.56.3): with WINDHOVER_KEY_HOOK_OFF=1 in the environment (tests/__init__.py sets it)
  the helper runs its protocol but never installs a hook.
- It recognises only the configured hotkey combinations and swallows only those (their
  key-down, repeats and key-up). Every other key is passed on untouched, immediately.
- No key is ever stored, logged or sent anywhere. The only output is "ready", "error"
  and "hit <action>" for a configured hotkey; the app then runs that action through
  the same single-action path as WM_HOTKEY (focus re-check, debounce).

Protocol (one line each): app -> here: "on <action>:<modifiers>:<vk> ...", "off".
Here -> app: "ready", "hit <action>", "error <text>". Modifiers use MOD_ALT=1,
MOD_CONTROL=2, MOD_SHIFT=4 as in RegisterHotKey.
"""
import os
import queue
import sys
import threading

MOD_ALT, MOD_CONTROL, MOD_SHIFT = 0x0001, 0x0002, 0x0004
WM_KEYDOWN, WM_KEYUP, WM_SYSKEYDOWN, WM_SYSKEYUP = 0x0100, 0x0101, 0x0104, 0x0105
LLKHF_INJECTED = 0x10
OWN_INPUT_MARKER = 0x57484F56
"""The extra information ("WHOV") of every key event this tool sends (hotkeys/win32.py
`to_inputs`), so the hook can tell our own keystrokes from the user's (v0.51.7)."""
VK_SHIFT, VK_CONTROL, VK_MENU, VK_LWIN, VK_RWIN = 0x10, 0x11, 0x12, 0x5B, 0x5C


def not_a_real_press(flags: int, extra_info: int) -> bool:
    """True for a key event that wasn't typed on the keyboard: injected by any program
    (Windows' flag), or one of ours (our marker, even if the flag were ever missing). Such
    events never trigger and are never swallowed."""
    return bool(flags & LLKHF_INJECTED) or extra_info == OWN_INPUT_MARKER


class HotkeyMatcher:
    """Decides, per key event, whether it is one of our hotkeys. Pure (no Windows calls).

    State: only `held`, the virtual keys of *our hotkeys* currently held down (so their
    repeats and key-up are swallowed too). Nothing about other keys is kept."""

    def __init__(self, keys: dict[tuple[int, int], str] | None = None):
        self.keys: dict[tuple[int, int], str] = dict(keys or {})
        self.vks = frozenset(vk for _, vk in self.keys)
        self.held: set[int] = set()

    def decide(self, vk: int, down: bool, injected: bool,
               modifiers: "callable") -> tuple[bool, str | None]:
        """-> (swallow, action to report or None). `modifiers()` returns the MOD_* flags
        held right now; it is only called for one of our hotkeys' keys."""
        if vk not in self.vks:
            return False, None
        if injected:
            # Injected keys always pass untouched and never change `held` (v0.51.0): loot
            # mode's hotkey is Ctrl+Alt+C itself, so the app's own injected C (its one item
            # copy) arrives while the user's real C is still held; before, it was taken for
            # an auto-repeat of the held hotkey and swallowed, and the game never copied.
            return False, None
        if not down:
            if vk in self.held:
                self.held.discard(vk)
                return True, None
            return False, None
        if vk in self.held:
            return True, None            # auto-repeat of a hotkey being held
        action = self.keys.get((modifiers(), vk))
        if action is None:
            return False, None
        self.held.add(vk)
        return True, action


def parse_on(line: str) -> dict[tuple[int, int], str]:
    """'on price_check:3:68 hideout:0:116' -> {(3, 68): 'price_check', (0, 116): 'hideout'}."""
    keys = {}
    for part in line.split()[1:]:
        action, mods, vk = part.rsplit(":", 2)
        if not action.isidentifier():
            raise ValueError(f"bad action {action!r}")
        keys[(int(mods), int(vk))] = action
    return keys


def format_on(keys: dict[str, tuple[int, int]]) -> str:
    """{'price_check': (3, 68)} -> 'on price_check:3:68' (the app's side)."""
    return "on " + " ".join(f"{a}:{m}:{v}" for a, (m, v) in sorted(keys.items()))


# ---- Windows (stdlib ctypes) ----

if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    LRESULT = ctypes.c_ssize_t
    HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)

    class KBDLLHOOKSTRUCT(ctypes.Structure):
        _fields_ = [("vkCode", wintypes.DWORD), ("scanCode", wintypes.DWORD),
                    ("flags", wintypes.DWORD), ("time", wintypes.DWORD),
                    ("dwExtraInfo", ctypes.c_size_t)]

    _user32.SetWindowsHookExW.argtypes = (ctypes.c_int, HOOKPROC, wintypes.HINSTANCE,
                                          wintypes.DWORD)
    _user32.SetWindowsHookExW.restype = wintypes.HHOOK
    _user32.UnhookWindowsHookEx.argtypes = (wintypes.HHOOK,)
    _user32.CallNextHookEx.argtypes = (wintypes.HHOOK, ctypes.c_int, wintypes.WPARAM,
                                       wintypes.LPARAM)
    _user32.CallNextHookEx.restype = LRESULT
    _user32.GetAsyncKeyState.argtypes = (ctypes.c_int,)
    _user32.GetAsyncKeyState.restype = ctypes.c_short
    _user32.PostThreadMessageW.argtypes = (wintypes.DWORD, wintypes.UINT, wintypes.WPARAM,
                                           wintypes.LPARAM)
    _user32.AllowSetForegroundWindow.argtypes = (wintypes.DWORD,)

WH_KEYBOARD_LL = 13
WM_QUIT = 0x0012
WM_APP_ON, WM_APP_OFF = 0x8001, 0x8002
SYNCHRONIZE = 0x00100000
INFINITE = 0xFFFFFFFF
WAIT_OBJECT_0, WAIT_ABANDONED = 0x0, 0x80
LOCK_WAIT_MS = 3000
"""How long a new helper waits for an old one to let go of the lock (a restart: the old
one is ending); then it refuses to run."""
LOCK_REFUSED = "another keyboard helper is running"
"""The error text of a helper that didn't get the lock (sent as "error <text>", exit 3)."""
NO_HOOK_ENV = "WINDHOVER_KEY_HOOK_OFF"
"""Set to 1 (the tests): the protocol runs, the hook is never installed."""


def parse_args(argv: list[str]) -> tuple[int, str]:
    """['<parent pid>', '--lock', '<name>'] -> (parent pid or 0, lock name or '')."""
    args = list(argv[1:])
    parent = int(args[0]) if args and args[0].isdigit() else 0
    lock = ""
    if "--lock" in args and args.index("--lock") + 1 < len(args):
        lock = args[args.index("--lock") + 1]
    return parent, lock


def take_lock(name: str):
    """The named mutex Local\\<name>: its handle when this helper holds it, None when
    another helper does (after LOCK_WAIT_MS). A lock left by a helper that ended without
    releasing it ("abandoned") is taken over."""
    _kernel32.CreateMutexW.restype = ctypes.c_void_p
    _kernel32.CreateMutexW.argtypes = (ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR)
    _kernel32.WaitForSingleObject.argtypes = (ctypes.c_void_p, wintypes.DWORD)
    _kernel32.WaitForSingleObject.restype = wintypes.DWORD
    handle = _kernel32.CreateMutexW(None, False, "Local\\" + name)
    if not handle:
        return None
    if _kernel32.WaitForSingleObject(handle, LOCK_WAIT_MS) in (WAIT_OBJECT_0, WAIT_ABANDONED):
        return handle
    return None


def watch_parent(parent_pid: int, thread_id: int) -> None:
    """Stops the message loop (which removes the hook) as soon as the app's process ends,
    also after a crash; at once when it is already gone."""
    _kernel32.OpenProcess.restype = ctypes.c_void_p
    _kernel32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    _kernel32.WaitForSingleObject.argtypes = (ctypes.c_void_p, wintypes.DWORD)
    _kernel32.WaitForSingleObject.restype = wintypes.DWORD
    handle = _kernel32.OpenProcess(SYNCHRONIZE, False, parent_pid)

    def wait() -> None:
        if handle:
            _kernel32.WaitForSingleObject(handle, INFINITE)
        _user32.PostThreadMessageW(thread_id, WM_QUIT, 0, 0)

    threading.Thread(target=wait, daemon=True).start()


def held_modifiers() -> int:
    """MOD_* flags of the modifier keys held now (Win held = no hotkey of ours matches)."""
    down = lambda vk: _user32.GetAsyncKeyState(vk) & 0x8000
    if down(VK_LWIN) or down(VK_RWIN):
        return -1
    return ((MOD_CONTROL if down(VK_CONTROL) else 0) | (MOD_ALT if down(VK_MENU) else 0)
            | (MOD_SHIFT if down(VK_SHIFT) else 0))


def make_hook_proc(matcher_ref: list, hits: "queue.SimpleQueue", parent_pid: int):
    """The hook callback. matcher_ref[0] is the current HotkeyMatcher (swapped whole when
    the keys change). Only compares and returns; a hit is put on `hits` (never blocks)."""

    def proc(code, wparam, lparam):
        if code == 0:
            info = ctypes.cast(lparam, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
            swallow, action = matcher_ref[0].decide(
                info.vkCode, wparam in (WM_KEYDOWN, WM_SYSKEYDOWN),
                not_a_real_press(info.flags, info.dwExtraInfo), held_modifiers)
            if swallow:
                if action is not None:
                    if parent_pid:   # lets the app bring its price window to the front
                        _user32.AllowSetForegroundWindow(parent_pid)
                    hits.put(action)
                return 1
        return _user32.CallNextHookEx(None, code, wparam, lparam)

    return HOOKPROC(proc)


def _send(text: str) -> None:
    """The only output: protocol lines to the app (never key data)."""
    sys.stdout.write(text + "\n")
    sys.stdout.flush()


def main(argv: list[str]) -> int:
    parent_pid, lock_name = parse_args(argv)
    if lock_name and take_lock(lock_name) is None:
        _send("error another keyboard helper is running")   # = LOCK_REFUSED (tests check)
        return 3
    hooking = os.environ.get(NO_HOOK_ENV) != "1"
    matcher_ref = [HotkeyMatcher()]
    pending: list[HotkeyMatcher] = []
    hits: queue.SimpleQueue = queue.SimpleQueue()
    proc = make_hook_proc(matcher_ref, hits, parent_pid)
    thread_id = _kernel32.GetCurrentThreadId()
    msg = wintypes.MSG()
    _user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 0)   # create this thread's queue

    def read_commands():
        try:
            for line in sys.stdin:
                line = line.strip()
                if line.startswith("on"):
                    try:
                        pending.append(HotkeyMatcher(parse_on(line)))
                    except ValueError:
                        hits.put(None)   # reported as an error by the writer
                        continue
                    _user32.PostThreadMessageW(thread_id, WM_APP_ON, 0, 0)
                elif line == "off":
                    _user32.PostThreadMessageW(thread_id, WM_APP_OFF, 0, 0)
        finally:   # the app closed our input or ended: remove the hook and exit
            _user32.PostThreadMessageW(thread_id, WM_QUIT, 0, 0)

    def write_hits():
        while True:
            action = hits.get()
            _send(f"hit {action}" if action else "error bad hotkey list")

    threading.Thread(target=read_commands, daemon=True).start()
    threading.Thread(target=write_hits, daemon=True).start()
    if parent_pid:
        watch_parent(parent_pid, thread_id)
    _send("ready")
    hook = None
    while _user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
        if msg.message == WM_APP_ON:
            while pending:
                matcher_ref[0] = pending.pop(0)
            if hook is None and hooking:
                hook = _user32.SetWindowsHookExW(WH_KEYBOARD_LL, proc, None, 0)
                if not hook:
                    _send("error keyboard hook refused by Windows")
        elif msg.message == WM_APP_OFF and hook is not None:
            _user32.UnhookWindowsHookEx(hook)
            hook = None
            matcher_ref[0] = HotkeyMatcher(matcher_ref[0].keys)   # forget held keys
    if hook is not None:
        _user32.UnhookWindowsHookEx(hook)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
