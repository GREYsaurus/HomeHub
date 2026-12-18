"""Give HomeHub its own icon and taskbar button on Windows.

HomeHub runs inside pythonw.exe, so by default Windows groups it with
Python and shows the Python logo. This gives the process its own app ID
and sets the window's icon. It also tells Windows how to relaunch the app
from a pinned taskbar button, so a pin keeps the HomeHub icon.
Everything here is best-effort: if any step fails, the app still runs.
"""

import ctypes
import logging
import os
import sys
from ctypes import wintypes
from pathlib import Path

log = logging.getLogger("homehub.icon")

APP_ID = "HomeHub.Desktop"
ICON_PATH = Path(__file__).parent / "web" / "homehub.ico"


def set_app_id():
    """Call before any window is created."""
    if os.name != "nt":
        return
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(ctypes.c_wchar_p(APP_ID))
    except Exception as exc:  # noqa: BLE001
        log.debug("AppUserModelID failed: %s", exc)


def apply_to_window(hwnd: int):
    if os.name != "nt" or not hwnd:
        return
    _set_icons(hwnd)
    _set_relaunch_props(hwnd)


def find_window(title="HomeHub") -> int:
    if os.name != "nt":
        return 0
    try:
        return ctypes.windll.user32.FindWindowW(None, title) or 0
    except Exception:  # noqa: BLE001
        return 0


# ---------------------------------------------------------------- icons
def _set_icons(hwnd):
    try:
        user32 = ctypes.windll.user32
        user32.LoadImageW.restype = wintypes.HANDLE
        user32.LoadImageW.argtypes = [wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT,
                                      ctypes.c_int, ctypes.c_int, wintypes.UINT]
        user32.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        IMAGE_ICON, LR_LOADFROMFILE, WM_SETICON = 1, 0x10, 0x80
        ICON_SMALL, ICON_BIG = 0, 1
        dpi = 96
        try:
            dpi = user32.GetDpiForWindow(wintypes.HWND(hwnd)) or 96
        except Exception:  # noqa: BLE001
            pass
        small_px = max(16, round(16 * dpi / 96))
        big_px = max(32, round(32 * dpi / 96))
        path = str(ICON_PATH)
        h_small = user32.LoadImageW(None, path, IMAGE_ICON, small_px, small_px, LR_LOADFROMFILE)
        h_big = user32.LoadImageW(None, path, IMAGE_ICON, big_px, big_px, LR_LOADFROMFILE)
        if h_small:
            user32.SendMessageW(hwnd, WM_SETICON, ICON_SMALL, h_small)
        if h_big:
            user32.SendMessageW(hwnd, WM_SETICON, ICON_BIG, h_big)
        # also set on the window class so Alt+Tab and re-creations pick it up
        set_class = getattr(user32, "SetClassLongPtrW", None) or user32.SetClassLongW
        set_class.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_void_p]
        if h_big:
            set_class(hwnd, -14, h_big)     # GCLP_HICON
        if h_small:
            set_class(hwnd, -34, h_small)   # GCLP_HICONSM
    except Exception as exc:  # noqa: BLE001
        log.debug("Setting window icon failed: %s", exc)


# ------------------------------------------- pinned-taskbar relaunch info
class GUID(ctypes.Structure):
    _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD),
                ("Data3", wintypes.WORD), ("Data4", ctypes.c_ubyte * 8)]

    def __init__(self, text):
        super().__init__()
        ctypes.oledll.ole32.CLSIDFromString(ctypes.c_wchar_p(text), ctypes.byref(self))


class PROPERTYKEY(ctypes.Structure):
    _fields_ = [("fmtid", GUID), ("pid", wintypes.DWORD)]


class PROPVARIANT(ctypes.Structure):
    _fields_ = [("vt", ctypes.c_ushort), ("r1", ctypes.c_ushort), ("r2", ctypes.c_ushort),
                ("r3", ctypes.c_ushort), ("pwszVal", ctypes.c_wchar_p), ("pad", ctypes.c_void_p)]


_AUMID_FMTID = "{9F4C2855-9F79-4B39-A8D0-E1D42DE1D5F3}"
_IID_IPROPERTYSTORE = "{886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99}"
VT_LPWSTR = 31


def _set_relaunch_props(hwnd):
    try:
        pythonw = Path(sys.executable).with_name("pythonw.exe")
        exe = pythonw if pythonw.exists() else Path(sys.executable)
        workdir = Path(__file__).resolve().parent.parent
        # pythonw has no working-dir option on relaunch, so use cmd's /d start
        relaunch = f'"{exe}" -m homehub' if Path.cwd() == workdir else \
            f'cmd /c cd /d "{workdir}" && start "" "{exe}" -m homehub'
        props = {
            5: APP_ID,                 # System.AppUserModel.ID
            2: relaunch,               # RelaunchCommand
            3: str(ICON_PATH),         # RelaunchIconResource
            4: "HomeHub",              # RelaunchDisplayNameResource
        }
        store = ctypes.c_void_p()
        iid = GUID(_IID_IPROPERTYSTORE)
        ctypes.oledll.shell32.SHGetPropertyStoreForWindow(
            wintypes.HWND(hwnd), ctypes.byref(iid), ctypes.byref(store))
        vtbl = ctypes.cast(store, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
        set_value = ctypes.WINFUNCTYPE(ctypes.HRESULT, ctypes.c_void_p,
                                       ctypes.POINTER(PROPERTYKEY), ctypes.POINTER(PROPVARIANT))(vtbl[6])
        commit = ctypes.WINFUNCTYPE(ctypes.HRESULT, ctypes.c_void_p)(vtbl[7])
        release = ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(vtbl[2])
        try:
            # the ID must be set last so Windows sees the relaunch info with it
            for pid in (2, 3, 4, 5):
                key = PROPERTYKEY(GUID(_AUMID_FMTID), pid)
                val = PROPVARIANT(vt=VT_LPWSTR, pwszVal=props[pid])
                set_value(store, ctypes.byref(key), ctypes.byref(val))
            try:
                commit(store)
            except OSError:
                pass
        finally:
            release(store)
    except Exception as exc:  # noqa: BLE001
        log.debug("Setting relaunch properties failed: %s", exc)
