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

from printaccess import announce, firewall, i18n, model, monitor, options, reference, settings, slicing, vision
from printaccess.printer import control, simulator
from printaccess.profiles import FALLBACK_MATERIALS, Library
from printaccess.ui import main_window, watching
from printaccess.ui.advanced_dialog import AdvancedDialog, ValueDialog
from printaccess.ui.announcement_test import AnnouncementTestDialog
from printaccess.ui.filament_dialog import FilamentDialog
from printaccess.ui.monitor_dialog import MonitorDialog
from printaccess.ui.slice_dialog import ResultDialog, SliceDialog
from printaccess.ui.vision_dialogs import VisionSettingsDialog
from samples import PRINTER, box, make_library, make_sliced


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
    monkeypatch.setattr(reference, "folder", lambda: tmp_path / "printing")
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
    return slicing.inspect(make_sliced(tmp_path / "Mein Würfel.gcode.3mf"))[0]


def run_now(window, monkeypatch):
    """No threads: do the background work at once."""
    def now(busy, work, done, slot="busy"):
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
    assert i18n.t("result.outside") in lines[0] and "2" in lines[1]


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


# --- version 0.2.0 ---

def test_recognised_printer_is_announced_once(window, link):
    assert i18n.t("main.recognised", model="A1 mini") in window.spoken[0]
    link.tick(3)
    assert sum("A1 mini" in text for text in window.spoken) == 1


def test_announcement_test_is_missing_in_the_published_program(window, monkeypatch):
    def labels():
        return [item.GetItemLabel() for menu, _title in window.GetMenuBar().GetMenus() for item in menu.GetMenuItems()]
    assert i18n.t("menu.test") in labels() and i18n.t("menu.monitor") in labels()
    monkeypatch.setattr(main_window.sys, "frozen", True, raising=False)
    window._build_menu()
    assert i18n.t("menu.test") not in labels()


@pytest.fixture
def texts(monkeypatch):
    """Every text window that opens; texts.choice is the button the user presses."""
    result = SimpleNamespace(shown=[], choice=wx.ID_CANCEL)

    class Dialog:
        def __init__(self, _parent, title, _label, text, buttons=(), close="button.close"):
            result.shown.append((title, text, [button for button, _key in buttons]))

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            pass

        def ShowModal(self):
            return result.choice
    monkeypatch.setattr(main_window, "TextDialog", Dialog)
    monkeypatch.setattr(wx, "CallLater", lambda _delay, action: action())
    return result


@pytest.mark.parametrize("key", main_window.FINAL_PROBLEMS)
def test_no_printer_opens_help(window, link, texts, monkeypatch, key):
    monkeypatch.setattr(main_window.threading, "Thread", lambda target, daemon: SimpleNamespace(start=target))
    monkeypatch.setattr(wx, "CallAfter", lambda action: action())
    monkeypatch.setattr(firewall, "check", lambda: ("blocked", True))
    window._on_problem(key)
    (title, text, buttons), = texts.shown
    assert title == i18n.t("help.no_printer") and i18n.t(key) in text and main_window.RETRY in buttons
    assert i18n.t("help.developer_mode_short") in text
    assert (i18n.t("help.firewall.blocked") in text) == (key != "error.login_refused")
    assert window.connection is None and window.lines == [i18n.t(key)] and window.spoken[-1] == i18n.t(key)


def test_lost_connection_opens_nothing(window, link, texts):
    window._on_problem("error.connection_lost")
    assert not texts.shown and window.connection is link


def test_developer_mode_is_explained_before_writing(window, link, texts):
    link.machine.raw["flag3"] |= 16
    link.tick(4)
    window.pause()                              # urgent: sent at once
    assert link.sent == [("pause", "")] and not texts.shown
    window._on_report(link.machine.raw)
    window.cancel()
    assert len(link.sent) == 1 and len(texts.shown) == 1 and main_window.SEND_ANYWAY in texts.shown[0][2]
    texts.choice, link.answers = main_window.SEND_ANYWAY, [wx.ID_CANCEL, wx.ID_OK]
    window.cancel()
    window.cancel()                             # explained once per connection
    assert link.sent[-1] == ("stop", "") and len(texts.shown) == 2


def test_refused_command_explains_developer_mode(window, link, texts):
    link.tick(4)
    window.pause()
    window._on_reply({"sequence_id": "1", "err_code": control.DEVELOPER_MODE_OFF})
    assert texts.shown[0][0] == i18n.t("help.developer_mode")
    assert window.spoken[-1] == i18n.t("control.developer_mode_off")


