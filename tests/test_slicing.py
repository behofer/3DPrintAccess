import re
import zipfile

import pytest

from printaccess import i18n, model, slicing
from printaccess.printer import control, start
from printaccess.profiles import Library
from samples import PRINTER, box, make_library, make_sliced


# --- model ---

def test_read_binary_and_text_stl(tmp_path):
    assert model.read_stl(box(tmp_path / "a.stl", 1, 2, 3)).shape == (12, 3, 3)
    text = tmp_path / "b.stl"
    text.write_text("solid x\nfacet normal 0 0 1\nouter loop\nvertex 0 0 0\nvertex 1e1 0 0\nvertex 0 1 0\n")
    assert model.read_stl(text)[0][1][0] == 10


@pytest.mark.parametrize("content", [b"", b"hello", b"solid x\nvertex 1 2 3\n", b"\0" * 84])
def test_broken_stl(tmp_path, content):
    file = tmp_path / "x.stl"
    file.write_bytes(content)
    with pytest.raises(model.ModelError):
        model.read_stl(file)


# --- reading results ---

def test_inspect(tmp_path):
    info = '<metadata key="outside" value="true"/><warning msg="bed_temperature_too_high_than_filament"/>' \
           '<warning msg="something"/>'
    sliced, = slicing.inspect(make_sliced(tmp_path / "a.gcode.3mf", info=info), expected=[3])
    assert (sliced.minutes, sliced.grams, sliced.layers) == (76, 2.16, 50)
    assert (sliced.printer, sliced.filament_type) == (PRINTER, "PETG")
    assert sliced.outside and sliced.warnings == ("something",) and sliced.missing == 2 and sliced.plates == 1


def test_inspect_several_plates(tmp_path):
    info = "".join(f'<plate><metadata key="index" value="{number}"/>{more}</plate>' for number, more in (
        (1, ""), (2, '<metadata key="outside" value="true"/>')))
    file = make_sliced(tmp_path / "a.gcode.3mf", info=info)
    with zipfile.ZipFile(file, "a") as archive:
        archive.writestr("Metadata/plate_2.gcode", "; total layer number: 7\nM620 S0A\nM620 S1A\nM620 S255\n" + "".join(
            f"; start printing object, unique label id: {number}\n" for number in (15, 27, 15)))
        archive.writestr("Metadata/plate_2.gcode.md5", "DEF\n")
    first, second = slicing.inspect(file, expected=[1, 3])
    assert (first.plate, first.plates, first.parts, first.missing, first.outside, first.filaments) == (1, 2, 1, 0, False, 1)
    assert (second.plate, second.parts, second.missing, second.outside, second.filaments) == (2, 2, 1, True, 2)
    assert slicing.layers(file, 2) == second.layers == 7
    command = start.start_action(file, 2).command
    assert (command["param"], command["plate_idx"], command["md5"]) == ("Metadata/plate_2.gcode", "2", "DEF")


def test_overhang(tmp_path):
    gcode = """; FEATURE: Custom
G1 X-13 Y-5 E1
G1 X0 Y0
; FEATURE: Brim
G1 X-2.5 Y10
G1 X20 Y10 E1
; FEATURE: Outer wall
G1 X170 Y170 Z181
G2 X170 Y180 I0 J5 E1
; FEATURE: Prime tower
G1 X190 Y100
G1 X190 Y90 E1
G1 X500 Y500
"""
    sliced, = slicing.inspect(make_sliced(tmp_path / "a.gcode.3mf", gcode))
    area = model.Plate(0, 0, 180, 180, 180)
    assert slicing.overhang(sliced.extent, area) == {"left": 2.5, "right": 10.0, "top": 1.0}
    assert slicing.overhang(sliced.extent, model.Plate(-5, 0, 256, 256, 256)) == {}
    assert slicing.overhang(None, area) == slicing.overhang(sliced.extent, None) == {}


def test_blocked_corner(tmp_path):
    settings = {"printable_area": ["0x0", "256x0", "256x256", "0x256"], "printable_height": "250",
                "bed_exclude_area": ["0x0", "18x0", "18x28", "0x28"]}
    def blocked(x):
        gcode = f"; FEATURE: Brim\nG1 X100 Y10\nG1 X{x} Y10 E1\n"
        return slicing.inspect(make_sliced(tmp_path / "a.gcode.3mf", gcode, **settings))[0].blocked
    assert blocked(10) and not blocked(20)


def test_inspect_refuses_other_files(tmp_path):
    model.write_3mf(model.read_stl(box(tmp_path / "a.stl", 1, 1, 1)), tmp_path / "a.3mf")
    for file in (tmp_path / "a.stl", tmp_path / "a.3mf"):
        with pytest.raises(slicing.SliceError):
            slicing.inspect(file)


def test_start_command(tmp_path):
    action = start.start_action(make_sliced(tmp_path / "Dose für Tee.gcode.3mf"))
    assert action.command["url"] == "file:///sdcard/Dose_fuer_Tee.gcode.3mf"
    assert action.command["md5"] == "ABC" and action.command["use_ams"] is False
    assert action.states == control.FREE


