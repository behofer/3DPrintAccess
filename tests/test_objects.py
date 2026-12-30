"""Settings catalogue, 3D models and their pictures, sliced files."""
import re
import zipfile
import zlib

import numpy as np
import pytest

from printaccess import firewall, i18n, model, options, reference, render, toolpath
from printaccess.printer import preview, simulator, status
from printaccess.printer.upload import UploadError
from samples import box, make_sliced


@pytest.fixture(autouse=True)
def german():
    i18n.set_language("de")


# --- settings ---

def option(key, kind="process"):
    return options.catalogue()[kind, key]


@pytest.mark.parametrize("language", i18n.LANGUAGES)
def test_every_setting_has_a_label(language):
    i18n.set_language(language)
    texts = i18n.load(language)
    known = {f"option.{kind}.{key}" for kind, key in options.catalogue()}
    assert known == {key for key in texts if key.startswith("option.")}
    for item in options.catalogue().values():
        assert f"group.{item.kind}.{item.group}" in texts
        assert item.type in (*options.NUMBERS, "bool", "choice", "text", "code")
        for value in item.choices:
            assert item.choice_label(value) != value or "%" in value, (item.key, value)
    for kind in ("process", "filament"):       # two settings that sound the same cannot be told apart
        labels = [item.label for item in options.catalogue().values() if item.kind == kind]
        assert len(set(labels)) == len(labels)


@pytest.mark.parametrize("key, kind, text, old, new", [
    ("layer_height", "process", " 0,28 ", "0.2", "0.28"), ("sparse_infill_density", "process", "40", "15%", "40%"),
    ("sparse_infill_density", "process", "40 %", "15%", "40%"), ("seam_gap", "process", "0.1", "15%", "0.1"),
    ("seam_gap", "process", "10%", "15%", "10%"), ("outer_wall_speed", "process", "100", ["200"], ["100"]),
    ("outer_wall_speed", "process", "100", ["200", "300"], ["100", "100"]),
    ("outer_wall_speed", "process", "100; 90", ["200", "300"], ["100", "90"]),
    ("xy_hole_compensation", "process", "-0,1", "0", "-0.1"), ("fan_max_speed", "filament", "80 %", ["100"], ["80"]),
    ("filament_z_hop", "filament", "", ["0.4"], ["nil"]), ("filament_wipe", "filament", "nil", ["1"], ["nil"]),
    ("filament_start_gcode", "filament", "G1 X1; a\nG1 X2; b", ["x"], ["G1 X1; a\nG1 X2; b"])])
def test_values_keep_their_shape(key, kind, text, old, new):
    assert options.parse(option(key, kind), text, old) == new


@pytest.mark.parametrize("key, text, old, problem", [
    ("layer_height", "many", "0.2", "not_a_number"), ("layer_height", "", "0.2", "not_a_number"),
    ("layer_height", "1e5", "0.2", "not_a_number"), ("layer_height", "-1", "0.2", "negative"),
    ("wall_loops", "2.5", "2", "not_whole"), ("layer_height", "1; 2", "0.2", "one_value"),
    ("outer_wall_speed", "1; 2; 3", ["1", "2"], "count")])
def test_wrong_values_are_explained(key, text, old, problem):
    with pytest.raises(options.ValueProblem) as error:
        options.parse(option(key), text, old)
    assert error.value.args[0] == f"advanced.{problem}" and i18n.t(error.value.args[0], **error.value.args[1])


def test_shown_values():
    assert options.shown(option("outer_wall_speed"), ["200", "200"]) == "200 mm/s"
    assert options.shown(option("outer_wall_speed"), ["200", "300"]) == "200; 300 mm/s"
    assert options.shown(option("enable_support"), "1") == "An"
    assert options.shown(option("sparse_infill_pattern"), "grid") == "Gitter"
    assert options.shown(option("filament_z_hop", "filament"), ["nil"]) == "Wie im Druckerprofil"


def test_same():
    assert options.same("0.20", "0.2") and options.same(["1", "1"], "1") and options.same("", "")
    assert not options.same("15%", "15") and not options.same(["1", "2"], "1") and not options.same("", "0")


