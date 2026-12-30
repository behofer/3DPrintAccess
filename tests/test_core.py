import json
import re
import string
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

from printaccess import i18n, profiles
from printaccess.printer import connection, control, credentials, filament, messages, simulator, status

SOURCE = Path(i18n.__file__).parent


@pytest.fixture(autouse=True)
def german(monkeypatch, tmp_path):
    i18n.set_language("de")
    # Tests must not depend on the Bambu Studio installation of this computer.
    monkeypatch.setattr(messages, "folders", lambda: (tmp_path / "hms",))
    messages._table.cache_clear()


def raw(**changes):
    return {**simulator.PracticeMachine().raw, **changes}


def parse(**changes):
    return status.parse(raw(**changes), simulator.SERIAL)


# --- texts ---

def test_languages_have_same_keys_and_placeholders():
    def fields(text):
        return {name for _, name, _, _ in string.Formatter().parse(text) if name}
    german, english = i18n.load("de"), i18n.load("en")
    assert german.keys() == english.keys()
    assert [key for key in german if fields(german[key]) != fields(english[key])] == []


def test_every_text_used_in_code_exists():
    code = "\n".join(file.read_text(encoding="utf-8") for file in SOURCE.rglob("*.py"))
    used = set(re.findall(r'"((?:app|menu|main|button|state|status|duration|message|error|test|control|ask|hint|change|filament|slice|result|print|vision|question|help|object|advanced|monitor)\.[\w.]+)"', code))
    assert len(used) > 40
    used = {name for name in used if not name.endswith((".json", ".stl", ".3mf"))}   # file names look alike
    assert used - i18n.load("de").keys() == set()


@pytest.mark.parametrize("language", i18n.LANGUAGES)
@pytest.mark.parametrize("prefixes", [("menu.printer", "menu.print", "menu.model", "menu.filament",
                                       "menu.camera", "menu.help"), ("menu.describe", "menu.monitor", "menu.vision"),
                                      *[("vision.provider", "vision.address", key, "vision.model", "vision.crop",
                                         "vision.save", "vision.get_key", "button.cancel")
                                        for key in ("vision.key", "vision.key_saved")],
                                      ("vision.description", "vision.save_picture", "button.close"),
                                      ("menu.load", "menu.unload"), ("menu.slice", "menu.print_file"),
                                      ("result.list", "result.choose_plate", "result.print", "result.save", "object.describe",
                                       "button.close"),
                                      *[("slice.printer", "slice.process", "slice.filament", "slice.layer_height",
                                       "slice.infill", "slice.walls", "slice.support", "slice.brim", "slice.count",
                                       "slice.scale", "slice.start", "button.cancel", "object.describe", "slice.fill", more)
                                      for more in ("slice.advanced", "slice.advanced_count")],
                                      ("advanced.group", "advanced.search", "advanced.list", "advanced.change",
                                       "advanced.reset_one", "advanced.done", "button.cancel"),
                                      ("advanced.accept", "advanced.reset", "button.cancel"),
                                      ("monitor.enabled", "monitor.interval", "monitor.pause", "monitor.notes",
                                       "vision.save", "menu.vision", "button.cancel"),
                                      ("help.what_to_do", "help.retry", "help.open_firewall", "button.close"),
                                      ("help.what_to_do", "help.send_anyway", "help.send_nothing"),
                                      ("filament.old.load", "filament.new", "filament.next", "button.cancel"),
                                      ("menu.pause", "menu.resume", "menu.answer", "menu.cancel"),
                                      ("test.list", "test.start", "test.heard", "test.partly", "test.not_heard",
                                       "test.copy", "button.close"),
                                      ("menu.connect", "menu.practice", "menu.speak_status", "menu.disconnect",
                                       "menu.exit")])
def test_access_keys_are_unique(language, prefixes):
    texts = i18n.load(language)
    keys = [texts[name][texts[name].index("&") + 1].lower() for name in prefixes]
    assert len(set(keys)) == len(keys)


# --- status ---

