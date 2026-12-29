"""The Discord app's local sockets (discord_presence/ipc.py, which has the protocol).

Discord makes `discord-ipc-0` (to `-9`) in this user's runtime folder; its Flatpak and its Snap have
a folder of their own there. Only that folder is looked in: other users can't put a socket there."""
import os
import socket
from pathlib import Path

COUNT = 10
FOLDERS = ("", "app/com.discordapp.Discord", "app/com.discordapp.DiscordCanary", "snap.discord")


def _places(prefix: str):
    if prefix:
        yield prefix
        return
    runtime = os.environ.get("XDG_RUNTIME_DIR")
    if runtime:
        for folder in FOLDERS:
            yield str(Path(runtime, folder, "discord-ipc-"))


def open_pipe(prefix: str = ""):
    """The first of Discord's sockets that answers, as a binary stream; None when none does
    (Discord isn't running). A socket nobody serves is refused at once: nothing waits."""
    for place in _places(prefix):
        for i in range(COUNT):
            connection = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            try:
                connection.setblocking(False)   # a busy Discord is one that doesn't answer
                connection.connect(f"{place}{i}")
                connection.setblocking(True)
                return connection.makefile("rwb", buffering=0)
            except OSError:
                continue
            finally:
                connection.close()   # the stream keeps it open until its own close()
    return None
