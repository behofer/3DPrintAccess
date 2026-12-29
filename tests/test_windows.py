"""Real windows, shown without taking the focus, checked from outside through UI Automation."""
import ctypes
import io
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import comtypes
import comtypes.client
import pytest
import wx
import wx.adv

from printaccess import announce, i18n, settings, slicing, vision
from printaccess.printer import control, simulator
from printaccess.profiles import FALLBACK_MATERIALS, Library
from printaccess.ui import main_window
from printaccess.ui.announcement_test import AnnouncementTestDialog
from printaccess.ui.filament_dialog import FilamentDialog
from printaccess.ui.slice_dialog import SliceDialog
from printaccess.ui.vision_dialogs import VisionSettingsDialog
from samples import PRINTER, make_library, make_sliced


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
    monkeypatch.setattr(settings, "_file", lambda: tmp_path / "settings.json")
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

    def upload(self, file, name):
        self.sent.append(("upload", name))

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


@pytest.fixture
def sliced(tmp_path):
    return slicing.inspect(make_sliced(tmp_path / "Mein Würfel.gcode.3mf"))


def run_now(window, monkeypatch):
    """No threads: do the background work at once."""
    def now(busy, work, done):
        window.say(busy)
        done(work())
    monkeypatch.setattr(window, "_in_background", now)


def test_print(window, free, sliced, monkeypatch):
    run_now(window, monkeypatch)
    free.answers = [wx.ID_CANCEL, wx.ID_OK]
    window._print(sliced)
    assert not free.sent                              # the safe button sends nothing at all
    window._print(sliced)
    assert free.sent == [("upload", "Mein_Wuerfel.gcode.3mf"), ("project_file", "Metadata/plate_1.gcode")]
    assert "PETG" in free.asked[0]                    # sliced for PETG, the printer is set to PLA
    window._on_report(free.machine.raw)
    assert window.status.state == "PREPARE" and window.controller.pending is None
    window._print(sliced)                             # a print is active now
    assert len(free.sent) == 2


def test_result_puts_problems_first(window, sliced):
    lines = window.result_lines(replace(sliced, missing=2, outside=True))
    assert "2" in lines[0] and i18n.t("result.outside") in lines[1]


def test_slice_dialog(window, monkeypatch):
    library = make_library(Path(settings._file()).parent / "studio")
    dialog = SliceDialog(window, Path("x.stl"), library, PRINTER)
    assert dialog.process.GetStringSelection() == "Standard"
    assert dialog.read().changes == {}                # nothing touched, profile stays as it is
    dialog.layer_height.SetValue("0,28")
    dialog.infill.SetValue("40 %")
    dialog.support.SetSelection(1)
    dialog.count.SetValue("3")
    job = dialog.read()
    assert job.changes == {"layer_height": "0.28", "sparse_infill_density": "40%", "enable_support": "1"}
    assert (job.count, job.scale) == (3, 1.0)
    errors = []
    monkeypatch.setattr(wx, "MessageBox", lambda text, *_args: errors.append(text))
    dialog.walls.SetValue("many")
    assert dialog.read() is None and "50" in errors[0]
    comtypes.client.GetModule("oleacc.dll")
    for control_, key in ((dialog.process, "slice.process"), (dialog.infill, "slice.infill"),
                          (dialog.scale, "slice.scale")):
        assert accessible_name(control_).rstrip(":") == i18n.t(key).replace("&", "").rstrip(":")
    dialog.Destroy()


def test_question_opens_by_itself_once(window, link, monkeypatch):
    calls = []
    monkeypatch.setattr(wx, "CallLater", lambda _delay, action: calls.append(action))
    link.answers = [wx.ID_CANCEL, wx.ID_YES]
    link.tick(7)
    assert set(calls) == {window._show_question}   # tried with every report until it was shown
    calls.clear()
    window.asking = True
    window._show_question()
    assert not link.asked                       # never on top of another question
    window.asking = False
    window._show_question()
    window._show_question()
    assert len(link.asked) == 1                 # "later" is respected
    link.tick()
    assert not calls


def test_question_waits_until_the_user_comes_back(window, link, monkeypatch):
    calls = []
    monkeypatch.setattr(wx, "CallLater", lambda _delay, action: calls.append(action))
    monkeypatch.setattr(announce, "app_in_foreground", lambda: False)
    monkeypatch.setattr(window, "speak", lambda _text: None)
    link.tick(7)
    assert not calls
    monkeypatch.setattr(announce, "app_in_foreground", lambda: True)
    window._on_activate(wx.ActivateEvent(wx.wxEVT_ACTIVATE, True))
    link.answers = [wx.ID_YES]
    calls[0]()
    assert link.sent == [("ams_control", "done")]