# --- advanced settings ---

@pytest.fixture
def slice_dialog(window, tmp_path):
    library = make_library(tmp_path / "studio")
    dialog = SliceDialog(window, box(tmp_path / "x.stl", 10, 10, 10), library, PRINTER)
    yield dialog
    dialog.Destroy()


def test_advanced_changes_end_up_in_the_job(window, slice_dialog):
    slice_dialog.walls.SetValue("4")
    slice_dialog.take({"process": {"layer_height": "0.1", "fuzzy_skin": "all", "brim_type": "inner_only"},
                       "filament": {"nozzle_temperature": ["230"]}})
    job = slice_dialog.read()
    assert job.changes == {"layer_height": "0.1", "fuzzy_skin": "all", "brim_type": "inner_only"}
    assert job.filament_changes == {"nozzle_temperature": ["230"]} and (job.count, job.scale) == (1, 1.0)
    assert "3" in slice_dialog.more.GetLabel()
    slice_dialog.brim.SetSelection(1)           # the field of the simple dialog wins
    assert slice_dialog.read().changes["brim_type"] == "no_brim"
    slice_dialog._fill_values()                 # another process profile
    assert slice_dialog.read().changes == {} and slice_dialog.read().filament_changes
    assert window.spoken[-1] == i18n.t("slice.advanced_dropped", count=2)


def test_unusual_temperature_needs_a_confirmation(window, slice_dialog, monkeypatch):
    asked, answers = [], [False, True]
    monkeypatch.setattr(window, "_confirm", lambda question, **values: asked.append((question, values)) or answers.pop(0))
    monkeypatch.setattr(options, "temperature_warnings", lambda *_args: [(300, 190, 240)])
    ended = []
    monkeypatch.setattr(slice_dialog, "EndModal", ended.append)
    slice_dialog._on_start(None)
    assert slice_dialog.job is None and not ended
    slice_dialog._on_start(None)
    assert slice_dialog.job and ended == [wx.ID_OK] and asked[0] == ("temperature", {"value": "300", "low": 190, "high": 240})


@pytest.fixture
def advanced(window):
    profiles = {"process": {"layer_height": "0.2", "wall_loops": "2", "outer_wall_speed": ["200"]},
                "filament": {"filament_flow_ratio": ["0.98"], "filament_z_hop": ["nil"]}}
    dialog = AdvancedDialog(window, profiles, {"process": {"wall_loops": "3"}, "filament": {}}, window.speak)
    yield dialog
    dialog.Destroy()


def test_advanced_list(advanced, window):
    advanced.group.SetSelection(1)
    advanced.fill()
    assert advanced.list.GetStrings() == [i18n.t("advanced.line_changed", line=i18n.t(
        "advanced.line", name=options.label("process", "wall_loops"), value="3"))]
    advanced.reset()
    assert advanced.changes["process"] == {} and advanced.list.GetString(0) == i18n.t("advanced.nothing")
    advanced.search.SetValue("layer_hei")
    assert advanced._selected()[0].key == "layer_height"
    advanced.set(*advanced._selected(), "0.3")
    advanced.set(*advanced._selected(), "0.20")            # the value of the profile is no change
    assert advanced.changes["process"] == {}
    advanced.search.SetValue("")
    advanced.group.SetSelection(0)
    advanced.fill()
    assert advanced.list.GetCount() > 90
    comtypes.client.GetModule("oleacc.dll")
    for field, key in ((advanced.list, "advanced.list"), (advanced.group, "advanced.group"),
                       (advanced.search, "advanced.search")):
        assert accessible_name(field).rstrip(":") == i18n.t(key).replace("&", "").rstrip(":")


def test_every_setting_can_be_edited(window):
    """Opens the edit window for all settings: the unchanged value stays the same."""
    for kind in ("process", "filament"):
        for item in options.catalogue().values():
            if item.kind != kind:
                continue
            old = item.default or (item.choices[0] if item.choices else "x" if item.type in ("text", "code")
                                   else "15%" if item.type == "pct" else "3")
            old = [old] if kind == "filament" else old
            dialog = ValueDialog(window, item, old, old)
            assert options.same(dialog.read(), old), item.key
            assert isinstance(dialog.read(), type(old))
            dialog.Destroy()


def test_value_dialog_names_profile_value(window):
    comtypes.client.GetModule("oleacc.dll")
    dialog = ValueDialog(window, options.catalogue()["process", "layer_height"], "0.1", "0.2")
    assert "0.2 mm" in accessible_name(dialog.field) and dialog.field.GetValue() == "0.1"
    dialog.Destroy()


