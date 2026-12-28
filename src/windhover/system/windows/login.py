"""What starts when the player logs in to Windows: one value in the user's Run key
(config/startup.py, which decides what is ours)."""

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"


class WinRunKey:
    """The real HKCU Run key (stdlib winreg)."""

    def values(self) -> dict[str, str]:
        import winreg
        found = {}
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
                for i in range(winreg.QueryInfoKey(key)[1]):
                    name, value, kind = winreg.EnumValue(key, i)
                    if kind in (winreg.REG_SZ, winreg.REG_EXPAND_SZ):
                        found[name] = value
        except FileNotFoundError:
            pass
        return found

    def set(self, name: str, command: str) -> None:
        import winreg
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
            winreg.SetValueEx(key, name, 0, winreg.REG_SZ, command)

    def delete(self, name: str) -> None:
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
                winreg.DeleteValue(key, name)
        except FileNotFoundError:
            pass


entries = WinRunKey
