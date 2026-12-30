"""Speak a text through the running screen reader, without moving the focus.

There are several ways and no screen reader documents all of them for this kind of window.
The announcement test shows which way works where. It is only in the menu when the app runs from the source code.
"""
import ctypes
from ctypes import wintypes

import comtypes
import comtypes.client

comtypes.client.GetModule("UIAutomationCore.dll")
from comtypes.gen.UIAutomationClient import IRawElementProviderSimple  # noqa: E402  (generated above)

_PROVIDER_OPTIONS = 0x02 | 0x20   # server side provider, called on the thread that created it
_KIND_OTHER = 4            # NotificationKind_Other
_PROCESS_ALL = 2           # NotificationProcessing_All: queue it, do not drop earlier ones
_EVENT_LIVE_REGION = 0x8019
_OBJID_CLIENT = -4
_SYNCHRONIZE = 0x00100000

_user32 = ctypes.WinDLL("user32")
_user32.FindWindowW.argtypes = (wintypes.LPCWSTR, wintypes.LPCWSTR)
_user32.FindWindowW.restype = wintypes.HWND
_user32.NotifyWinEvent.argtypes = (wintypes.DWORD, wintypes.HWND, wintypes.LONG, wintypes.LONG)
_user32.NotifyWinEvent.restype = None

_kernel32 = ctypes.WinDLL("kernel32")
_kernel32.OpenMutexW.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR)
_kernel32.OpenMutexW.restype = wintypes.HANDLE
_kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)

_uia = ctypes.OleDLL("uiautomationcore")   # OleDLL: failures raise OSError
_uia.UiaHostProviderFromHwnd.argtypes = (wintypes.HWND, ctypes.c_void_p)
_uia.UiaRaiseNotificationEvent.argtypes = (ctypes.POINTER(IRawElementProviderSimple), ctypes.c_int, ctypes.c_int,
                                           comtypes.BSTR, comtypes.BSTR)


_user32.GetForegroundWindow.restype = wintypes.HWND
_user32.GetWindowThreadProcessId.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.DWORD))


def app_in_foreground():
    """NVDA ignores notifications of background programs, so the app needs another way then."""
    process = wintypes.DWORD()
    _user32.GetWindowThreadProcessId(_user32.GetForegroundWindow(), ctypes.byref(process))
    return process.value == _kernel32.GetCurrentProcessId()


def jaws_running():
    return bool(_user32.FindWindowW("JFWUI2", None))


def nvda_running():
    return bool(_user32.FindWindowW("wxWindowClassNR", "NVDA"))


def narrator_running():
    handle = _kernel32.OpenMutexW(_SYNCHRONIZE, False, "NarratorRunning")
    if handle:
        _kernel32.CloseHandle(handle)
    return bool(handle)


def running_screen_readers():
    checks = (("NVDA", nvda_running), ("JAWS", jaws_running), ("Narrator", narrator_running))
    return [name for name, running in checks if running()]


class _WindowProvider(comtypes.COMObject):
    """Smallest possible UI Automation provider for a window.

    Windows accepts the ready-made host provider for notifications too, reports success
    and then sends nothing. It has to be a provider of our own.
    """

    # comtypes only passes "this" and the result pointer if the argument is really called "this".
    _com_interfaces_ = [IRawElementProviderSimple]

    def __init__(self, hwnd):
        super().__init__()
        self._hwnd = hwnd

    def IRawElementProviderSimple__get_ProviderOptions(self, this, result):
        result[0] = _PROVIDER_OPTIONS
        return 0

    def IRawElementProviderSimple_GetPatternProvider(self, this, _pattern, result):
        result[0] = None
        return 0

    def IRawElementProviderSimple_GetPropertyValue(self, this, _property, _result):
        return 0   # empty: Windows uses the values of the window

    def IRawElementProviderSimple__get_HostRawElementProvider(self, this, result):
        return _uia.UiaHostProviderFromHwnd(self._hwnd, result)


def by_notification(hwnd, text):
    """UI Automation notification: the official Windows way."""
    provider = _WindowProvider(hwnd).QueryInterface(IRawElementProviderSimple)
    _uia.UiaRaiseNotificationEvent(provider, _KIND_OTHER, _PROCESS_ALL, text, "3DPrintAccess")


def by_live_region(hwnd):
    """Tell the screen reader that the text of this control changed. Set the text first."""
    _user32.NotifyWinEvent(_EVENT_LIVE_REGION, hwnd, _OBJID_CLIENT, 0)


def by_jaws(text):
    """Speak directly through JAWS. Only call this while JAWS is running."""
    comtypes.client.CreateObject("FreedomSci.JawsApi").SayString(text, False)
