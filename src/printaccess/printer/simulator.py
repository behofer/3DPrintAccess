"""Practice printer: plays a print without any hardware and obeys the same commands as a real one."""
import itertools
import threading

from .control import FILAMENT_VISIBLE

SERIAL = "030-PRACTICE"
STEP_SECONDS = 4
LAYERS = 20
QUESTION_LAYER = 3         # here the practice filament "gets stuck" once
QUESTION = int(FILAMENT_VISIBLE, 16)


class PracticeMachine:
    """The behaviour, without threads: tick() is one step in time, command() is one command."""

    def __init__(self):
        self.raw = {"gcode_state": "IDLE", "subtask_name": "", "nozzle_temper": 24.6, "nozzle_target_temper": 0,
                    "bed_temper": 23.1, "bed_target_temper": 0, "hw_switch_state": 1, "print_error": 0, "hms": [],
                    "mc_percent": 100, "mc_remaining_time": 0, "layer_num": 80, "total_layer_num": 80}
        self._steps = 0
        self._question_open = False   # the question comes back until it is answered with "done"

    def _set(self, **values):
        self.raw = {**self.raw, **values}

    def _ask(self):
        self._question_open = True
        self._set(gcode_state="PAUSE", print_error=QUESTION)

    def tick(self):
        self._steps += 1
        state = self.raw["gcode_state"]
        if self._question_open:
            self._ask()
        elif state == "IDLE":
            self._set(gcode_state="PREPARE", subtask_name="Practice cube", nozzle_target_temper=220,
                      bed_target_temper=65)
        elif state == "PREPARE" and self.raw["nozzle_temper"] < 100:
            self._set(nozzle_temper=140.2, bed_temper=48.9)
        elif state == "PREPARE":
            self._set(gcode_state="RUNNING", nozzle_temper=219.8, bed_temper=65.0, layer_num=0,
                      total_layer_num=LAYERS, mc_percent=20, mc_remaining_time=65)
        elif state == "RUNNING":
            layer = self.raw["layer_num"] + 1
            if layer > LAYERS:
                self._set(gcode_state="FINISH", nozzle_target_temper=0, bed_target_temper=0)
                return
            self._set(layer_num=layer, mc_percent=20 + 4 * layer, mc_remaining_time=65 - 3 * layer)
            if layer == QUESTION_LAYER:
                self._ask()

    def command(self, command):
        """Returns the reply, like the firmware does."""
        name, param, state = command["command"], command.get("param"), self.raw["gcode_state"]
        if name == "pause" and state in ("PREPARE", "RUNNING"):
            self._set(gcode_state="PAUSE")
        elif name == "resume" and state == "PAUSE":
            # Like the real printer: reports "printing" and stops again if a question is still open.
            self._set(gcode_state="RUNNING", print_error=0)
        elif name == "stop" and state in ("PREPARE", "RUNNING", "PAUSE"):
            self._question_open = False
            self._set(gcode_state="FAILED", print_error=0, nozzle_target_temper=0, bed_target_temper=0)
        elif name == "ams_control" and self._question_open and param in ("done", "resume"):
            self._question_open = param == "resume"
            self._set(print_error=0, gcode_state="RUNNING" if param == "done" else "PAUSE")
        else:
            return {**command, "result": "fail"}
        return {**command, "result": "success"}


class PracticePrinter:
    """Same interface as PrinterConnection."""

    serial = SERIAL

    def __init__(self, on_report, on_reply, step_seconds=STEP_SECONDS):
        self._on_report, self._on_reply, self._step = on_report, on_reply, step_seconds
        self._machine = PracticeMachine()
        self._numbers = itertools.count(1)
        self._lock = threading.Lock()
        self._stop = threading.Event()

    def start(self):
        threading.Thread(target=self._run, daemon=True).start()

    def close(self):
        self._stop.set()

    def send(self, command):
        number = str(next(self._numbers))
        with self._lock:
            reply = self._machine.command({**command, "sequence_id": number})
            self._on_reply(reply)
            self._on_report(self._machine.raw)
        return number

    def _run(self):
        while True:
            with self._lock:
                self._on_report(self._machine.raw)
            if self._stop.wait(self._step):
                return
            with self._lock:
                self._machine.tick()
