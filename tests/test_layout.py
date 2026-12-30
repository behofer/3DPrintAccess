import re
import zipfile

import numpy as np
import pytest

from printaccess import layout, model
from samples import box

SMALL = {"printable_area": ["0x0", "180x0", "180x180", "0x180"], "printable_height": "180"}
CORNER = {"printable_area": ["0x0", "256x0", "256x256", "0x256"], "printable_height": "250",
          "bed_exclude_area": ["0x0", "18x0", "18x28", "0x28"]}
PLATE = model.plate(SMALL, {"brim_type": "no_brim"})


def project(file, parts, plates=None, extra=""):
    """3MF as Bambu Studio writes it. parts: [(width, depth, height, x, y)], plates: [[number of the part]]"""
    objects, items = "", ""
    for number, (width, depth, height, x, y) in enumerate(parts, 1):
        source = box(file.with_suffix(".stl"), width, depth, height)
        model.write_3mf(model.read_stl(source), file)
        with zipfile.ZipFile(file) as archive:
            text = archive.read(model.MAIN).decode()
        objects += re.search(r"<object.*</object>", text, re.S)[0].replace('id="1"', f'id="{number}"', 1)
        items += f'<item objectid="{number}" p:UUID="u" transform="1 0 0 0 1 0 0 0 1 {x} {y} 0" printable="1"/>'
    listed = "".join('<plate>' + "".join(
        f'<model_instance><metadata key="object_id" value="{number}"/><metadata key="instance_id" value="0"/>'
        '</model_instance>' for number in plate) + "</plate>" for plate in plates or ())
    with zipfile.ZipFile(file, "w") as archive:
        archive.writestr(model.MAIN, '<model unit="millimeter" xmlns="http://schemas.microsoft.com/3dmanufacturing/'
                         'core/2015/02" xmlns:p="http://schemas.microsoft.com/3dmanufacturing/production/2015/06">'
                         f"<resources>{objects}</resources><build>{items}</build></model>")
        archive.writestr(model.SETTINGS, f"<config>{extra}{listed}</config>")
        archive.writestr("Metadata/project_settings.config", '{"printable_area": ["0x0"], "x": "y"}')
    return file


def middles(chosen):
    """Centres of all parts, plate by plate."""
    result = []
    for _number, places in chosen.plates:
        result.append([])
        for place in places:
            x0, y0, x1, y1 = place.part.bounds(place.angle)
            result[-1].append((round((x0 + x1) / 2 + place.x, 2), round((y0 + y1) / 2 + place.y, 2)))
    return result


def check(chosen, area):
    """Nothing beyond the plate, nothing on top of each other, nothing in a blocked corner."""
    for _number, places in chosen.plates:
        boxes = []
        for place in places:
            x0, y0, x1, y1 = np.array(place.part.bounds(place.angle)) + [place.x, place.y, place.x, place.y]
            assert x0 >= area.x0 - 1e-6 and y0 >= area.y0 - 1e-6 and x1 <= area.x1 + 1e-6 and y1 <= area.y1 + 1e-6
            for a0, b0, a1, b1 in [*boxes, *area.excluded]:
                assert x1 <= a0 + 1e-6 or x0 >= a1 - 1e-6 or y1 <= b0 + 1e-6 or y0 >= b1 - 1e-6
            boxes.append((x0, y0, x1, y1))


def test_arrangement_of_the_file_is_kept(tmp_path):
    """The coffee clip: made for a larger plate, the whole arrangement only has to move to the middle."""
    file = project(tmp_path / "a.3mf", [(43, 43, 28, 96.9, 147.6), (43, 43, 13, 178, 144.7), (60, 60, 55, 132.5, 95.1)],
                   [[1, 2, 3]])
    source = layout.load(file)
    chosen = layout.plan(source, PLATE)
    (first, second, third), = middles(chosen)
    assert second[0] - first[0] == pytest.approx(81.1) and third[1] - first[1] == pytest.approx(-52.5)
    assert not chosen.turned and not chosen.rearranged      # the round parts reach into the boxes of each other
    assert first[0] - 21.5 >= 0 and second[0] + 21.5 <= 180 and third[1] - 30 >= 0
    assert layout.capacity(source, PLATE) == 1
    assert [number for number, _places in layout.plan(source, PLATE, 3).plates] == [1, 1, 1]


