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
from printaccess.profiles import FALLBACK_MATERIALS, Library
from printaccess.ui import main_window
from printaccess.ui.announcement_test import AnnouncementTestDialog
from printaccess.ui.filament_dialog import FilamentDialog


@pytest.fixture(scope="module")
def app():
    return wx.App()


@pytest.fixture(params=i18n.LANGUAGES)
def window(app, request, monkeypatch, tmp_path):
    i18n.set_language(request.param)
    # Keep the tests silent for the person at this computer.
    spoken = []
    monkeypatch.setattr(announce, "by_notification", lambda _hwnd, text: spoken.append(text))
    monkeypatch.setattr(announce, "app_in_foreground", lambda: True)
    monkeypatch.setattr(announce, "by_live_region", lambda _hwnd: None)
    monkeypatch.setattr(main_window, "Library", lambda: Library(tmp_path))   # empty: built-in materials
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

    serial, model_id = simulator.SERIAL, simulator.MODEL_ID

    def __init__(self, window):
        self.window, self.machine, self.sent = window, simulator.PracticeMachine(), []

    def send(self, command):
        self.sent.append((command["command"], command.get("param", "")))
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


def test_selected_line_waits_for_the_next_key(window, link):
    """Otherwise the screen reader speaks the changed line in between the announcements."""
    link.tick(4)
    window.status_list.SetSelection(0)
    window.status_list.HasFocus = lambda: True
    before = window.status_list.GetString(0)
    window.pause()
    window._on_report(link.machine.raw)
    assert window.status_list.GetString(0) == before
    assert window.spoken[-2:] == [i18n.t("control.sent.pause"), i18n.t("state.PAUSE") + "."]
    window._refresh_lines(keep_selected=False)      # what an arrow key does
    assert i18n.t("state.PAUSE") in window.status_list.GetString(0)
    assert window.status_list.GetSelection() == 0


@pytest.fixture
def free(window, link, monkeypatch):
    """No print is active and the user always chooses PETG -> PLA."""
    pla, petg = FALLBACK_MATERIALS
    link.machine.command({"command": "resume"})
    link.machine.raw["gcode_state"] = "FAILED"
    window._on_report(link.machine.raw)
    monkeypatch.setattr(window, "_choose_materials", lambda kind: (petg, pla if kind == "load" else None))
    window.spoken.clear()
    return link


def test_load_filament(window, free):
    free.answers = [wx.ID_OK, wx.ID_YES]
    window.load_filament()
    window.load_filament()                          # a second time: refused, not sent twice
    assert window.spoken[-1] == i18n.t("control.not_now.changing")
    free.tick(3)
    assert window.status.codes == (control.FILAMENT_VISIBLE,)
    window.answer()
    free.tick(3)
    names = [command for command, _ in free.sent]
    assert names == ["ams_change_filament", "ams_control", "ams_filament_setting", "gcode_line"]
    assert "240" in free.asked[0]
    assert i18n.t("change.result.loaded") in window.spoken and window.job is None
    window._on_report(free.machine.raw)
    assert window.status.nozzle_target == 0 and window.controller.pending is None


def test_unload_filament(window, free):
    free.answers = [wx.ID_CANCEL, wx.ID_OK]
    window.unload_filament()
    assert not free.sent and window.job is None
    window.unload_filament()
    free.tick(4)
    assert i18n.t("change.result.unloaded") in window.spoken
    assert window.status.filament_present is False


def test_abort_filament_change(window, free):
    free.answers = [wx.ID_OK, wx.ID_OK]
    window.load_filament()
    free.tick(2)
    window.cancel()
    window._on_report(free.machine.raw)
    assert free.sent[1:] == [("ams_control", "abort"), ("gcode_line", "M104 S0\n")]
    assert window.spoken[-1] == i18n.t("change.result.aborted") and window.status.nozzle_target == 0


def test_no_loading_during_a_print(window, link):
    link.tick(4)
    window.load_filament()
    assert not link.sent and not link.asked


def test_filament_dialog(window):
    dialog = FilamentDialog(window, "load", FALLBACK_MATERIALS, "PETG")
    assert [material.label for material in dialog.choice()] == ["PETG", "PETG"]
    comtypes.client.GetModule("oleacc.dll")
    assert accessible_name(dialog.new).rstrip(":") == i18n.t("filament.new").replace("&", "")
    dialog.Destroy()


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
