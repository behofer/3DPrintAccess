"""Load and unload filament on the external spool. The firmware does the work, we start it and watch.

Same commands as the "Load" and "Unload" buttons in Bambu Studio.
"""
import time

from .control import FREE, Action

NOZZLE_OFF = Action("nozzle_off", {"command": "gcode_line", "param": "M104 S0\n"}, FREE, seconds=30,
                    success=lambda status: status.nozzle_target == 0)
ABORT_CHANGE = Action("abort_change", {"command": "ams_control", "param": "abort"}, FREE, seconds=30,
                      condition=lambda status: status.change_step is not None,
                      success=lambda status: status.change_step is None)
STEP_SECONDS = 600           # no step takes longer than this


def _change(name, ams_id, slot_id, temperature):
    return Action(name, {"command": "ams_change_filament", "ams_id": ams_id, "slot_id": slot_id, "target": ams_id,
                         "curr_temp": temperature, "tar_temp": temperature}, FREE, seconds=30,
                  condition=lambda status: status.change_step is None,
                  success=lambda status: status.change_step is not None)


def unload(material):
    return _change("unload", 255, 255, material.hot)


def purge_temperature(old, new):
    """Hot enough to melt what is left of the old filament, but never too hot for the new one."""
    return min(max(old.hot, new.hot), new.high)


def load(old, new, new_protocol):
    """Newer firmware calls the external spool 255, older firmware 254."""
    return _change("load", 255 if new_protocol else 254, 0, purge_temperature(old, new))


def material_command(material):
    """Tell the printer which filament is on the external spool."""
    return {"command": "ams_filament_setting", "ams_id": 255, "slot_id": 0, "tray_id": 254,
            "tray_info_idx": material.id, "setting_id": "", "tray_type": material.type, "tray_color": "FFFFFFFF",
            "nozzle_temp_min": material.low, "nozzle_temp_max": material.high}


class Job:
    """One change that this app has started."""

    def __init__(self, kind, material, clock=time.monotonic):
        self.kind, self.material = kind, material
        self.aborted = False
        self._clock, self._step, self._deadline = clock, None, clock() + STEP_SECONDS

    @property
    def started(self):
        return self._step is not None

    def ended(self, status):
        """Follow the steps. True as soon as the printer has finished the change."""
        if status.change_step is None:
            return self.started
        if status.change_step != self._step or status.codes:   # time to think does not count
            self._step, self._deadline = status.change_step, self._clock() + STEP_SECONDS
        return False

    def overdue(self):
        """True once per STEP_SECONDS without progress."""
        if self._clock() > self._deadline:
            self._deadline = self._clock() + STEP_SECONDS
            return True
        return False

    def result(self, status):
        """Name of the result text."""
        if self.aborted:
            return "aborted"
        if self.kind == "load":
            return "load_failed" if status.filament_present is False else "loaded"
        return "unload_failed" if status.filament_present else "unloaded"