def test_arrangement_that_does_not_fit_is_packed_anew(tmp_path):
    file = project(tmp_path / "a.3mf", [(80, 80, 5, 0, 0), (80, 80, 5, 300, 0), (80, 80, 5, 600, 0), (20, 20, 5, 900, 0),
                                        (190, 10, 5, 0, 500)])
    chosen = layout.plan(layout.load(file), PLATE)
    assert chosen.rearranged and chosen.turned
    assert sorted(len(places) for _number, places in chosen.plates) == [1, 4]
    check(chosen, PLATE)


def test_plates_of_the_file(tmp_path):
    file = project(tmp_path / "a.3mf", [(20, 20, 5, 90, 90), (30, 30, 5, 300, 90), (10, 10, 5, 0, -500), (9, 9, 9, 340, 90)],
                   [[1], [2, 4]])
    source = layout.load(file)
    assert source.plates == ((0,), (1, 3)) and source.beside == 1
    chosen = layout.plan(source, PLATE)
    assert [(number, len(places)) for number, places in chosen.plates] == [(1, 1), (2, 2)]


@pytest.mark.parametrize("size, count, plates", [((50, 50), 9, 1), ((50, 50), 10, 2), ((10, 10), 121, 1),
                                                 ((170, 20), 7, 1), ((20, 170), 8, 2), ((175, 175), 2, 2)])
def test_copies(tmp_path, size, count, plates):
    source = layout.load(box(tmp_path / "a.stl", *size, 5))
    chosen = layout.plan(source, PLATE, count)
    assert len(chosen.plates) == plates and sum(len(places) for _number, places in chosen.plates) == count
    check(chosen, PLATE)
    room = layout.capacity(source, PLATE)
    assert room == (9 if size[0] == 50 else 121 if size[0] == 10 else 1 if size[0] == 175 else 7)


def test_blocked_corner_stays_free(tmp_path):
    area = model.plate(CORNER, {"brim_type": "no_brim"})
    source = layout.load(box(tmp_path / "a.stl", 20, 20, 5))
    room = layout.capacity(source, area)
    assert room == 99          # 10 x 10 without the corner
    for count in (1, 2, room, room + 1):
        check(layout.plan(source, area, count), area)


def test_brim_needs_space(tmp_path):
    source = layout.load(box(tmp_path / "a.stl", 50, 50, 5))
    assert layout.capacity(source, model.plate(SMALL, {"brim_type": "outer_only", "brim_width": "5"})) == 4
    assert layout.capacity(source, model.plate(SMALL, {"brim_type": "auto_brim", "brim_width": "5"})) == 9
    by_object = {"brim_type": "no_brim", "print_sequence": "by object"}
    assert layout.capacity(source, model.plate({**SMALL, "extruder_clearance_max_radius": "73"}, by_object)) == 1


@pytest.mark.parametrize("size, scale, key, percent", [((200, 200, 5), 1, "error.does_not_fit", 90),
                                                       ((10, 10, 200), 1, "error.too_high", 90),
                                                       ((100, 100, 5), 2, "error.does_not_fit", 90)])
def test_too_large(tmp_path, size, scale, key, percent):
    source = layout.load(box(tmp_path / "a.stl", *size), scale)
    for ask in (lambda: layout.plan(source, PLATE), lambda: layout.capacity(source, PLATE)):
        with pytest.raises(model.ModelError) as error:
            ask()
        assert error.value.args[0] == key and error.value.args[1]["percent"] == percent


def test_too_many_plates(tmp_path):
    with pytest.raises(model.ModelError) as error:
        layout.plan(layout.load(box(tmp_path / "a.stl", 170, 170, 5)), PLATE, layout.MAX_PLATES + 1)
    assert error.value.args[0] == "error.too_many_plates"


