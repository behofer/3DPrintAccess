"""Practice printer: plays a whole print without any hardware."""
import threading

SERIAL = "030-PRACTICE"
STEP_SECONDS = 4
NOZZLE_QUESTION = 0x07FF8007   # "Does filament come out of the nozzle?"


def script():
    """Partial reports in the format of a real printer."""
    yield {"gcode_state": "IDLE", "subtask_name": "", "nozzle_temper": 24.6, "nozzle_target_temper": 0,
           "bed_temper": 23.1, "bed_target_temper": 0, "hw_switch_state": 1, "print_error": 0, "hms": [],
           "mc_percent": 100, "mc_remaining_time": 0, "layer_num": 80, "total_layer_num": 80}
    yield {"gcode_state": "PREPARE", "subtask_name": "Practice cube", "nozzle_target_temper": 220,
           "bed_target_temper": 65}
    yield {"nozzle_temper": 140.2, "bed_temper": 48.9}
    yield {"gcode_state": "RUNNING", "nozzle_temper": 219.8, "bed_temper": 65.0,
           "mc_percent": 24, "layer_num": 0, "total_layer_num": 5, "mc_remaining_time": 65}
    for layer in (1, 2):
        yield {"layer_num": layer, "mc_percent": 24 + layer * 15, "mc_remaining_time": 65 - layer * 12}
    yield {"gcode_state": "PAUSE", "print_error": NOZZLE_QUESTION}
    yield {}
    yield {"gcode_state": "RUNNING", "print_error": 0}
    for layer in (3, 4, 5):
        yield {"layer_num": layer, "mc_percent": 24 + layer * 15, "mc_remaining_time": 65 - layer * 12}
    yield {"gcode_state": "FINISH", "mc_percent": 100, "mc_remaining_time": 0,
           "nozzle_target_temper": 0, "bed_target_temper": 0}


class PracticePrinter:
    """Same interface as PrinterConnection."""

    serial = SERIAL

    def __init__(self, on_report, step_seconds=STEP_SECONDS):
        self._on_report, self._step = on_report, step_seconds
        self._stop = threading.Event()

    def start(self):
        threading.Thread(target=self._run, daemon=True).start()

    def close(self):
        self._stop.set()

    def _run(self):
        raw = {}
        for report in script():
            raw = {**raw, **report}
            self._on_report(raw)
            if self._stop.wait(self._step):
                return
