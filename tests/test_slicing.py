import pytest

from printaccess import i18n, model, slicing
from printaccess.printer import control, start
from printaccess.profiles import Library
from samples import PRINTER, box, make_library, make_sliced

PLATE = model.Plate(0, 0, 180, 180, 180)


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


def test_grid_is_centred_and_keeps_distance():
    assert model.grid(1, 170, 20, PLATE) == [(90, 90)]
    places = model.grid(4, 20, 20, model.Plate(0, 0, 180, 180, 180, brim=5))
    assert sorted(places) == [(72.5, 72.5), (72.5, 107.5), (107.5, 72.5), (107.5, 107.5)]   # 20 + 2 * 5 + 5
    with pytest.raises(model.ModelError):
        model.grid(100, 50, 50, PLATE)


def test_only_a_certain_brim_makes_a_large_part_too_large():
    machine = {"printable_area": ["0x0", "180x0", "180x180", "0x180"], "printable_height": "180"}
    automatic = model.plate(machine, {"brim_width": "5"})
    assert model.grid(1, 175, 20, automatic) == [(90, 90)]
    with pytest.raises(model.ModelError):
        model.grid(1, 175, 20, model.plate(machine, {"brim_width": "5", "brim_type": "outer_only"}))


def test_place(tmp_path):
    source, target = box(tmp_path / "a.stl", 10, 20, 30), tmp_path / "a.3mf"
    assert model.place(source, target, PLATE, count=3, scale=2) == pytest.approx((20, 40, 60))
    assert model.parts_in_3mf(target) == 3
    with pytest.raises(model.ModelError) as error:
        model.place(source, target, PLATE, scale=10)
    assert error.value.args[0] == "error.too_high"


# --- reading results ---

def test_inspect(tmp_path):
    info = '<metadata key="outside" value="true"/><warning msg="bed_temperature_too_high_than_filament"/>' \
           '<warning msg="something"/>'
    sliced = slicing.inspect(make_sliced(tmp_path / "a.gcode.3mf", info=info), expected_parts=3)
    assert (sliced.minutes, sliced.grams, sliced.layers) == (76, 2.16, 50)
    assert (sliced.printer, sliced.filament_type) == (PRINTER, "PETG")
    assert sliced.outside and sliced.warnings == ("something",) and sliced.missing == 2 and sliced.plates == 1


def test_inspect_refuses_other_files(tmp_path):
    model.place(box(tmp_path / "a.stl", 1, 1, 1), tmp_path / "a.3mf", PLATE)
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
    i18n.t("error.does_not_fit", count=1, width=1, depth=1, free_width=1, free_depth=1)
    i18n.t("error.too_high", height=1, limit=1)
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
    sliced = slicing.run(job, Library(), tmp_path / "out")
    assert sliced.file.name == "Würfel ä.gcode.3mf" and sliced.size == pytest.approx((20, 20, 10))
    assert (sliced.parts, sliced.missing, sliced.outside) == (3, 0, False)
    assert (sliced.printer, sliced.filament_type) == (PRINTER, "PLA")
    assert sliced.minutes > 5 and sliced.grams > 5 and 30 < sliced.layers < 40
    assert start.start_action(sliced.file).command["md5"]


@real
def test_slice_large_part_and_3mf(tmp_path):
    large = box(tmp_path / "large.stl", 172, 20, 2)
    assert slicing.run(slicing.Job(large, PRINTER, PROCESS, FILAMENT), Library(), tmp_path / "out").layers == 10
    model.place(large, tmp_path / "large.3mf", PLATE)
    sliced = slicing.run(slicing.Job(tmp_path / "large.3mf", PRINTER, PROCESS, FILAMENT), Library(), tmp_path / "out")
    assert sliced.layers == 10 and not sliced.missing


@real
def test_slicing_errors_are_explained(tmp_path):
    job = slicing.Job(box(tmp_path / "a.stl", 10, 10, 5), PRINTER, PROCESS, FILAMENT, {"layer_height": "3"})
    with pytest.raises(slicing.SliceError) as error:
        slicing.run(job, Library(), tmp_path / "out")
    assert error.value.args[0] == "error.slicing_failed"
    print(error.value.args[1]["details"])
