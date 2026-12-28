"""Windows' names, taskbar and title bars."""
import ctypes
import winreg

NAME = "Windows"
START_AT_LOGIN = "Start with Windows"
TRAY_CLICK_OPENS_WINDOW = True
QT_KEY_NAMES: dict = {}
DIFFERENCES = ()

PERSONALIZE_KEY = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"
TASKBAR_LIGHT_VALUE = "SystemUsesLightTheme"
"""Settings > Personalisation > Colours > "Choose your default Windows mode": the taskbar's and
the tray's light or dark background (apps have their own setting, AppsUseLightTheme)."""


def set_app_id(app_id: str) -> bool:
    """This process' own AppUserModelID, so the taskbar button shows our window icon. Changes
    nothing outside this process."""
    try:
        fn = ctypes.WinDLL("shell32").SetCurrentProcessExplicitAppUserModelID
    except (OSError, AttributeError):
        return False
    fn.argtypes = (ctypes.c_wchar_p,)
    fn.restype = ctypes.c_long   # HRESULT
    return fn(app_id) == 0


def tray_is_light() -> bool:
    """Read-only; False (dark, Windows' default) when it can't be read."""
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, PERSONALIZE_KEY) as key:
            value, _kind = winreg.QueryValueEx(key, TASKBAR_LIGHT_VALUE)
        return bool(value)
    except (OSError, TypeError, ValueError):
        return False


def edge_held() -> bool:
    """Whether this thread is in Windows' own move or resize loop."""
    from .keys import in_move_size
    return in_move_size()
