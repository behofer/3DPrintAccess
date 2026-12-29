import json
import re
import string
import threading
from pathlib import Path

import pytest

from printaccess import i18n
from printaccess.printer import connection, credentials, messages, simulator, status

SOURCE = Path(i18n.__file__).parent


@pytest.fixture(autouse=True)
def german(monkeypatch, tmp_path):
    i18n.set_language("de")
    # Tests must not depend on the Bambu Studio installation of this computer.
    monkeypatch.setattr(messages, "folders", lambda: (tmp_path / "hms",))
    messages._table.cache_clear()


def raw(**changes):
    return {**next(simulator.script()), **changes}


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
    used = set(re.findall(r'"((?:app|menu|main|button|state|status|duration|message|error|test)\.[\w.]+)"', code))
    assert len(used) > 40
    assert used - i18n.load("de").keys() == set()


@pytest.mark.parametrize("language", i18n.LANGUAGES)
@pytest.mark.parametrize("prefixes", [("menu.printer", "menu.help"),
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
    assert "07FF8007" in status.changes(warmer, question)[1]
    assert status.changes(question, first)[-1] == "Die Meldung am Drucker ist erledigt."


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
    data = b"NOTIFY * HTTP/1.1\r\nLocation: 192.0.2.7\r\nUSN: 030TEST\r\n\r\n"
    assert connection.parse_announcement(data) == ("030TEST", "192.0.2.7")
    assert connection.parse_announcement(b"\xff\x00") == (None, None)


class FakeClient:
    def __init__(self):
        self.sent, self.disconnected = [], False

    def subscribe(self, topic):
        pass

    def publish(self, _topic, payload):
        self.sent.append(json.loads(payload))

    def disconnect(self):
        self.disconnected = True


class Reason:
    def __init__(self, failure):
        self.is_failure = failure


class Message:
    def __init__(self, data):
        self.payload = data if isinstance(data, bytes) else json.dumps(data).encode()


def make_connection():
    reports, problems = [], []
    return connection.PrinterConnection(credentials.Credentials("030TEST", "secret"),
                                        reports.append, problems.append), reports, problems


def test_connection_only_asks_for_status_and_merges():
    link, reports, problems = make_connection()
    client = FakeClient()
    link._connected(client, None, None, Reason(False))
    assert client.sent == [connection.PUSH_ALL]
    for data in (b"\xffbroken", [1], {"info": {}}, {"print": {"command": "pause"}}, {"print": {"mc_percent": 5}}):
        link._message(None, None, Message(data))
    assert reports == []   # incomplete without the state
    link._message(None, None, Message({"print": {"command": "push_status", "gcode_state": "IDLE"}}))
    assert reports == [{"mc_percent": 5, "command": "push_status", "gcode_state": "IDLE"}]
    link._disconnected(None, None, None, None)
    link._disconnected(None, None, None, None)
    assert problems == ["error.connection_lost"]


def test_refused_login_does_not_retry():
    link, _reports, problems = make_connection()
    client = FakeClient()
    link._connected(client, None, None, Reason(True))
    assert problems == ["error.login_refused"] and client.disconnected and client.sent == []


# --- practice printer ---

def test_practice_printer_plays_whole_print():
    reports, done = [], threading.Event()

    def collect(report):
        reports.append(report)
        if report["gcode_state"] == "FINISH":
            done.set()

    simulator.PracticePrinter(collect, step_seconds=0).start()
    assert done.wait(5)
    old, spoken = None, []
    for report in reports:
        new = status.parse(report, simulator.SERIAL)
        spoken += status.changes(old, new)
        old = new
    assert spoken[0] == "Drucker ist bereit."
    assert spoken[-1] == "Druck ist fertig."
    assert any("07FF8007" in text for text in spoken)
