"""Real windows, shown without taking the focus, checked from outside through UI Automation."""
import ctypes

import comtypes
import comtypes.client
import pytest
import wx

from printaccess import announce, i18n
from printaccess.printer import simulator
from printaccess.ui import main_window
from printaccess.ui.announcement_test import AnnouncementTestDialog


@pytest.fixture(scope="module")
def app():
    return wx.App()


@pytest.fixture(params=i18n.LANGUAGES)
def window(app, request, monkeypatch):
    i18n.set_language(request.param)
    # Keep the tests silent for the person at this computer.
    spoken = []
    monkeypatch.setattr(announce, "by_notification", lambda _hwnd, text: spoken.append(text))
    monkeypatch.setattr(announce, "by_live_region", lambda _hwnd: None)
    frame = main_window.MainWindow()
    frame.spoken = spoken
    yield frame
    frame._drop_connection()
    frame.Destroy()
    app.ProcessPendingEvents()


def accessible_name(control):
    """Name a screen reader gets through MSAA."""
    from comtypes.gen.Accessibility import IAccessible
    pointer = ctypes.POINTER(IAccessible)()
    ctypes.oledll.oleacc.AccessibleObjectFromWindow(
        ctypes.c_void_p(control.GetHandle()), -4, ctypes.byref(IAccessible._iid_), ctypes.byref(pointer))
    return pointer.accName(0)


def test_lists_have_names(window):
    comtypes.client.GetModule("oleacc.dll")
    for control, key in ((window.status_list, "main.status"), (window.history, "main.history")):
        assert accessible_name(control) == i18n.t(key).replace("&", "")
    dialog = AnnouncementTestDialog(window)
    assert accessible_name(dialog.list) == i18n.t("test.list").replace("&", "")
    dialog.Destroy()


def test_status_keeps_selection(window):
    class Link:
        serial = simulator.SERIAL

        def close(self):
            pass

    window.connection = Link()
    reports = list(simulator.script())
    state = {}
    for number, report in enumerate(reports):
        state = {**state, **report}
        window._on_report(state)
        if number == 1:
            window.status_list.SetSelection(2)
    assert window.status_list.GetSelection() == 2
    assert window.status_list.GetString(0) == i18n.t("status.state", state=i18n.t("state.FINISH"))
    assert window.history.GetCount() == len(window.spoken)
    window.disconnect()
    assert window.status_list.GetCount() == 1


def test_announcement_dialog_report(window):
    dialog = AnnouncementTestDialog(window)
    dialog.rate("heard")
    assert dialog.results["notification"] == "heard"
    assert i18n.t("test.result.heard") in dialog.report()
    dialog.Destroy()
