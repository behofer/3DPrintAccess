import json

import pytest

from printaccess import i18n, monitor, settings, vision
from printaccess.monitor import MINOR, OK, PROBLEM, UNCLEAR, Verdict
from printaccess.printer import simulator, status


class Clock:
    now = 1000.0

    def __call__(self):
        return self.now


@pytest.fixture(autouse=True)
def german(monkeypatch, tmp_path):
    i18n.set_language("de")
    monkeypatch.setattr(settings, "_file", lambda: tmp_path / "settings.json")


def printing(**changes):
    raw = {**simulator.PracticeMachine().raw, "gcode_state": "RUNNING", "layer_num": 5, "subtask_name": "Dose", **changes}
    return status.parse(raw, simulator.SERIAL)


class Print:
    """A monitor and the status of a print."""

    def __init__(self):
        self.clock = Clock()
        self.monitor = monitor.Monitor(10, self.clock)
        self.status = None
        self.report()

    def report(self, **changes):
        old, self.status = self.status, printing(**changes)
        self.monitor.on_status(old, self.status)

    def look(self, kind, cause="SPAGHETTI", seconds=5):
        """One check with a later report of the printer. Returns (outcome, may it pause?)."""
        assert self.monitor.due(self.status)
        check = self.monitor.begin()
        self.clock.now += seconds
        self.report()
        outcome = self.monitor.answered(check, Verdict(kind, cause, "text"))
        allowed = outcome in ("problem", "still_problem") and self.monitor.may_pause(check, self.status)
        return outcome, allowed

    def wait(self, seconds):
        self.clock.now += seconds


@pytest.fixture
def running():
    return Print()


@pytest.mark.parametrize("answer, kind, cause", [
    ("VERDICT: OK\nCAUSE: NONE\nAlles gut.", OK, "OTHER"),
    ("**VERDICT: PROBLEM**\n\n**CAUSE: SPAGHETTI**\nLose Fäden.", PROBLEM, "SPAGHETTI"),
    ("verdict: problem.\ncause: detached\nx", PROBLEM, "DETACHED"),
    ("VERDICT: PROBLEM\nLose Fäden.", PROBLEM, "OTHER"),            # no cause: never enough for a pause
    ("VERDICT: OK|MINOR|PROBLEM|UNCLEAR\nx", UNCLEAR, "OTHER"),    # repeats the choices
    ("VERDICT: one of PROBLEM\nx", UNCLEAR, "OTHER"),
    ("There is a PROBLEM.\nVERDICT: PROBLEM", UNCLEAR, "OTHER"), ("", UNCLEAR, "OTHER")])
def test_only_an_exact_answer_is_a_verdict(answer, kind, cause):
    verdict = monitor.read_verdict(answer)
    assert (verdict.kind, verdict.cause) == (kind, cause)


def test_text_and_cut_off_answers():
    answer = "VERDICT: PROBLEM\nCAUSE: BLOB\nKlumpen an der Düse.\nBitte prüfen."
    assert monitor.read_verdict(answer).text == "Klumpen an der Düse. Bitte prüfen."
    assert monitor.read_verdict(answer, complete=False).kind == UNCLEAR


def test_first_look_at_once_then_in_the_interval(running):
    assert running.look(OK) == ("news", False)
    running.wait(599)
    assert not running.monitor.due(running.status)
    running.wait(1)
    assert running.look(OK) == ("quiet", False)          # not the same news again


def test_two_looks_are_needed_for_a_pause(running):
    assert running.look(PROBLEM) == ("look_again", False)
    assert not running.monitor.due(running.status)
    running.wait(monitor.SECOND_LOOK_SECONDS)
    assert running.look(PROBLEM) == ("problem", True)
    running.wait(600)
    assert running.look(PROBLEM)[0] == "look_again"
    running.wait(monitor.SECOND_LOOK_SECONDS)
    assert running.look(PROBLEM) == ("still_problem", True)


@pytest.mark.parametrize("second, outcome", [((OK, "OTHER"), "news"), ((UNCLEAR, "OTHER"), "news"),
                                             ((PROBLEM, "BLOB"), "problem"), ((MINOR, "OTHER"), "news")])
def test_doubt_never_pauses(running, second, outcome):
    running.look(PROBLEM)
    running.wait(monitor.SECOND_LOOK_SECONDS)
    assert running.look(*second) == (outcome, False)


