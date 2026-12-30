"""Turn raw printer reports into a status, and a status into sentences. No network, no windows."""
from dataclasses import dataclass

from ..i18n import language, t
from . import messages
from .control import ANSWERABLE
from .models import device_prefix, tested_name

_CHANGE_RUNNING = 1             # upper byte of ams_status
CHANGE_STEPS = (2, 3, 4, 5, 6, 7)

STATES = ("IDLE", "PREPARE", "RUNNING", "PAUSE", "FINISH", "FAILED", "SLICING")


def merge(old, new):
    """The printer sends partial reports; merge them into the full picture."""
    result = dict(old)
    for key, value in new.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            value = merge(result[key], value)
        result[key] = value
    return result


def _number(value):
    try:
        return round(float(value))
    except (TypeError, ValueError):
        return None


@dataclass(frozen=True)
class Status:
    device: str               # first characters of the serial number, never the whole number
    model: str | None         # None: nobody has tested this model yet
    state: str
    job: str
    percent: int | None
    layer: int | None
    layers: int | None
    minutes_left: int | None
    nozzle: int | None
    nozzle_target: int | None
    bed: int | None
    bed_target: int | None
    filament_present: bool | None
    has_ams: bool
    change_step: int | None   # step of a running filament change
    loaded_type: str          # filament type set at the printer for the external spool
    nozzle_diameter: str
    new_protocol: bool        # firmware calls the external spool 255 instead of 254
    file: str                 # what the printer says about the printed file, with or without path
    commands_blocked: bool    # the printer says that it only obeys signed commands: developer mode is off
    codes: tuple              # codes of all active messages, 8 or 16 hex digits

    @property
    def tested(self):
        """Has somebody controlled a printer like this with our commands?"""
        return self.model is not None and not self.has_ams


def _new_protocol(raw):
    """Same check as in Bambu Studio."""
    return (all(key in raw for key in ("cfg", "fun", "aux", "stat"))
            or bool((_number(raw.get("flag3")) or 0) >> 9 & 1))


def _commands_blocked(raw):
    """Is developer mode certainly off?

    Newer firmware says it in the field "fun". An A1 mini does not send this field; there bit 4 of "flag3" is the
    best sign we know. It is not set on our printer with developer mode on; the opposite is only hearsay.
    So this is good for a warning, never for a lock.
    """
    try:
        return bool(int(str(raw["fun"]), 16) >> 29 & 1)
    except (KeyError, ValueError):
        return bool((_number(raw.get("flag3")) or 0) >> 4 & 1)


def parse(raw, serial):
    codes = []
    error = _number(raw.get("print_error"))
    if error:
        codes.append(f"{error:08X}")
    for entry in raw.get("hms") or ():
        codes.append(f"{int(entry['attr']):08X}{int(entry['code']):08X}")
    switch = raw.get("hw_switch_state")
    ams = raw.get("ams")
    ams_status = _number(raw.get("ams_status")) or 0
    return Status(
        device=device_prefix(serial), model=tested_name(serial),
        state=raw.get("gcode_state", ""), job=raw.get("subtask_name") or "",
        percent=_number(raw.get("mc_percent")),
        layer=_number(raw.get("layer_num")), layers=_number(raw.get("total_layer_num")),
        minutes_left=_number(raw.get("mc_remaining_time")),
        nozzle=_number(raw.get("nozzle_temper")), nozzle_target=_number(raw.get("nozzle_target_temper")),
        bed=_number(raw.get("bed_temper")), bed_target=_number(raw.get("bed_target_temper")),
        filament_present=None if switch is None else switch != 0,
        has_ams=bool(isinstance(ams, dict) and ams.get("ams")),
        change_step=ams_status & 0xFF if ams_status >> 8 == _CHANGE_RUNNING else None,
        loaded_type=(raw.get("vt_tray") or {}).get("tray_type") or "",
        nozzle_diameter=str(raw.get("nozzle_diameter") or "0.4"),
        new_protocol=_new_protocol(raw), file=str(raw.get("gcode_file") or ""),
        commands_blocked=_commands_blocked(raw),
        codes=tuple(codes))


