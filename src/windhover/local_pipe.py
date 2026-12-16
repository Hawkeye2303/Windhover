"""The app's local named pipe, without Qt (v0.74.0): its name for the app's QLocalServer
(single_instance.py) and its full Windows path for the browser extension's native host
(browser/host.py), which must start fast and never imports Qt.

The pipe exists only on this PC; the app's server lets only this Windows user connect
(QLocalServer.UserAccessOption). No network."""
import getpass

from . import APP_NAME

SERVER_NAME = f"{APP_NAME}-{getpass.getuser()}"
"""The pipe's name (v0.62.0; an older version's: migration.old_server_name)."""
PIPE_PATH = "\\\\.\\pipe\\" + SERVER_NAME
r"""Where Windows has it: \\.\pipe\<name> (QLocalServer's full server name on Windows)."""