def test_ignored_settings_are_reported_first(window, sliced):
    line = window.result_lines(replace(sliced, ignored=(("process", "fuzzy_skin"),)))[0]
    assert options.label("process", "fuzzy_skin") in line


def test_print_beyond_the_plate_needs_its_own_confirmation(window, free, sliced, monkeypatch):
    run_now(window, monkeypatch)
    # Made for a larger printer, but the connected one counts.
    monkeypatch.setattr(window, "_printer_profile", lambda: PRINTER)
    monkeypatch.setattr(window.library, "flat", lambda *_args: {
        "printable_area": ["0x0", "180x0", "180x180", "0x180"], "printable_height": "180"})
    large = replace(sliced, extent=(10, 10, 192.5, 100, 20), area=model.Plate(0, 0, 256, 256, 256))
    problem, = window.limit_warnings(large)
    assert i18n.t("result.beyond.right", distance=i18n.number(12.5)) in problem
    assert problem in window.result_lines(large)[0]
    free.answers = [wx.ID_CANCEL]
    window._print(large)
    assert not free.sent and problem in free.asked[0] and len(free.asked) == 1
    free.answers = [wx.ID_OK, wx.ID_CANCEL]
    window._print(large)
    assert not free.sent and problem in free.asked[2]
    assert window.limit_warnings(replace(large, extent=(0, 0, 180, 180, 180))) == []


def test_plate_can_be_chosen(window, free, sliced, monkeypatch):
    first, second = (replace(sliced, plate=number, plates=2, parts=number) for number in (1, 2))
    plates = [(window._plate_name(one), window.result_lines(one)) for one in (first, second)]
    described = []
    dialog = ResultDialog(window, plates, described.append)
    assert dialog.plate.GetCount() == 2 and i18n.t("result.parts", count=1) in dialog.list.GetStrings()
    dialog._show(1)
    assert dialog.index == 1 and i18n.t("result.parts", count=2) in dialog.list.GetStrings()
    comtypes.client.GetModule("oleacc.dll")
    assert accessible_name(dialog.plate).rstrip(":") == i18n.t("result.choose_plate").replace("&", "").rstrip(":")
    dialog.Destroy()
    assert i18n.t("result.plate_problem", name=plates[0][0]) == window._plate_name(replace(first, missing=1))


def test_filling_the_plate(window, slice_dialog, monkeypatch):
    monkeypatch.setattr(window, "find_room", lambda job, done: done(job.count + 6))
    slice_dialog.fill_plate()
    assert slice_dialog.read().count == 7 and window.spoken[-1] == i18n.t("slice.filled", count=7)


# --- describing objects ---

def test_object_is_described_in_both_dialogs(window, vault, slice_dialog, sliced, monkeypatch):
    run_now(window, monkeypatch)
    vision.save_config(vision.Config("http://localhost:1/v1", "m", False))
    sent, shown = [], []
    monkeypatch.setattr(vision, "describe_object", lambda _config, *rest: sent.append(rest) or "A cube.")
    monkeypatch.setattr(window, "_show_description", lambda result, title: shown.append((result[1], title)))
    slice_dialog.describe()
    picture, facts, four_views = sent[0]
    assert picture.startswith(b"\xff\xd8") and four_views and "10.0 x 10.0 x 10.0" in facts[-1]
    dialog = ResultDialog(window, [("", ["line"])], lambda _index: None)
    assert dialog.GetAcceleratorTable().IsOk() and slice_dialog.GetAcceleratorTable().IsOk()
    dialog.Destroy()
    assert shown == [("A cube.", "object.result")]
    with pytest.raises(vision.VisionError):     # a file without lines and without a picture
        window._describe_sliced(sliced, [])


def test_description_does_not_block_slicing(window):
    window.describing = "x"
    assert window._is_busy("describing") and not window._is_busy()


# --- monitoring ---