def test_available_settings():
    found = {item.key: (item, value) for item, value in options.available(
        "process", {"layer_height": "0.2", "name": "x", "inherits": "y", "brand_new": "7"})}
    assert found["layer_height"][1] == "0.2"
    assert found["fuzzy_skin"][1] == "none"                      # missing in profiles, but known
    assert found["brand_new"][0].label == "Brand new"            # a newer Bambu Studio
    assert "name" not in found and "inherits" not in found and "wall_loops" not in found
    pressure = dict((item.key, value) for item, value in options.available("filament", {}))
    assert pressure["pressure_advance"] == ["0.02"]              # filament values are lists


def test_unusual_temperatures():
    profile = {"nozzle_temperature_range_low": ["190"], "nozzle_temperature_range_high": ["240"]}
    warn = options.temperature_warnings
    assert warn(profile, {"nozzle_temperature": ["260"]}) == [(260, 190, 240)]
    assert warn(profile, {"nozzle_temperature": ["260"], "nozzle_temperature_range_high": ["300"]})
    assert not warn(profile, {"nozzle_temperature": ["230"]}) and not warn({}, {"nozzle_temperature": ["500"]})


# --- 3D models ---

_NS = ('xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02" '
       'xmlns:p="http://schemas.microsoft.com/3dmanufacturing/production/2015/06"')
_MESH = ('<mesh><vertices><vertex x="0" y="0" z="0"/><vertex x="1" y="0" z="0"/><vertex x="0" y="1" z="0"/></vertices>'
         '<triangles><triangle v1="0" v2="1" v3="2"/></triangles></mesh>')


def write_3mf(file, main, **others):
    with zipfile.ZipFile(file, "w") as archive:
        archive.writestr("3D/3dmodel.model", main)
        for name, text in others.items():
            archive.writestr(f"3D/Objects/{name}.model", text)
    return file


def test_3mf_with_parts_in_other_files(tmp_path):
    """The way Bambu Studio writes it: components in other files, each with its own place."""
    file = write_3mf(
        tmp_path / "a.3mf",
        f'<model unit="millimeter" {_NS}><resources><object id="9" type="model"><components>'
        '<component p:path="/3D/Objects/one.model" objectid="1" transform="1 0 0 0 1 0 0 0 1 10 0 0"/>'
        '<component p:path="/3D/Objects/one.model" objectid="1" transform="0 1 0 -1 0 0 0 0 1 0 0 5"/>'
        '</components></object></resources><build><item objectid="9" transform="2 0 0 0 2 0 0 0 2 100 0 0"/>'
        '<item objectid="9" printable="0"/></build></model>',
        one=f'<model {_NS}><resources><object id="1">{_MESH}</object></resources></model>')
    first, second = model.read(file)
    assert first.tolist() == [[120, 0, 0], [122, 0, 0], [120, 2, 0]]
    assert second.tolist() == [[100, 0, 10], [100, 2, 10], [98, 0, 10]]


@pytest.mark.parametrize("main", ["", "<model", f'<model {_NS}><build><item objectid="1"/></build></model>',
                                  f'<model {_NS}><resources><object id="1"><components><component objectid="1"/>'
                                  '</components></object></resources><build><item objectid="1"/></build></model>'])
def test_broken_3mf(tmp_path, main):
    with pytest.raises(model.ModelError):
        model.read(write_3mf(tmp_path / "a.3mf", main))


def test_own_3mf_can_be_read(tmp_path):
    model.write_3mf(model.read_stl(box(tmp_path / "a.stl", 10, 20, 30)), tmp_path / "a.3mf")
    corners = model.read(tmp_path / "a.3mf").reshape(-1, 3)
    assert corners.min(axis=0).tolist() == [-5, -10, 0] and corners.max(axis=0).tolist() == [5, 10, 30]


# --- drawing ---