def state_text(status):
    if status.state in STATES:
        return t(f"state.{status.state}")
    return t("state.unknown", state=status.state or "?")


def duration_text(minutes):
    hours, rest = divmod(minutes, 60)
    if hours and rest:
        return t("duration.hours_minutes", hours=hours, minutes=rest)
    if hours:
        return t("duration.hours", hours=hours)
    return t("duration.minutes", minutes=rest)


# Codes for which we know from experience what helps
HINTS = ("07FF8003", "07FF8010", "07FF8011")


def message_text(code, device):
    if code in ANSWERABLE:   # the text of Bambu Studio mentions buttons that have other names here
        return t(f"question.{code}")
    text = messages.lookup(code, language(), device)
    return t("message.known", text=text, code=code) if text else t("message.unknown", code=code)


def _change_text(status):
    if status.change_step in CHANGE_STEPS:
        return t(f"change.step.{status.change_step}")
    return t("change.running")


def _temperature(kind, value, target):
    if value is None:
        return []
    if target:
        return [t(f"status.{kind}_heating", value=value, target=target)]
    return [t(f"status.{kind}_off", value=value)]


def _progress(status):
    """Only while printing or paused: before that the printer still reports the previous job."""
    if status.state not in ("RUNNING", "PAUSE"):
        return []
    lines = []
    if not status.layer:   # the percentage already rises while heating, so layers are more honest
        lines.append(t("status.first_layer_pending"))
    elif status.layers:
        lines.append(t("status.layer", layer=status.layer, layers=status.layers))
    if status.percent is not None and status.layer:
        lines.append(t("status.percent", percent=status.percent))
    if status.minutes_left is not None:
        lines.append(t("status.time_left", duration=duration_text(status.minutes_left)))
    return lines


def lines(status):
    """Everything we know, one fact per line."""
    result = [t("status.state", state=state_text(status))]
    if status.change_step is not None:
        result.append(t("status.change", step=_change_text(status)))
    for code in status.codes:
        result.append(t("status.message", text=message_text(code, status.device)))
        if code in HINTS:
            result.append(t("status.hint", text=t(f"hint.{code}")))
        if code in ANSWERABLE:
            result.append(t("message.answer"))
    if status.job:
        key = "status.job" if status.state in ("PREPARE", "RUNNING", "PAUSE") else "status.last_job"
        result.append(t(key, job=status.job))
    result += _progress(status)
    result += _temperature("nozzle", status.nozzle, status.nozzle_target)
    result += _temperature("bed", status.bed, status.bed_target)
    if status.filament_present is not None:
        result.append(t("status.filament_yes" if status.filament_present else "status.filament_no"))
    if status.has_ams:
        result.append(t("status.ams_untested"))
    if status.loaded_type:
        result.append(t("status.loaded_type", type=status.loaded_type))
    result.append(t("status.model_tested", model=status.model) if status.model
                  else t("status.model_untested", device=status.device))
    return result


def summary(status):
    """Short version for speech."""
    parts = [state_text(status)]
    if status.change_step is not None:
        parts.append(_change_text(status))
    parts += [message_text(code, status.device) for code in status.codes]
    parts += _progress(status)
    return ". ".join(part.rstrip(".") for part in parts) + "."


def changes(old, new):
    """Sentences worth announcing. Unchanged things stay silent."""
    if old is None:
        return [summary(new)]
    result = []
    if new.state != old.state:
        result.append(state_text(new) + ".")
    if new.change_step != old.change_step:
        result.append(t("change.ended") if new.change_step is None else _change_text(new) + ".")
    for code in new.codes:
        if code not in old.codes:
            result.append(message_text(code, new.device))
            if code in ANSWERABLE:
                result.append(t("message.answer"))
    if old.codes and not new.codes:
        result.append(t("message.cleared"))
    return result