def test_partial_reports_are_merged():
    merged = status.merge({"a": 1, "ams": {"x": 1, "y": 2}}, {"ams": {"y": 3}})
    assert merged == {"a": 1, "ams": {"x": 1, "y": 3}}


def test_no_old_progress_while_preparing():
    text = " ".join(status.lines(parse(gcode_state="PREPARE", subtask_name="Dose")))
    assert "Schicht" not in text and "Fortschritt" not in text and "Restzeit" not in text


def test_no_percentage_before_first_layer():
    text = status.summary(parse(gcode_state="RUNNING", mc_percent=24, layer_num=0))
    assert "Erste Schicht hat noch nicht begonnen" in text and "24" not in text


def test_running_summary():
    text = status.summary(parse(gcode_state="RUNNING", mc_percent=50, layer_num=40, mc_remaining_time=65))
    assert text == "Drucker druckt. Schicht 40 von 80. Fortschritt: 50 Prozent. Restzeit: 1 Std. 5 Min."


def test_codes_become_hexadecimal():
    current = parse(print_error=134184967, hms=[{"attr": 0x0C000200, "code": 0x00010001}])
    assert current.codes == ("07FF8007", "0C00020000010001")


def test_missing_and_strange_values():
    current = status.parse({"gcode_state": "NEW", "nozzle_temper": "?"}, "999X")
    lines = status.lines(current)
    assert lines[0] == "Zustand: Unbekannter Zustand: NEW"
    assert "noch nicht erprobt" in lines[-1]


def test_only_changes_are_announced():
    first = parse(gcode_state="RUNNING", layer_num=3)
    warmer = parse(gcode_state="RUNNING", layer_num=4, nozzle_temper=221)
    question = parse(gcode_state="PAUSE", print_error=134184967)
    assert status.changes(first, warmer) == []
    assert status.changes(warmer, question)[0] == "Druck ist pausiert."
    assert "Kommt Filament" in status.changes(warmer, question)[1]
    assert "0300806F" in status.changes(first, parse(gcode_state="RUNNING", print_error=0x0300806F))[0]
    assert status.changes(question, first)[-1] == "Die Meldung am Drucker ist erledigt."


def test_numbers_follow_the_language():
    assert [i18n.number(value) for value in (20.0, 2.16)] == ["20", "2,2"]
    i18n.set_language("en")
    assert i18n.number(2.16) == "2.2"


def test_duration():
    assert [status.duration_text(minutes) for minutes in (0, 59, 60, 61)] == [
        "0 Min.", "59 Min.", "1 Std.", "1 Std. 1 Min."]


# --- messages ---

def write_messages(folder, language, code, text):
    folder.mkdir(exist_ok=True)
    data = {"data": {"device_error": {language: [{"ecode": code, "intro": text}]}}}
    (folder / f"hms_{language}_030.json").write_text(json.dumps(data), encoding="utf-8")


def test_message_language_fallback(tmp_path):
    write_messages(tmp_path / "x", "de", "07FF8007", "Bitte beobachten")
    search = (tmp_path / "missing", tmp_path / "x")
    assert messages.lookup("07FF8007", "en", "030", search) == "Bitte beobachten"
    assert messages.lookup("00000001", "en", "030", search) is None


# --- credentials ---

def test_credentials_ignore_text_after_json(tmp_path):
    conf = tmp_path / "BambuStudio.conf"
    conf.write_text('{"access_code": {"030A": "old"}, "user_access_code": {"030A": "new"}}\n# MD5 checksum',
                    encoding="utf-8")
    (printer,) = credentials.load(conf)
    assert (printer.serial, printer.access_code) == ("030A", "new")
    assert "030A" not in repr(printer) and "new" not in repr(printer)


@pytest.mark.parametrize("content, key", [(None, "error.no_studio_config"), ("x", "error.bad_studio_config"),
                                          ("{}", "error.no_access_code")])
def test_credentials_errors(tmp_path, content, key):
    conf = tmp_path / "BambuStudio.conf"
    if content is not None:
        conf.write_text(content, encoding="utf-8")
    with pytest.raises(credentials.CredentialsError) as error:
        credentials.load(conf)
    assert error.value.args == (key,)