def test_drawing_shows_the_nearest_surface():
    low = np.array([[[0, 0, 0], [10, 0, 0], [0, 10, 0]], [[10, 10, 0], [10, 0, 0], [0, 10, 0]]], float)
    high = low * 0.4 + [0, 0, 5]

    class Both:
        def chunks(self):
            yield high, (255, 0, 0), None       # the order must not matter
            yield low, (0, 0, 255), None

        def bounds(self):
            return np.zeros(3), np.array([10, 10, 5])
    picture = render.draw(Both(), (render.TOP,), pixels=100)
    assert picture.shape == (100, 100, 3)
    assert picture[80, 20, 0] > 0 and picture[80, 20, 2] == 0      # the small red one is in front, lower left
    assert picture[20, 80, 2] > 0 and picture[20, 80, 0] == 0
    assert picture[0, 0].tolist() == [255, 255, 255]


def test_sheet_with_four_views(tmp_path):
    picture = render.draw(render.Mesh(model.read_stl(box(tmp_path / "a.stl", 10, 20, 30))), pixels=60)
    assert picture.shape == (120, 120, 3) and picture.dtype == np.uint8
    for rows in (slice(0, 60), slice(60, 120)):
        for columns in (slice(0, 60), slice(60, 120)):
            assert (picture[rows, columns] != 255).mean() > 0.1


GCODE = """; FEATURE: Custom
G1 X0 Y0 E5
G1 X100 Y0 E5
; CHANGE_LAYER
; LAYER_HEIGHT: 0.2
G1 X10 Y10 Z0.2 F9000
; FEATURE: Outer wall
G1 X20 Y10 E.5
G1 X20.1 Y10 E.01
G1 X30 Y10 E.5 ; comment X99
G1 X40 Y40 E-.5
; FEATURE: Support
G1 X50 Y40 E.5
; CHANGE_LAYER
G1 Z0.4
; FEATURE: Top surface
G1 X40 Y40
G2 X60 Y40 I10 J0 E1
""".splitlines()


def test_toolpath():
    path = toolpath.parse(GCODE)
    assert len(path.layers) == 2 and path.has_support()
    first = path.until(1)
    assert first.segments[:, :5] == pytest.approx(
        np.array([[10, 10, 20, 10, 0.2], [20, 10, 30, 10, 0.2], [40, 40, 50, 40, 0.2]]), abs=0.05)
    assert first.segments[:, 6].tolist() == [toolpath.WALL, toolpath.WALL, toolpath.SUPPORT]
    arc = path.segments[len(first.segments):]
    assert arc[-1, 2:4].tolist() == [60, 40] and arc[:, 3].max() == pytest.approx(50, abs=0.5)    # clockwise: over the top
    assert not len(path.until(0).segments) and len(path.until(99).segments) == len(path.segments)
    assert (render.draw(path, pixels=60) != 255).any()


def test_too_large_file(monkeypatch):
    monkeypatch.setattr(toolpath, "MAX_SEGMENTS", 1)
    with pytest.raises(toolpath.TooLarge):
        toolpath.parse(GCODE)


# --- which object is being printed ---

class Printer:
    def __init__(self, picture=None, error=None):
        self.picture, self.error, self.asked = picture, error, []

    def preview(self, names, plate):
        self.asked.append((names, plate))
        if self.error:
            raise self.error
        return self.picture


def current(**changes):
    raw = {**simulator.PracticeMachine().raw, "gcode_state": "RUNNING", "subtask_name": "Dose", "layer_num": 1,
           "total_layer_num": 50, **changes}
    return status.parse(raw, simulator.SERIAL)


@pytest.fixture
def printed(tmp_path, monkeypatch):
    monkeypatch.setattr(reference, "folder", lambda: tmp_path / "printing")
    head = "; total estimated time: 1h\n; total layer number: 50\n; total filament weight [g] : 2\n"
    reference.keep(make_sliced(tmp_path / "Alt.gcode.3mf"))
    reference.keep(make_sliced(tmp_path / "Dose.gcode.3mf", head + "\n".join(GCODE)))
    assert [file.name for file in (tmp_path / "printing").glob("*.3mf")] == ["Dose.gcode.3mf"]


def test_own_print_is_drawn(printed):
    printer, finder = Printer(), reference.Finder()
    pictures = finder.pictures(printer, current())
    assert [what for what, _picture in pictures] == [reference.COMPLETE, reference.UNTIL_NOW] and not printer.asked
    assert finder.pictures(printer, current(gcode_state="FINISH")) == []


