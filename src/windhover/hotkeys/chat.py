"""One chat command as keyboard events: Enter, the text, Enter.

The text is sent as Unicode characters (KEYEVENTF_UNICODE), not virtual-key codes:
if the first Enter closes a half-typed chat line instead of opening the chat, the
characters that follow arrive as VK_PACKET and can't trigger game keybinds.
Enter is a normal key press.
"""
from dataclasses import dataclass
from typing import Protocol

VK_RETURN = 0x0D
SCAN_RETURN = 0x1C
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004

MAX_COMMAND_LENGTH = 100


@dataclass(frozen=True, slots=True)
class KeyEvent:
    vk: int
    scan: int
    flags: int


class InputSender(Protocol):
    def send_inputs(self, events: list[KeyEvent]) -> int: ...


def chat_command_events(command: str) -> list[KeyEvent]:
    """Key events for one chat command. Rejects anything that isn't a single /command line."""
    if (not command.startswith("/") or len(command) > MAX_COMMAND_LENGTH
            or not all(" " <= ch <= "~" for ch in command)):
        raise ValueError(f"not a single printable /command: {command!r}")
    enter = [KeyEvent(VK_RETURN, SCAN_RETURN, 0), KeyEvent(VK_RETURN, SCAN_RETURN, KEYEVENTF_KEYUP)]
    text = []
    for ch in command:
        text += [KeyEvent(0, ord(ch), KEYEVENTF_UNICODE),
                 KeyEvent(0, ord(ch), KEYEVENTF_UNICODE | KEYEVENTF_KEYUP)]
    return enter + text + enter


def send_chat_command(sender: InputSender, command: str) -> bool:
    """Send one chat command in a single SendInput call. True if Windows took all events."""
    events = chat_command_events(command)
    return sender.send_inputs(events) == len(events)