def test_unknown_cause_never_pauses(running):
    running.look(PROBLEM, "OTHER")
    running.wait(monitor.SECOND_LOOK_SECONDS)
    assert running.look(PROBLEM, "OTHER") == ("problem", False)


def test_too_old_picture_never_pauses(running):
    running.look(PROBLEM)
    running.wait(monitor.SECOND_LOOK_SECONDS)
    assert running.look(PROBLEM, seconds=monitor.MAX_AGE_SECONDS + 1) == ("problem", False)


@pytest.mark.parametrize("event", [
    lambda it: it.report(gcode_state="PAUSE"), lambda it: it.report(subtask_name="Other"),
    lambda it: it.report(layer_num=1), lambda it: it.report(gcode_state="PREPARE"),
    lambda it: it.report(gcode_state="FINISH"), lambda it: it.monitor.forget()])
def test_answer_for_another_print_is_dropped(running, event):
    running.look(PROBLEM)
    running.wait(monitor.SECOND_LOOK_SECONDS)
    check = running.monitor.begin()
    event(running)
    running.wait(1)
    running.report()
    assert running.monitor.answered(check, Verdict(PROBLEM, "SPAGHETTI", "")) == "stale"
    assert not running.monitor.may_pause(check, running.status)


def test_no_pause_without_fresh_news_from_the_printer(running):
    running.look(PROBLEM)
    running.wait(monitor.SECOND_LOOK_SECONDS)
    check = running.monitor.begin()
    running.wait(5)
    assert running.monitor.answered(check, Verdict(PROBLEM, "SPAGHETTI", "")) == "problem"
    assert not running.monitor.may_pause(check, running.status)
    running.report()
    assert running.monitor.may_pause(check, running.status)
    assert not running.monitor.may_pause(check, None)        # connection lost
    assert not running.monitor.may_pause(check, printing(gcode_state="PAUSE"))


def test_user_who_resumes_is_not_paused_again(running):
    running.look(PROBLEM)
    running.wait(monitor.SECOND_LOOK_SECONDS)
    assert running.look(PROBLEM)[1]
    running.monitor.paused = True
    running.report(gcode_state="PAUSE")
    running.wait(3600)
    running.report()
    assert not running.monitor.due(running.status)           # not at once again
    running.wait(600)
    running.look(PROBLEM)
    running.wait(monitor.SECOND_LOOK_SECONDS)
    assert running.look(PROBLEM)[1] is False
    running.status = None                                    # an interrupted connection changes nothing about that
    running.report()
    assert running.monitor.overruled
    running.report(gcode_state="PREPARE")
    assert not running.monitor.overruled                     # but the next print does


def test_only_running_prints_are_watched(running):
    for changes in ({"layer_num": 0}, {"gcode_state": "PAUSE"}, {"gcode_state": "PREPARE"},
                    {"print_error": 0x07FF8007}):
        assert not running.monitor.due(printing(**changes))
    assert not running.monitor.due(None)


def test_errors_and_blindness_are_reported_once(running):
    def fail():
        running.wait(600)
        return running.monitor.failed(running.monitor.begin())
    assert [fail(), fail()] == [True, False]
    running.wait(600)
    assert running.look(OK)[0] == "news"                     # works again
    outcomes = []
    for _ in range(4):
        running.wait(600)
        outcomes.append(running.look(UNCLEAR)[0])
    assert outcomes == ["quiet", "quiet", "blind", "quiet"]


def test_settings():
    assert monitor.load_settings() == monitor.Settings(False, 10, False)     # everything is off by default
    monitor.save_settings(monitor.Settings(True, 3, True))
    assert monitor.load_settings() == monitor.Settings(True, 3, True)
    for damaged in ({"enabled": "yes", "minutes": 1, "pause": 1}, [], None):
        settings.save(monitor=damaged)
        assert monitor.load_settings() == monitor.Settings()
    assert (monitor.MINUTES[0], monitor.MINUTES[-1]) == (3, 15)


def test_sending_regularly_needs_its_own_consent():
    config = vision.Config("https://openrouter.ai/api/v1", "m", False)
    vision.remember_consent(config)
    assert not monitor.consent_given(config)
    monitor.remember_consent(config)
    assert monitor.consent_given(config) and json.loads(settings._file().read_text())["monitor_consent"]
    assert monitor.consent_given(vision.Config("http://localhost:1/v1", "m", False))


def test_texts():
    for language in i18n.LANGUAGES:
        assert all(f"monitor.kind.{kind}" in i18n.load(language) for kind in monitor.KINDS)
