"""Real windows, shown without taking the focus, checked from outside through UI Automation."""
import ctypes
from types import SimpleNamespace

import comtypes
import comtypes.client
import pytest
import wx
import wx.adv

from printaccess import announce, i18n
from printaccess.printer import control, simulator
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
    monkeypatch.setattr(announce, "app_in_foreground", lambda: True)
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


class Link:
    """Practice printer without its own thread: the test decides when time passes."""

    serial = simulator.SERIAL

    def __init__(self, window):
        self.window, self.machine, self.sent = window, simulator.PracticeMachine(), []

    def send(self, command):
        self.sent.append((command["command"], command["param"]))
        self.machine.command(command)
        return "1"

    def tick(self, count=1):
        for _ in range(count):
            self.machine.tick()
            self.window._on_report(self.machine.raw)

    def close(self):
        pass


@pytest.fixture
def link(window, monkeypatch):
    """Connected window. link.answers are the buttons the user presses, link.asked the questions."""
    result = Link(window)
    window.connection, window.controller = result, control.Controller(result.send)
    result.answers, result.asked = [], []

    def ask(text, *_buttons):
        result.asked.append(text)
        return result.answers.pop(0)
    monkeypatch.setattr(window, "_ask", ask)
    window._on_report(result.machine.raw)
    return result


def test_status_keeps_selection(window, link):
    link.tick(3)
    window.status_list.SetSelection(2)
    link.tick(2)
    assert window.status_list.GetSelection() == 2
    assert window.status_list.GetString(0) == i18n.t("status.state", state=i18n.t("state.RUNNING"))
    window.disconnect()
    assert window.status_list.GetCount() == 1


def test_pause_needs_no_question_but_resume_does(window, link):
    link.tick(4)
    window.pause()
    window._on_report(link.machine.raw)
    assert window.controller.pending is None and i18n.t("state.PAUSE") + "." in window.spoken
    link.answers = [wx.ID_CANCEL, wx.ID_OK]
    window.resume()
    assert link.sent == [("pause", "")]
    window.resume()
    assert link.sent[-1] == ("resume", "") and len(link.asked) == 2


def test_cancel(window, link):
    window.cancel()
    assert not link.asked and not link.sent     # nothing to cancel
    link.tick(4)
    link.answers = [wx.ID_CANCEL, wx.ID_OK]
    window.cancel()
    assert not link.sent
    window.cancel()
    assert link.sent == [("stop", "")] and "Practice cube" in link.asked[0]


def test_answer_question(window, link):
    link.tick(7)
    assert window.status.codes == (control.FILAMENT_VISIBLE,)
    link.answers = [wx.ID_CANCEL, wx.ID_NO, wx.ID_YES]
    window.answer()
    assert not link.sent
    window.resume()                             # leads to the open question
    assert link.sent == [("ams_control", "resume")]
    link.tick()
    window.answer()
    assert link.sent[-1] == ("ams_control", "done")


def test_question_answered_at_the_printer_meanwhile(window, link, monkeypatch):
    link.tick(7)

    def ask(*_args):
        link.machine.command({"command": "ams_control", "param": "done"})
        window._on_report(link.machine.raw)
        return wx.ID_YES
    monkeypatch.setattr(window, "_ask", ask)
    window.answer()
    assert not link.sent and window.spoken[-1] == i18n.t("control.already_answered")


def test_untested_printer_warns_once_and_then_obeys(window, link):
    link.serial = "093X"
    link.tick(4)
    link.answers = [wx.ID_CANCEL, wx.ID_OK]
    window.pause()
    assert not link.sent
    window.pause()
    window._on_report(link.machine.raw)
    link.answers = [wx.ID_OK]
    window.cancel()                             # only the normal question is left
    assert [command for command, _ in link.sent] == ["pause", "stop"] and len(link.asked) == 3


def test_background_uses_windows_notification(window, monkeypatch):
    shown = []
    monkeypatch.setattr(announce, "app_in_foreground", lambda: False)
    monkeypatch.setattr(wx.adv, "NotificationMessage",
                        lambda _title, text, _parent: SimpleNamespace(Show=lambda: shown.append(text)))
    window.say("one.", "two.")
    assert shown == ["one. two."] and window.spoken == [] and window.history.GetCount() == 2


def test_announcement_dialog_report(window):
    dialog = AnnouncementTestDialog(window)
    dialog.rate("heard")
    assert dialog.results["notification"] == "heard"
    assert i18n.t("test.result.heard") in dialog.report()
    dialog.Destroy()