@pytest.fixture
def vault(monkeypatch):
    """Never touch the real Windows Credential Manager."""
    keys = {}
    monkeypatch.setattr(vision.keyring, "get_password", lambda service, name: keys.get((service, name)))
    monkeypatch.setattr(vision.keyring, "set_password",
                        lambda service, name, key: keys.__setitem__((service, name), key))
    return keys


def picture(width=100, height=80):
    stream = io.BytesIO()
    wx.Image(width, height).SaveFile(stream, wx.BITMAP_TYPE_JPEG)
    return stream.getvalue()


def test_picture_is_only_sent_after_consent(window, link, vault, monkeypatch):
    run_now(window, monkeypatch)
    vision.save_config(vision.Config(vision.DEFAULT_ADDRESS, "m", True, "secret"))
    link.snapshot, sent, shown = picture, [], []
    monkeypatch.setattr(vision, "describe", lambda _config, data, *rest: sent.append((data, *rest)) or "Looks good.")
    monkeypatch.setattr(window, "_show_description", shown.append)
    link.answers = [wx.ID_CANCEL, wx.ID_OK]
    window.describe_picture()
    assert not sent
    window.describe_picture()
    window.describe_picture()                   # no second question for the same service
    assert len(sent) == 2 and len(link.asked) == 2 and "openrouter.ai" in link.asked[0]
    size = wx.Image(io.BytesIO(sent[0][0])).GetSize()
    assert size == (90, 76)                     # edges cut off
    assert sent[0][2] is False and shown[0][1] == "Looks good."


def test_practice_printer_has_no_camera(window, link):
    window.describe_picture()
    assert window.spoken[-1] == i18n.t("vision.practice")


@pytest.fixture
def vision_dialog(window, vault, monkeypatch):
    monkeypatch.setattr(vision, "ollama_models", lambda _address: [])
    vision.save_config(vision.Config(vision.DEFAULT_ADDRESS, "my/model", False, "secret"))
    dialog = VisionSettingsDialog(window, vision.load_config())

    def choose(name):
        dialog.provider.SetSelection(dialog.provider.FindString(name))
        dialog._show_provider()
    dialog.choose = choose
    yield dialog
    dialog.Destroy()


def test_vision_settings_keep_the_key(vision_dialog):
    assert vision_dialog.read() == vision.load_config()     # empty field keeps the key ...
    assert vision_dialog.key.GetValue() == ""               # ... which is never shown
    assert not vision_dialog.address.IsShown()


def test_every_provider_can_be_chosen(vision_dialog, vault):
    for provider in vision.PROVIDERS[1:]:
        vision_dialog.choose(provider.name)
        config = vision_dialog.read()
        assert (config.address, config.model) == (provider.address, provider.models[0])
        assert config.key == ""                             # a key never goes to another service
        assert vision.check_address(config.address) is None
        assert vision_dialog.key.IsShown() == vision_dialog.get_key.IsShown() == (not config.local)
    vision_dialog.choose("OpenRouter")
    assert vision_dialog.read().key == "secret" and vision_dialog.read().model == "my/model"


def test_other_service(vision_dialog, window):
    vision_dialog.choose(i18n.t("vision.provider.other"))
    assert vision_dialog.address.IsShown() and not vision_dialog.get_key.IsShown()
    assert vision_dialog._problem(vision_dialog.read())[1] is vision_dialog.address
    vision_dialog.address.SetValue("https://example.org/v1/")
    assert vision_dialog._problem(vision_dialog.read()) == ("vision.error.no_key", vision_dialog.key)
    vision_dialog.key.SetValue("other")
    assert vision_dialog._problem(vision_dialog.read()) == ("vision.no_model", vision_dialog.model)
    vision_dialog.model.SetValue("m")
    assert vision_dialog._problem(vision_dialog.read()) is None
    saved = vision.load_config()
    assert (saved.address, saved.model, saved.key) == ("https://example.org/v1", "m", "other")
    again = VisionSettingsDialog(window, saved)
    assert again.address.IsShown() and again.read() == saved
    again.Destroy()


def test_vision_fields_have_names(vision_dialog):
    comtypes.client.GetModule("oleacc.dll")
    for field, key in ((vision_dialog.provider, "vision.provider"), (vision_dialog.model, "vision.model"),
                       (vision_dialog.key, "vision.key_saved")):
        assert accessible_name(field).rstrip(":") == i18n.t(key).replace("&", "").rstrip(":")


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
