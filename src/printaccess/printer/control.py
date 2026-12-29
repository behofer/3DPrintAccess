"""Commands for the printer and the check whether they really worked. No network, no windows."""
import time
from collections.abc import Callable
from dataclasses import dataclass

DEVELOPER_MODE_OFF = 84033543      # reply of the firmware to every command without developer mode

FILAMENT_VISIBLE = "07FF8007"      # question: does filament come out of the nozzle?
FILAMENT_EMPTY = "07FF8011"        # external spool is empty

FREE = ("IDLE", "FINISH", "FAILED")    # no print is active


@dataclass(frozen=True)
class Action:
    name: str
    command: dict
    states: tuple = ()             # possible in these states ...
    reached: tuple = ()            # ... and successful in these
    code: str | None = None        # answers this message; successful when the message is gone
    seconds: int = 60              # the printer must react within this time
    condition: Callable | None = None   # further condition for "possible"
    success: Callable | None = None     # replaces the check of "reached"

    def possible(self, status):
        if self.code:
            return self.code in status.codes
        return status.state in self.states and (self.condition is None or self.condition(status))

    def successful(self, status):
        if self.success:
            return self.success(status)
        return self.code not in status.codes if self.code else status.state in self.reached


PAUSE = Action("pause", {"command": "pause", "param": ""}, ("RUNNING", "PREPARE"), ("PAUSE",))
RESUME = Action("resume", {"command": "resume", "param": ""}, ("PAUSE",), ("RUNNING", "PREPARE"))
CANCEL = Action("cancel", {"command": "stop", "param": ""}, ("RUNNING", "PREPARE", "PAUSE"),
                FREE)
CONFIRM_FILAMENT = Action("confirm_filament", {"command": "ams_control", "param": "done"},
                          code=FILAMENT_VISIBLE, seconds=30)
PUSH_AGAIN = Action("push_again", {"command": "ams_control", "param": "resume"},
                    code=FILAMENT_VISIBLE, seconds=30)
FILAMENT_INSERTED = Action("filament_inserted", {"command": "ams_control", "param": "resume"},
                           code=FILAMENT_EMPTY, seconds=30)

ANSWERABLE = (FILAMENT_VISIBLE, FILAMENT_EMPTY)


class NotConnected(Exception):
    pass


class Controller:
    """Sends one action and watches until the printer confirms it by its state.

    A new action replaces a waiting one: cancelling must work at any time.
    """

    def __init__(self, send, clock=time.monotonic):
        self._send, self._clock = send, clock
        self.pending = None
        self._sequence, self._deadline = None, 0

    def start(self, action):
        self.pending = None
        self._sequence = self._send(action.command)
        self.pending, self._deadline = action, self._clock() + action.seconds

    def on_status(self, status):
        if self.pending and self.pending.successful(status):
            self.pending = None

    def on_reply(self, reply):
        """Key of the text for a refusal, or None. Success only counts once the state changes."""
        if not self.pending or str(reply.get("sequence_id")) != self._sequence:
            return None
        error = reply.get("err_code")
        if not error and str(reply.get("result", "")).lower() not in ("fail", "failed"):
            return None
        self.pending = None
        return "control.developer_mode_off" if error == DEVELOPER_MODE_OFF else "control.refused"

    def overdue(self):
        """The action the printer did not react to in time (once), or None."""
        if self.pending and self._clock() > self._deadline:
            action, self.pending = self.pending, None
            return action
        return None
