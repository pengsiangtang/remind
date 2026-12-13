"""Win32 operations kept out of the reminder and scheduling logic."""
import ctypes as ct
import os
import subprocess
from ctypes import wintypes as wt
from pathlib import Path

user32 = ct.WinDLL("user32", use_last_error=True)
kernel32 = ct.WinDLL("kernel32", use_last_error=True)
kernel32.CreateMutexW.argtypes = (ct.c_void_p, wt.BOOL, wt.LPCWSTR)
kernel32.CreateMutexW.restype = wt.HANDLE
kernel32.CloseHandle.argtypes = (wt.HANDLE,)
kernel32.GetTickCount.restype = wt.DWORD
user32.GetAncestor.argtypes = (wt.HWND, wt.UINT)
user32.GetAncestor.restype = wt.HWND
user32.SetWindowPos.argtypes = (
    wt.HWND, wt.HWND, ct.c_int, ct.c_int, ct.c_int, ct.c_int, wt.UINT,
)


class LastInput(ct.Structure):
    _fields_ = [("size", wt.UINT), ("tick", wt.DWORD)]


def idle_seconds():
    """Seconds since the last keyboard or mouse input."""
    info = LastInput(ct.sizeof(LastInput))
    if not user32.GetLastInputInfo(ct.byref(info)):
        raise ct.WinError(ct.get_last_error())
    return ((kernel32.GetTickCount() - info.tick) & 0xFFFFFFFF) / 1000


def active():
    return idle_seconds() < 60


user32.GetAsyncKeyState.argtypes = (ct.c_int,)
user32.GetAsyncKeyState.restype = ct.c_short


def escape_shortcut(vk, flags):
    """True for keys that leave a full-screen window: Windows keys, Alt+Tab, Alt+Esc, Alt+F4,
    Ctrl+Esc and Ctrl+Shift+Esc (Task Manager). Ctrl+Alt+Del cannot be blocked by any app."""
    alt = bool(flags & 0x20)  # LLKHF_ALTDOWN
    ctrl = bool(user32.GetAsyncKeyState(0x11) & 0x8000)
    if vk in (0x5B, 0x5C):
        return True
    if alt and vk in (0x09, 0x1B, 0x73):
        return True
    return ctrl and vk == 0x1B


user32.OpenInputDesktop.argtypes = (wt.DWORD, wt.BOOL, wt.DWORD)
user32.OpenInputDesktop.restype = wt.HANDLE
user32.CloseDesktop.argtypes = (wt.HANDLE,)
user32.GetUserObjectInformationW.argtypes = (wt.HANDLE, ct.c_int, ct.c_void_p, wt.DWORD,
                                             ct.POINTER(wt.DWORD))
user32.GetForegroundWindow.restype = wt.HWND
user32.GetWindowThreadProcessId.argtypes = (wt.HWND, ct.POINTER(wt.DWORD))
kernel32.OpenProcess.argtypes = (wt.DWORD, wt.BOOL, wt.DWORD)
kernel32.OpenProcess.restype = wt.HANDLE
kernel32.QueryFullProcessImageNameW.argtypes = (wt.HANDLE, wt.DWORD, wt.LPWSTR, ct.POINTER(wt.DWORD))


def locked():
    """True while the lock screen (or another secure screen) is showing."""
    desktop = user32.OpenInputDesktop(0, False, 0x0001)  # DESKTOP_READOBJECTS
    if not desktop:
        return True  # Windows refuses this while the screen is locked.
    try:
        name = ct.create_unicode_buffer(64)
        if user32.GetUserObjectInformationW(desktop, 2, name, ct.sizeof(name), None):  # UOI_NAME
            if name.value.lower() != "default":
                return True
    finally:
        user32.CloseDesktop(desktop)
    # The Windows 10/11 lock screen app can also sit in front of the normal desktop.
    process_id = wt.DWORD()
    window = user32.GetForegroundWindow()
    if not window or not user32.GetWindowThreadProcessId(window, ct.byref(process_id)):
        return False
    process = kernel32.OpenProcess(0x1000, False, process_id.value)  # QUERY_LIMITED_INFORMATION
    if not process:
        return False
    try:
        path = ct.create_unicode_buffer(512)
        size = wt.DWORD(len(path))
        if not kernel32.QueryFullProcessImageNameW(process, 0, path, ct.byref(size)):
            return False
        return path.value.lower().endswith("\\lockapp.exe")
    finally:
        kernel32.CloseHandle(process)