def test_other_plate_of_own_print_is_drawn(tmp_path, monkeypatch):
    monkeypatch.setattr(reference, "folder", lambda: tmp_path / "printing")
    file = make_sliced(tmp_path / "Dose.gcode.3mf")
    with zipfile.ZipFile(file, "a") as archive:
        archive.writestr("Metadata/plate_2.gcode", "; total layer number: 9\n" + "\n".join(GCODE))
    reference.keep(file, 2)
    assert len(reference.Finder().pictures(Printer(), current(total_layer_num=9))) == 2


@pytest.mark.parametrize("changes", [{"total_layer_num": 51}, {"subtask_name": "Other"}, {"subtask_name": "../Dose"}])
def test_other_prints_use_the_preview_of_the_printer(printed, changes):
    printer, finder = Printer(b"PNG"), reference.Finder()
    now = current(gcode_file="/data/Metadata/plate_2.gcode", **changes)
    assert finder.pictures(printer, now) == finder.pictures(printer, now) == [(reference.PREVIEW, b"PNG")]
    assert printer.asked == [([f"{now.job}.gcode.3mf", f"{now.job}.3mf"], 2)]      # only once per print


def test_without_any_picture(printed):
    assert reference.Finder().pictures(Printer(error=UploadError()), current(subtask_name="x")) == []
    assert reference.Finder().pictures(object(), current(subtask_name="x")) == []
    printer = Printer()
    reference.Finder().pictures(printer, current(subtask_name="x\r\nDELE y"))
    assert printer.asked == [([], 1)]                                              # never a second FTP command


PNG = b"\x89PNG\r\n\x1a\n" + b"\0\0\0\4IDAT1234crc!" + b"\0\0\0\0IENDcrc!"


@pytest.mark.parametrize("compression", [zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED])
def test_preview_in_the_first_part_of_a_file(tmp_path, compression):
    class Stream:      # not seekable: then the sizes are missing in front, as in files of Bambu Studio
        def __init__(self):
            self.data = bytearray()

        def write(self, data):
            self.data += data
            return len(data)

        def flush(self):
            pass
    stream = Stream()
    with zipfile.ZipFile(stream, "w", compression) as archive:
        archive.writestr("[Content_Types].xml", "Metadata/plate_1.png")
        archive.writestr("Metadata/plate_1.png", PNG)
        archive.writestr("Metadata/plate_1.gcode", zlib.crc32(b"").to_bytes(4, "big") * 1000)
    found = [preview.find(stream.data[:end]) for end in range(0, len(stream.data), 7)]
    assert found[0] is None and found[-1] == PNG and set(found) == {None, PNG}
    assert preview.find(stream.data, plate=2) is None


# --- firewall ---

def test_firewall_rules():
    def rule(program=r"C:\App\3DPrintAccess.EXE", inbound=True, enabled=True, action=1, protocol=17, profiles=2):
        return program, inbound, enabled, action, protocol, profiles
    judge = lambda *rules, profile=2: firewall.judge(rules, profile, r"c:\app\3dprintaccess.exe")
    assert judge() == judge(rule(program=r"C:\other.exe")) == judge(rule(enabled=False)) == "missing"
    assert judge(rule()) == judge(rule(protocol=256)) == "open"
    assert judge(rule(), rule(action=0)) == "blocked"
    assert judge(rule(protocol=6)) == judge(rule(), profile=4) == judge(rule(inbound=False)) == "missing"


def test_firewall_check_never_fails():
    assert firewall.check()[0] in ("blocked", "missing", "open", "unknown")


# --- developer mode ---

@pytest.mark.parametrize("changes, blocked", [
    ({}, False), ({"fun": "3EC18FFF9CFF"}, False), ({"fun": "3EC1AFFF9CFF"}, True), ({"fun": "20000000"}, True),
    ({"fun": "?"}, False), ({"flag3": 221839}, False), ({"flag3": 221839 | 16}, True),
    ({"fun": "0", "flag3": 16}, False)])
def test_developer_mode(changes, blocked):
    assert current(**changes).commands_blocked is blocked


def test_help_uses_only_known_names():
    texts = i18n.load("de")
    assert re.search("LAN-Modus", texts["help.developer_mode_text"])
    assert {"help.firewall.blocked", "help.firewall.missing"} <= texts.keys()