def test_every_error_text_fits_its_values():
    i18n.set_language("de")
    i18n.t("error.does_not_fit", width=1, depth=1, free_width=1, free_depth=1, percent=1)
    i18n.t("error.too_high", height=1, limit=1, percent=1)
    i18n.t("error.too_many_plates", limit=1)
    i18n.t("error.slicing_failed", details="x")
    i18n.t("error.profile_missing", name="x")


def test_missing_profile(tmp_path):
    job = slicing.Job(tmp_path / "a.stl", PRINTER, "nothing", "PLA")
    with pytest.raises(slicing.SliceError) as error:
        slicing.run(job, make_library(tmp_path / "studio"), tmp_path / "out")
    assert error.value.args == ("error.profile_missing", {"name": "nothing"})


# --- with the real Bambu Studio, if it is installed ---

real = pytest.mark.skipif(not slicing.studio_program().exists() or not Library().names("machine")[1],
                          reason="Bambu Studio is not installed")
PROCESS, FILAMENT = "0.20mm Standard @BBL A1M", "Generic PLA @BBL A1M"


@real
def test_slice_copies_with_changes(tmp_path):
    changes = {"layer_height": "0.28", "sparse_infill_density": "40%", "enable_support": "0"}
    job = slicing.Job(box(tmp_path / "Würfel ä.stl", 10, 10, 5), PRINTER, PROCESS, FILAMENT, changes, 3, 2.0)
    sliced, = slicing.run(job, Library(), tmp_path / "out")
    assert sliced.file.name == "Würfel ä.gcode.3mf" and sliced.size == pytest.approx((20, 20, 10))
    assert (sliced.parts, sliced.missing, sliced.outside) == (3, 0, False)
    assert (sliced.printer, sliced.filament_type) == (PRINTER, "PLA")
    assert sliced.minutes > 5 and sliced.grams > 5 and 30 < sliced.layers < 40
    assert start.start_action(sliced.file).command["md5"]


def job_for(source, count=1, scale=1.0, **changes):
    return slicing.Job(source, PRINTER, PROCESS, FILAMENT, changes, count, scale)


@real
def test_large_and_long_parts(tmp_path):
    sliced, = slicing.run(job_for(box(tmp_path / "a.stl", 179, 20, 2)), Library(), tmp_path / "out")
    assert sliced.layers == 10 and not sliced.turned
    assert not slicing.overhang(sliced.extent, sliced.area)
    sliced, = slicing.run(job_for(box(tmp_path / "a.stl", 200, 10, 2)), Library(), tmp_path / "out")
    assert sliced.turned and not slicing.overhang(sliced.extent, sliced.area)


@real
def test_full_plates(tmp_path):
    source = box(tmp_path / "a.stl", 50, 50, 1)
    assert slicing.room(job_for(source), Library()) == 9
    results = slicing.run(job_for(source, 11), Library(), tmp_path / "out")
    assert [(sliced.plate, sliced.plates, sliced.parts, sliced.missing) for sliced in results] == [(1, 2, 9, 0), (2, 2, 2, 0)]
    assert not any(slicing.overhang(sliced.extent, sliced.area) or sliced.outside for sliced in results)


@real
def test_brim_beyond_the_plate_is_found(tmp_path):
    changes = {"brim_type": "outer_only", "brim_width": "5"}
    with pytest.raises(slicing.SliceError) as error:
        slicing.run(job_for(box(tmp_path / "a.stl", 178, 178, 1), **changes), Library(), tmp_path / "out")
    assert error.value.args[0] == "error.does_not_fit" and error.value.args[1]["percent"] == 95


@real
def test_file_of_a_newer_bambu_studio(tmp_path):
    def sliced(source):
        return slicing.run(job_for(source), Library(), tmp_path / "out")[0]
    model.write_3mf(model.read_stl(box(tmp_path / "a.stl", 10, 10, 5)), tmp_path / "own.3mf")
    result = sliced(tmp_path / "own.3mf")
    assert result.newer is None
    with zipfile.ZipFile(result.file) as own, zipfile.ZipFile(tmp_path / "newer.3mf", "w") as newer:
        for name in own.namelist():      # a complete project, as if a later version had saved it
            if "gcode" not in name:
                newer.writestr(name, re.sub(rb'(BambuStudio-|"version": ")[\d.]+', rb"\g<1>99.01.02.03", own.read(name)))
    result = sliced(tmp_path / "newer.3mf")
    assert result.newer == "99.1.2.3" and result.layers == 25 and not result.missing


@real
def test_slicing_errors_are_explained(tmp_path):
    job = slicing.Job(box(tmp_path / "a.stl", 10, 10, 5), PRINTER, PROCESS, FILAMENT, {"layer_height": "3"})
    with pytest.raises(slicing.SliceError) as error:
        slicing.run(job, Library(), tmp_path / "out")
    assert error.value.args[0] == "error.slicing_failed"
    print(error.value.args[1]["details"])