APP_ID = "Remind"
TOAST_SCRIPT = r"""
[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] > $null
[Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime] > $null
$xml = New-Object Windows.Data.Xml.Dom.XmlDocument
$xml.LoadXml($env:REMIND_TOAST_XML)
$toast = [Windows.UI.Notifications.ToastNotification]::new($xml)
$toast.Tag = $env:REMIND_TOAST_TAG
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($env:REMIND_APP_ID).Show($toast)
"""


def register_app():
    """Register Remind's notification identity so Windows Settings lists it by name."""
    import winreg
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, rf"Software\Classes\AppUserModelId\{APP_ID}") as key:
        winreg.SetValueEx(key, "DisplayName", 0, winreg.REG_SZ, "Remind")


def show_toast(title, message, tag, priority=False, silent=False):
    """Show a Windows notification. Priority ones are marked important so they can pass Do Not Disturb."""
    from xml.sax.saxutils import escape
    scenario = ' scenario="urgent"' if priority else ""
    sound = '<audio silent="true"/>' if silent else '<audio src="ms-winsoundevent:Notification.Default"/>'
    xml = (f'<toast{scenario}><visual><binding template="ToastGeneric">'
           f"<text>{escape(title)}</text><text>{escape(message)}</text>"
           f"</binding></visual>{sound}</toast>")
    # The XML travels in environment variables, so message text never becomes PowerShell code.
    env = dict(os.environ, REMIND_TOAST_XML=xml, REMIND_TOAST_TAG=tag, REMIND_APP_ID=APP_ID)
    subprocess.Popen(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", TOAST_SCRIPT],
                     env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)


def single_instance(name):
    handle = kernel32.CreateMutexW(None, False, f"Local\\Remind-{name}")
    error = ct.get_last_error()
    if not handle:
        raise ct.WinError(error)
    if error == 183:
        kernel32.CloseHandle(handle)
        return None
    return handle


def enable_per_monitor_dpi():
    try:
        user32.SetProcessDpiAwarenessContext(ct.c_void_p(-4))
    except AttributeError:
        user32.SetProcessDPIAware()


def monitors():
    bounds = []
    callback_type = ct.WINFUNCTYPE(wt.BOOL, wt.HMONITOR, wt.HDC, ct.POINTER(wt.RECT), wt.LPARAM)

    @callback_type
    def collect(monitor, dc, rect, data):
        box = rect.contents
        bounds.append((box.left, box.top, box.right - box.left, box.bottom - box.top))
        return True

    if not user32.EnumDisplayMonitors(None, None, collect, 0):
        raise ct.WinError(ct.get_last_error())
    return bounds


def position(window, bounds):
    x, y, width, height = bounds
    window.geometry(f"{width}x{height}+0+0")
    window.update_idletasks()
    outer = user32.GetAncestor(window.winfo_id(), 2)
    if not user32.SetWindowPos(outer, -1, x, y, width, height, 0x0010):
        raise ct.WinError(ct.get_last_error())


def lock():
    executable = Path(os.environ["SystemRoot"]) / "System32" / "rundll32.exe"
    subprocess.Popen([str(executable), "user32.dll,LockWorkStation"],
                     creationflags=subprocess.CREATE_NO_WINDOW)


class ScreenColor:
    """Apply the Windows full-screen grayscale transform to the desktop."""
    matrix = ct.c_float * 25
    gray = matrix(
        .3, .3, .3, 0, 0,
        .6, .6, .6, 0, 0,
        .1, .1, .1, 0, 0,
        0, 0, 0, 1, 0,
        0, 0, 0, 0, 1,
    )
    identity = matrix(*(float(index % 6 == 0) for index in range(25)))

    def __init__(self):
        self.dll = ct.WinDLL("Magnification", use_last_error=True)
        if not self.dll.MagInitialize():
            raise OSError("Windows could not initialize desktop color effects.")

    def set(self, enabled):
        current = self.matrix()
        if not self.dll.MagGetFullscreenColorEffect(ct.byref(current)):
            raise OSError("Windows could not read the desktop color effect.")
        is_gray = bytes(current) == bytes(self.gray)
        if is_gray == enabled:
            return
        target = self.gray if enabled else self.identity
        if not self.dll.MagSetFullscreenColorEffect(ct.byref(target)):
            raise OSError("Windows could not change the desktop color effect.")

    def close(self):
        try:
            self.set(False)
        finally:
            self.dll.MagUninitialize()