@pytest.fixture
def watched(window, link, vault, monkeypatch):
    """Monitoring is on and allowed to pause. watched.verdicts are the answers of the AI."""
    vision.save_config(vision.Config("http://localhost:1/v1", "m", False))
    link.verdicts, link.references = [], []
    link.snapshot = picture

    def check(_config, _picture, _status, references):
        link.references.append(references)
        answer = link.verdicts.pop(0)
        if isinstance(answer, Exception):
            raise answer
        window._on_report(link.machine.raw)       # the printer goes on while the AI is thinking
        return monitor.Verdict(answer, "SPAGHETTI", "Lose strands.")
    monkeypatch.setattr(vision, "check", check)
    monkeypatch.setattr(watching.threading, "Thread",
                        lambda target, args, daemon: SimpleNamespace(start=lambda: target(*args)))
    monkeypatch.setattr(wx, "CallAfter", lambda action: action())
    clock = SimpleNamespace(now=100.0)

    def tick_clock():
        clock.now += 0.01
        return clock.now
    window.watcher.monitor._clock = tick_clock
    link.clock = clock
    window.watcher.change(monitor.Settings(True, 3, True))
    window._on_report(link.machine.raw)
    link.tick(4)
    window.spoken.clear()
    return link


def test_problem_on_two_pictures_pauses(window, watched):
    watched.verdicts = ["PROBLEM", "PROBLEM"]
    window._on_timer()
    assert not watched.sent
    watched.clock.now += 30
    window._on_timer()
    assert watched.sent == [("pause", "")]
    assert window.spoken[-1] == i18n.t("monitor.paused", text="Lose strands.")
    window._on_report(watched.machine.raw)
    assert "Lose strands." in " ".join(window.status_list.GetStrings()) and window.watcher._pause_note
    assert not watched.asked                    # never a question


@pytest.mark.parametrize("change", [
    lambda window: setattr(window.watcher, "settings", monitor.Settings(True, 3, False)),
    lambda window: window.controller.__dict__.update(pending=control.CANCEL, _deadline=float("inf")),
    lambda window: setattr(window, "job", SimpleNamespace(ended=lambda _status: False, overdue=lambda: False))])
def test_no_pause_without_permission_or_against_the_user(window, watched, change):
    watched.verdicts = ["PROBLEM", "PROBLEM"]
    window._on_timer()
    watched.clock.now += 30
    change(window)
    window._on_timer()
    assert not watched.sent and i18n.t("monitor.problem", text="Lose strands.") in window.spoken


def test_good_print_is_reported_once(window, watched):
    watched.verdicts = ["OK", "OK"]
    window._on_timer()
    spoken, lines = len(window.spoken), window.history.GetCount()
    watched.clock.now += 200
    window._on_timer()
    assert spoken == 1 and len(window.spoken) == 1 and window.history.GetCount() == lines + 1


def test_monitoring_reports_when_it_cannot_see(window, watched):
    watched.verdicts = [vision.VisionError("vision.error.credit", {})]
    window._on_timer()
    assert i18n.t("vision.error.credit") in window.spoken[-1] and not watched.sent


def test_other_ai_service_stops_the_monitoring(window, watched):
    vision.save_config(vision.Config(vision.DEFAULT_ADDRESS, "m", False, "secret"))
    window._on_timer()
    assert not window.watcher.settings.enabled and not monitor.load_settings().enabled
    assert window.spoken[-1] == i18n.t("monitor.stopped_consent") and not watched.references


def test_monitoring_is_off_by_default(window, link, monkeypatch):
    monkeypatch.setattr(watching.threading, "Thread", None)      # would fail
    link.snapshot = picture
    link.tick(5)
    window._on_timer()
    assert window.watcher.lines() == []


def test_monitor_dialog_warns_before_pausing(window, vault, monkeypatch):
    asked, answers, ended = [], [False, True], []
    dialog = MonitorDialog(window, monitor.Settings(), lambda name, **_values: asked.append(name) or answers.pop(0))
    monkeypatch.setattr(dialog, "EndModal", ended.append)
    assert dialog.minutes.GetCount() == 13 and dialog.read() == monitor.Settings()
    dialog._on_save(None)
    dialog.enabled.SetValue(True)
    dialog._on_save(None)
    assert not asked and len(ended) == 2
    dialog.pause.SetValue(True)
    dialog._on_save(None)
    assert asked == ["monitor_pause"] and len(ended) == 2 and not dialog.pause.GetValue()
    dialog.pause.SetValue(True)
    dialog._on_save(None)
    assert len(ended) == 3 and dialog.read().pause
    assert vision.load_config().model in dialog.notes.GetValue()
    comtypes.client.GetModule("oleacc.dll")
    assert accessible_name(dialog.minutes).rstrip(":") == i18n.t("monitor.interval").replace("&", "").rstrip(":")
    assert accessible_name(dialog.notes) == i18n.t("monitor.notes").replace("&", "")
    dialog.Destroy()
