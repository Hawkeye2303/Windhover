"""The Discord app's local named pipes (discord_presence/ipc.py, which has the protocol)."""
PIPE_PREFIX = "\\\\?\\pipe\\discord-ipc-"
PIPE_COUNT = 10


def open_pipe(prefix: str = ""):
    """The first of the Discord app's pipes that opens, as a binary stream; None when none
    does (Discord isn't running). Opening a missing pipe fails at once: nothing waits."""
    prefix = prefix or PIPE_PREFIX
    for i in range(PIPE_COUNT):
        try:
            return open(f"{prefix}{i}", "r+b", buffering=0)
        except OSError:
            continue
    return None