# --- connection ---

def test_announcement():
    data = b"NOTIFY * HTTP/1.1\r\nLocation: 192.0.2.7\r\nUSN: 030TEST\r\nDevModel.bambu.com: N1\r\n\r\n"
    assert connection.parse_announcement(data) == ("030TEST", "192.0.2.7", "N1")
    assert connection.parse_announcement(b"\xff\x00") == (None, None, None)


class FakeClient:
    def __init__(self):
        self.sent, self.disconnected = [], False

    def subscribe(self, topic):
        pass

    def publish(self, _topic, payload):
        self.sent.append(json.loads(payload))
        return SimpleNamespace(rc=0)

    def disconnect(self):
        self.disconnected = True

    def is_connected(self):
        return not self.disconnected


class Reason:
    def __init__(self, failure):
        self.is_failure = failure


class Message:
    def __init__(self, data):
        self.payload = data if isinstance(data, bytes) else json.dumps(data).encode()


def make_connection():
    reports, replies, problems = [], [], []
    return connection.PrinterConnection(credentials.Credentials("030TEST", "secret"),
                                        reports.append, replies.append, problems.append), reports, replies, problems


def test_connection_only_asks_for_status_and_merges():
    link, reports, replies, problems = make_connection()
    client = FakeClient()
    link._connected(client, None, None, Reason(False))
    assert client.sent == [connection.PUSH_ALL]
    for data in (b"\xffbroken", [1], {"info": {}}, {"print": {"command": "pause"}}, {"print": {"mc_percent": 5}}):
        link._message(None, None, Message(data))
    assert reports == []   # incomplete without the state
    assert replies == [{"command": "pause"}]
    link._message(None, None, Message({"print": {"command": "push_status", "gcode_state": "IDLE"}}))
    assert reports == [{"mc_percent": 5, "command": "push_status", "gcode_state": "IDLE"}]
    link._disconnected(None, None, None, None)
    link._disconnected(None, None, None, None)
    assert problems == ["error.connection_lost"]


def test_refused_login_does_not_retry():
    link, _reports, _replies, problems = make_connection()
    client = FakeClient()
    link._connected(client, None, None, Reason(True))
    assert problems == ["error.login_refused"] and client.disconnected and client.sent == []


def test_commands_are_never_queued():
    link, *_ = make_connection()
    with pytest.raises(control.NotConnected):
        link.send({"command": "stop"})
    link._client = client = FakeClient()
    first, second = link.send({"command": "pause"}), link.send({"command": "stop"})
    assert first != second
    assert client.sent[1] == {"print": {"command": "stop", "sequence_id": second}}
    client.disconnect()
    with pytest.raises(control.NotConnected):
        link.send({"command": "stop"})
    assert len(client.sent) == 2


# --- control ---

ACTIONS = [value for value in vars(control).values() if isinstance(value, control.Action)]


def test_every_action_and_hint_has_texts():
    texts = i18n.load("de")
    assert len(ACTIONS) == 6
    for action in ACTIONS:
        assert f"control.sent.{action.name}" in texts
        assert action.code or f"control.not_now.{action.name}" in texts
    assert all(f"hint.{code}" in texts for code in status.HINTS)
    assert all(f"question.{code}" in texts for code in control.ANSWERABLE)


class Clock:
    now = 0

    def __call__(self):
        return self.now


@pytest.fixture
def controller():
    sent, clock = [], Clock()

    def send(command):
        sent.append(command)
        return str(len(sent))
    result = control.Controller(send, clock)
    result.sent, result.clock = sent, clock
    return result


def test_success_needs_the_new_state(controller):
    controller.start(control.PAUSE)
    assert controller.on_reply({"sequence_id": "1", "result": "success"}) is None
    controller.on_status(parse(gcode_state="RUNNING"))
    assert controller.pending
    controller.on_status(parse(gcode_state="PAUSE"))
    assert controller.pending is None
    controller.clock.now = 1000
    assert not controller.overdue()