def test_modifiers_need_no_space(tmp_path):
    parts = '<object id="3"><part id="1" subtype="normal_part"/><part id="2" subtype="support_blocker"/></object>'
    file = project(tmp_path / "a.3mf", [(10, 10, 5, 0, 0), (100, 100, 50, 0, 0)], extra=parts)
    with zipfile.ZipFile(file) as archive:
        files = {name: archive.read(name).decode() for name in archive.namelist()}
    files[model.MAIN] = re.sub(r"</resources>.*", '<object id="3"><components><component objectid="1"/>'
                               '<component objectid="2"/></components></object></resources><build><item objectid="3"/>'
                               "</build></model>", files[model.MAIN], flags=re.S)
    with zipfile.ZipFile(file, "w") as archive:
        for name, text in files.items():
            archive.writestr(name, text)
    part, = layout.load(file).parts
    assert part.bounds() == pytest.approx((-5, -5, 5, 5)) and part.top == 5


def test_written_file(tmp_path):
    """What was planned is what gets written: read it again."""
    extra = ('<object id="1"><metadata key="extruder" value="1"/><part id="7" subtype="normal_part">'
             '<metadata key="extruder" value="2"/></part></object>')
    file = project(tmp_path / "a.3mf", [(100, 20, 5, 90, 90), (30, 30, 8, 90, 140)], [[1, 2]], extra)
    source = layout.load(file, 1.5)
    chosen = layout.plan(source, PLATE, 3)
    assert layout.write(file, tmp_path / "b.3mf", source, chosen, SMALL, 1.5) is True       # had two colours
    again = layout.load(tmp_path / "b.3mf")
    assert [len(plate) for plate in again.plates] == [len(places) for _number, places in chosen.plates]
    assert again.beside == 0
    for index, (plate, places) in enumerate(zip(again.plates, (places for _number, places in chosen.plates))):
        origin = layout._origin(index, len(chosen.plates), PLATE)
        for position, place in zip(plate, places):
            planned = np.array(place.part.bounds(place.angle)) + [place.x, place.y] * 2 + [*origin] * 2
            assert again.parts[position].bounds() == pytest.approx(planned, abs=1e-3)
            assert again.parts[position].top == pytest.approx(place.part.top)
    with zipfile.ZipFile(tmp_path / "b.3mf") as archive:
        assert b'key="extruder" value="2"' not in archive.read(model.SETTINGS)
        assert b"180x180" in archive.read("Metadata/project_settings.config")


def test_turned_part_is_written_turned(tmp_path):
    source = layout.load(box(tmp_path / "a.stl", 200, 10, 5))
    chosen = layout.plan(source, PLATE)
    model.write_3mf(model.read_stl(tmp_path / "a.stl"), tmp_path / "a.3mf")
    layout.write(tmp_path / "a.3mf", tmp_path / "b.3mf", source, chosen, SMALL)
    x0, y0, x1, y1 = layout.load(tmp_path / "b.3mf").parts[0].bounds()
    assert chosen.turned and 0 <= x0 < x1 <= 180 and 0 <= y0 < y1 <= 180


def test_pauses_follow_their_plate():
    text = ('<?xml version="1.0"?>\n<custom_gcodes_per_layer>\n<plate>\n<plate_info id="1"/>\n'
            '<layer top_z="2" type="1" extruder="1" color="" extra="" gcode="M400 U1"/>\n'
            '<layer top_z="3" type="2" extruder="2" color="#FF0000" extra="" gcode="tool_change"/>\n</plate>\n'
            '<plate>\n<plate_info id="2"/>\n</plate>\n</custom_gcodes_per_layer>\n')
    result = layout._pauses(text.encode(), ((1, ()), (1, ()), (2, ())), 1.5)
    assert re.findall(r'plate_info id="(\d)"', result) == ["1", "2", "3"]
    assert result.count('top_z="3.0000" type="1"') == 2 and "tool_change" not in result
    assert result.count("</custom_gcodes_per_layer>") == 1


def test_two_nozzles_share_the_plate():
    area = model.plate({"printable_area": ["0x0", "350x0", "350x320", "0x320"], "printable_height": "325",
                        "extruder_printable_area": ["0x0,325x0,325x320,0x320", "25x0,350x0,350x320,25x320"]}, {})
    assert (area.x0, area.x1, area.y1) == (25, 325, 320)
