"""Start a sliced file that is already on the printer."""
import re
import zipfile

from .control import FREE, Action

# Same options as the print dialog of Bambu Studio for the A1 mini.
OPTIONS = {
    "bed_leveling": True, "auto_bed_leveling": 1,
    "flow_cali": True, "extrude_cali_flag": 1, "extrude_cali_manual_mode": 0,
    "vibration_cali": False, "layer_inspect": True, "timelapse": False,
}


_UMLAUTS = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "Ä": "Ae", "Ö": "Oe", "Ü": "Ue", "ß": "ss"})


def remote_name(file):
    """File name for the printer. Only characters that are safe in a URL."""
    stem = re.sub(r"[^A-Za-z0-9_-]+", "_", file.name.removesuffix(".gcode.3mf").translate(_UMLAUTS)).strip("_")
    return f"{stem or 'print'}.gcode.3mf"


def start_action(file, plate=1):
    with zipfile.ZipFile(file) as archive:
        checksum = archive.read(f"Metadata/plate_{plate}.gcode.md5").decode().strip()
    name = remote_name(file)
    return Action("start_print", {
        "command": "project_file", "param": f"Metadata/plate_{plate}.gcode", "url": f"file:///sdcard/{name}",
        "subtask_name": name.removesuffix(".gcode.3mf"), "md5": checksum,
        "project_id": "0", "profile_id": "0", "task_id": "0", "subtask_id": "0", "plate_idx": str(plate),
        "bed_type": "auto",
        # External spool, no AMS
        "use_ams": False, "ams_mapping": [-1], "ams_mapping2": [{"ams_id": 255, "slot_id": 0}],
        **OPTIONS,
    }, FREE, ("PREPARE", "RUNNING"), seconds=120, condition=lambda status: status.change_step is None)
