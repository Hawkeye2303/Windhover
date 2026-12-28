"""macOS' names and ways."""

NAME = "macOS"
START_AT_LOGIN = "Start at login"
TRAY_CLICK_OPENS_WINDOW = False   # a click opens the menu there, which has "Open main window"
QT_KEY_NAMES = {"Ctrl": "Meta", "Meta": "Ctrl"}
"""Qt calls the Command key "Ctrl" and the Control key "Meta" there."""
DIFFERENCES = (
    "<b>The game window:</b> every 0.25 s macOS is asked which app is in front, by "
    "its bundle id only; window titles are never read. Whether the game is open is "
    "asked the same way, once a second.",
    "<b>Keyboard:</b> there is no keyboard hook and no helper process. While the "
    "game is in front, this tool's hotkeys are registered with macOS, which "
    "reports only those and keeps them from the game; no other key is ever seen.",
    "<b>Input to the game:</b> the same one action per key press. macOS allows it "
    "only with your permission (System & App Protection Override; Accessibility before "
    "macOS 27), which this tool uses for nothing else. If you give it for Path of "
    "Exile 2 only, the keys are sent to the game's process alone.",
    "<b>Mouse:</b> while one of the small windows is open, macOS reports left "
    "clicks in other apps, only so that such a click closes the window. No "
    "position, movement or other button is used, and no click is blocked.",
    "<b>Clipboard:</b> read once per key press, as on Windows, with the same check "
    "of a change counter first. macOS may ask you to allow it.",
    "<b>Screen:</b> never read: the Ritual and Runeshape prices aren't available, so "
    "poe.ninja is never asked and no item pictures are fetched for them.",
    "<b>Client.txt:</b> looked for in your Library's <i>Application Support</i> "
    "folder (the game's own folder there, then Steam's libraries). There is no "
    "registry.",
    "<b>Start at login:</b> one file in <i>~/Library/LaunchAgents</i>, only while "
    "you have it ticked.",
    "<b>Not available yet:</b> loot mode's key, the browser extension's helper, the "
    "Discord status and the comparison with Path of Building.",
)


def set_app_id(app_id: str) -> bool:
    return False   # a menu bar app, set up in game_windows.py


def tray_is_light() -> bool:
    return False   # not asked for yet


def edge_held() -> bool:
    return False   # not asked for yet: a drag counts as over a moment after its last step