def test_refusals(controller):
    controller.start(control.PAUSE)
    assert controller.on_reply({"sequence_id": "99", "result": "fail"}) is None   # somebody else's command
    assert controller.on_reply({"sequence_id": "1", "err_code": 84033543}) == "control.developer_mode_off"
    controller.start(control.PAUSE)
    assert controller.on_reply({"sequence_id": "2", "result": "FAIL"}) == "control.refused"


def test_overdue_is_reported_once(controller):
    controller.start(control.PAUSE)
    controller.clock.now = 59
    assert not controller.overdue()
    controller.clock.now = 61
    assert controller.overdue() is control.PAUSE and controller.overdue() is None


def test_cancel_replaces_waiting_action(controller):
    controller.start(control.PAUSE)
    controller.start(control.CANCEL)
    controller.on_status(parse(gcode_state="PAUSE"))
    assert controller.pending is control.CANCEL
    assert [command["command"] for command in controller.sent] == ["pause", "stop"]


def test_when_actions_are_possible():
    question = parse(gcode_state="PAUSE", print_error=0x07FF8007)
    assert control.CONFIRM_FILAMENT.possible(question) and control.CANCEL.possible(question)
    assert not control.FILAMENT_INSERTED.possible(question) and not control.PAUSE.possible(question)
    assert not control.CANCEL.possible(parse(gcode_state="FINISH"))


def test_untested_printers_are_recognised():
    assert parse().tested
    assert not status.parse(raw(), "093X").tested
    assert not parse(ams={"ams": [{"id": "0"}]}).tested
    assert parse(ams={"ams": [], "tray_now": "255"}).tested


# --- practice printer ---

def tick_until(machine, done):
    for _ in range(60):
        if done(machine.raw):
            return
        machine.tick()
    raise AssertionError("never happened")


def test_practice_print_with_question():
    machine = simulator.PracticeMachine()
    tick_until(machine, lambda raw: raw["print_error"])
    assert machine.raw["gcode_state"] == "PAUSE"
    machine.command({"command": "resume"})               # like the real printer: prints, then asks again
    assert machine.raw["gcode_state"] == "RUNNING"
    machine.tick()
    assert machine.raw["gcode_state"] == "PAUSE" and machine.raw["print_error"]
    machine.command({"command": "ams_control", "param": "resume"})
    assert not machine.raw["print_error"]
    machine.tick()
    assert machine.raw["print_error"]
    assert machine.command({"command": "ams_control", "param": "done"})["result"] == "success"
    tick_until(machine, lambda raw: raw["gcode_state"] == "FINISH")
    assert machine.raw["layer_num"] == simulator.LAYERS
    assert machine.command({"command": "pause"})["result"] == "fail"


def test_practice_printer_runs_on_its_own():
    states, paused = [], threading.Event()

    def report(raw):
        states.append(raw["gcode_state"])
        if raw["gcode_state"] == "PAUSE":
            paused.set()
    printer = simulator.PracticePrinter(report, lambda reply: None, step_seconds=0)
    printer.start()
    assert paused.wait(5)
    printer.close()
    assert states[:2] == ["IDLE", "PREPARE"]


# --- profiles ---

PRINTER = "Bambu Lab A1 mini 0.4 nozzle"


@pytest.fixture
def library(tmp_path):
    def write(path, **data):
        file = tmp_path / "studio" / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(json.dumps(data), encoding="utf-8")
    system = "system/BBL"
    write(f"{system}/machine/mini.json", type="machine_model", name="Bambu Lab A1 mini", model_id="N1")
    write(f"{system}/machine/mini04.json", type="machine", name=PRINTER, instantiation="true")
    write(f"{system}/filament/filament_id_map.json", GFL99="PLA")
    write(f"{system}/filament/base.json", name="base", instantiation="false", nozzle_temperature=["220"],
          nozzle_temperature_range_low=["190"], nozzle_temperature_range_high=["240"], filament_type=["PLA"])
    write(f"{system}/filament/pla.json", name="Generic PLA @BBL A1M", inherits="base", instantiation="true",
          compatible_printers=[PRINTER], filament_id="GFL99")
    write(f"{system}/filament/orphan.json", name="Generic X", inherits="missing", instantiation="true")
    write(f"{system}/process/std.json", name="Standard", instantiation="true", layer_height="0.2",
          compatible_printers=[PRINTER], **{"from": "system"})
    write("user/1/process/My fine.json", name="other", inherits="Standard", layer_height="0.1", **{"from": "User"})
    write("user/1/process/loop.json", inherits="loop")
    (tmp_path / "studio/user/1/process/broken.json").write_text("{", encoding="utf-8")
    return profiles.Library(tmp_path / "studio")


