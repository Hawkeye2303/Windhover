"""Linux' names and ways."""

NAME = "Linux"
START_AT_LOGIN = "Start at login"
TRAY_CLICK_OPENS_WINDOW = True
QT_KEY_NAMES: dict = {}
DIFFERENCES = (
    "<b>The game window:</b> every 0.25 s the X server is asked which window is in front, by its "
    "title and class only. Whether the game is open is asked the same way.",
    "<b>Keyboard:</b> there is no keyboard hook and no helper process. While the game is in front, "
    "this tool's hotkeys are taken from the X server (<i>XGrabKey</i>), which reports only those and "
    "keeps them from the game. In a Wayland session they are off.",
    "<b>Input to the game:</b> one item copy per key press, sent with the X server's test "
    "keys (<i>XTEST</i>), and only when the game's window has the keyboard at that moment. When you "
    "press a hotkey, its own key is also let go for the game, so that the game doesn't take it for held.",
    "<b>Go to hideout</b> (F5 unless you changed it) is pasted, because typed letters would arrive as "
    "real key presses: the press puts <i>/hideout</i> on the clipboard and sends Enter and Ctrl+V, and "
    "the last Enter only when the game's Wine has asked for that text. Meanwhile this tool sees which "
    "programs ask for the text it put there. <b>A press clears what you had copied:</b> it is neither read nor "
    "put back, and /hideout is taken off the clipboard again. Nothing else is ever pasted.",
    "<b>Mouse:</b> while one of the small windows is open, the X server sends a copy of mouse "
    "presses, only so that a left click elsewhere closes the window. No click is blocked.",
    "<b>Key and mouse presses while the Ritual prices show:</b> the X server sends a copy of "
    "them, only so that a new press closes the prices. It ends with them, and which key it was is "
    "never shown, stored or logged.",
    "<b>Clipboard:</b> read once per key press, as on Windows. X11 has no change counter, so for about "
    "a second after such a press the X server says when the clipboard gets a new owner, and "
    "nothing about what is in it.",
    "<b>Screen:</b> one picture per press of the price key, as on Windows, for the Ritual prices only: "
    "the Runeshape prices aren't available.",
    "<b>Client.txt:</b> looked for in the libraries of Steam (its Flatpak and Snap too). There is no "
    "registry.",
    "<b>Path of Building:</b> its Flatpak's files and builds are read, never changed, and run with a "
    "LuaJIT of this system.",
    "<b>Start at login:</b> one file in <i>~/.config/autostart</i>, only while you have it ticked.",
    "<b>Browser extension:</b> for Firefox and Zen too. Its helper is started by <i>browser_host/host.sh</i> in "
    "this tool's data folder. There is no registry: only when you click Install, each browser's own folder for "
    "helpers gets one link to the helper's description. Remove deletes the links.",
    "<b>Not available yet:</b> loot mode's key, the Runeshape prices and the Discord status.",
)


def set_app_id(app_id: str) -> bool:
    return False   # the desktop finds the icon by the window's class


def tray_is_light() -> bool:
    return False   # not asked for yet


def edge_held() -> bool:
    return False   # not asked for yet: a drag counts as over a moment after its last step
