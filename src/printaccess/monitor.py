"""When to check a running print, and what follows from the answers. No network, no windows, no threads.

It can only lead to a pause, never to resuming or cancelling, and every doubt means: no pause.
"""
import re
import time
from dataclasses import dataclass

from . import settings
from .printer.control import ANSWERABLE

MINUTES = tuple(range(3, 16))
DEFAULT_MINUTES = 10
SECOND_LOOK_SECONDS = 20       # a problem has to be seen on two pictures
MAX_AGE_SECONDS = 300          # of the picture when the answer arrives
BLIND_AFTER = 3                # answers in a row without a judgement

OK, MINOR, PROBLEM, UNCLEAR = "OK", "MINOR", "PROBLEM", "UNCLEAR"
KINDS = (OK, MINOR, PROBLEM, UNCLEAR)
CAUSES = ("DETACHED", "SPAGHETTI", "BLOB", "NO_FILAMENT", "SHIFTED", "OTHER")


@dataclass(frozen=True)
class Verdict:
    kind: str
    cause: str
    text: str


def read_verdict(answer, complete=True):
    """Only an exact first line counts. A model that repeats the choices has not decided."""
    lines = [line for line in answer.strip().splitlines() if line.strip()]

    def value(index, name, allowed):
        if index >= len(lines):
            return None
        match = re.fullmatch(rf"{name}\s*:\s*(\w+)\.?", lines[index].strip(" *#`_"), re.I)
        found = match and match.group(1).upper()
        return found if found in allowed else None
    kind = value(0, "VERDICT", KINDS)
    cause = value(1, "CAUSE", (*CAUSES, "NONE")) if kind else None
    text = " ".join(line.strip() for line in lines[(1 if kind else 0) + (1 if cause else 0):])
    if not complete or not kind:
        return Verdict(UNCLEAR, "OTHER", text)
    return Verdict(kind, cause if cause in CAUSES else "OTHER", text)


@dataclass(frozen=True)
class Settings:
    enabled: bool = False
    minutes: int = DEFAULT_MINUTES
    pause: bool = False


def load_settings():
    data = settings.load().get("monitor")
    data = data if isinstance(data, dict) else {}
    minutes = data.get("minutes")
    return Settings(data.get("enabled") is True, minutes if minutes in MINUTES else DEFAULT_MINUTES,
                    data.get("pause") is True)


def save_settings(value):
    settings.save(monitor={"enabled": value.enabled, "minutes": value.minutes, "pause": value.pause})


def consent_given(config):
    """Sending pictures again and again needs its own consent."""
    return config.local or config.host in settings.load().get("monitor_consent", [])


def remember_consent(config):
    settings.save(monitor_consent=sorted({*settings.load().get("monitor_consent", []), config.host}))


@dataclass(frozen=True)
class Check:
    """One look at the print."""
    run: int
    time: float


class Monitor:
    def __init__(self, minutes=DEFAULT_MINUTES, clock=time.monotonic):
        self._clock = clock
        self.minutes = minutes
        self.run = 0                 # counts prints and interruptions: a late answer must not hit the next print
        self._last_report = None
        self.forget()

    def forget(self):
        """Another connection: nothing is known about the print."""
        self._job = None
        self._new_print()

    def _new_print(self):
        self._interrupt()
        self.last = None             # kind of the last verdict, "ERROR" if there was none
        self.paused = False          # the last pause came from here
        self.overruled = False       # the user went on after our pause and knows better
        self._unclear = 0
        self._agreed = False
        self._next = self._clock()   # the first look at once: it also shows whether camera and AI work

    def _interrupt(self):
        """Whatever was seen may be settled when the print goes on."""
        self.run += 1
        self.checking = None
        self.suspect = None          # verdict that waits for the second look

    def on_status(self, old, new):
        self._last_report = self._clock()
        restarted = old is not None and ((new.layer or 0) < (old.layer or 0) or new.state == "PREPARE" != old.state)
        if new.job != self._job or restarted:
            self._job = new.job
            self._new_print()
        elif old is None or old.state == "RUNNING" != new.state:
            self._interrupt()
        if old is not None and old.state == "PAUSE" and new.state == "RUNNING":
            self.plan()
            self.overruled = self.overruled or self.paused
            self.paused = False

    def plan(self):
        """The next look is one interval from now."""
        self._next = self._clock() + self.minutes * 60

    @staticmethod
    def watchable(status):
        """Before the first layer there is nothing to see, and a question of the printer comes first."""
        return (status is not None and status.state == "RUNNING" and bool(status.layer)
                and not set(status.codes) & set(ANSWERABLE))

    def due(self, status):
        return self.checking is None and self.watchable(status) and self._clock() >= self._next

    def begin(self):
        self.checking = Check(self.run, self._clock())
        return self.checking

    def _finish(self, check):
        """False if the answer belongs to something that is over."""
        if check is not self.checking:
            return False
        self.checking = None
        self.plan()        # from the end: a slow model must not check without a break
        return True

    def failed(self, check):
        """No picture or no answer. True if the user has to know: only the first time."""
        if not self._finish(check):
            return False
        news, self.last, self.suspect = self.last != "ERROR", "ERROR", None
        return news

    def answered(self, check, verdict):
        """What to do: stale, look_again, problem, still_problem, news, quiet or blind."""
        if not self._finish(check):
            return "stale"
        if verdict.kind == PROBLEM and self.suspect is None:
            self.suspect = verdict
            self._next = self._clock() + SECOND_LOOK_SECONDS
            return "look_again"
        first, self.suspect = self.suspect, None
        before, self.last = self.last, verdict.kind
        self._unclear = self._unclear + 1 if verdict.kind == UNCLEAR else 0
        if verdict.kind == PROBLEM:
            self._agreed = first.cause == verdict.cause != "OTHER"
            return "still_problem" if before == PROBLEM else "problem"
        if verdict.kind == UNCLEAR:
            return "blind" if self._unclear == BLIND_AFTER else "news" if before is None else "quiet"
        return "news" if before != verdict.kind else "quiet"

    def may_pause(self, check, status):
        """After problem or still_problem: is it certain enough, and still the same print?"""
        return (self._agreed and not self.overruled and check.run == self.run and self.watchable(status)
                and status.change_step is None and self._clock() - check.time <= MAX_AGE_SECONDS
                and self._last_report is not None and self._last_report > check.time)