def test_profiles(library):
    assert library.names("process", PRINTER) == (["My fine"], ["Standard"])
    assert library.flat("process", "My fine")["layer_height"] == "0.1"
    assert library.flat("process", "My fine")["compatible_printers"] == [PRINTER]
    assert library.system_ancestor("process", "My fine") == "Standard"
    assert library.system_ancestor("process", "loop") is None
    assert library.printer_name("N1", "0.4") == PRINTER
    assert library.printer_name("N1", "0.9") is None and library.printer_name(None) is None
    with pytest.raises(profiles.ProfileError):
        library.flat("process", "nothing")


def test_materials(library):
    (pla,) = library.materials(PRINTER)
    assert pla == profiles.Material("PLA", "PLA", "GFL99", 220, 190, 240)
    assert library.materials(None) == profiles.FALLBACK_MATERIALS


# --- filament ---

PLA, PETG = profiles.FALLBACK_MATERIALS


def test_filament_commands():
    assert filament.purge_temperature(PETG, PLA) == 240          # PETG must melt, PLA allows 240
    assert filament.purge_temperature(PLA, PETG) == 240
    hot = profiles.Material("PC", "PC", "X", 280, 260, 290)
    assert filament.purge_temperature(hot, PLA) == PLA.high      # never too hot for the new one
    assert filament.unload(PLA).command == {"command": "ams_change_filament", "ams_id": 255, "slot_id": 255,
                                            "target": 255, "curr_temp": 220, "tar_temp": 220}
    assert filament.load(PLA, PLA, True).command["ams_id"] == 255
    assert filament.load(PLA, PLA, False).command["target"] == 254


def test_no_filament_change_while_printing_or_changing():
    action = filament.load(PLA, PLA, True)
    assert action.possible(parse()) and action.possible(parse(gcode_state="FAILED"))
    assert not action.possible(parse(gcode_state="RUNNING")) and not action.possible(parse(gcode_state="PAUSE"))
    assert not action.possible(parse(ams_status=0x102)) and action.successful(parse(ams_status=0x102))
    assert action.possible(parse(ams_status=768))                # idle value of a real A1 mini
    assert not filament.NOZZLE_OFF.possible(parse(gcode_state="PAUSE"))


def test_job_waits_for_start_and_notices_standstill():
    clock = Clock()
    job = filament.Job("load", PLA, clock)
    assert not job.ended(parse())                                # not started yet
    assert not job.ended(parse(ams_status=0x102))
    clock.now = filament.STEP_SECONDS + 1
    assert not job.ended(parse(ams_status=0x106, print_error=0x07FF8007))
    assert not job.overdue()
    clock.now *= 3
    assert job.overdue() and not job.overdue()
    assert job.ended(parse())
    assert job.result(parse()) == "loaded" and job.result(parse(hw_switch_state=0)) == "load_failed"


def test_every_change_text_exists():
    texts = i18n.load("de")
    assert all(f"change.step.{step}" in texts for step in status.CHANGE_STEPS)
    assert all(f"control.not_now.{name}" in texts and f"control.sent.{name}" in texts
               for name in ("load", "unload", "abort_change"))
    assert all(f"change.result.{result}" in texts
               for result in ("loaded", "load_failed", "unloaded", "unload_failed", "aborted"))
    assert "Unbekannt" not in status.summary(parse(ams_status=0x1FF))
