"""All process and filament settings that a slicing job can change: group, type, unit, default. No windows.

One line per setting: key|type and unit|default. The default is only needed for settings that the profiles of
Bambu Studio leave out. The labels are our own and are in locales/*.json.
"""
import re
from dataclasses import dataclass
from functools import lru_cache

from .i18n import has, t

PATTERNS = {
    "@pattern": ("concentric", "zig-zag", "grid", "line", "cubic", "triangles", "tri-hexagon", "gyroid", "honeycomb",
                 "adaptivecubic", "alignedrectilinear", "3dhoneycomb", "hilbertcurve", "archimedeanchords",
                 "octagramspiral", "supportcubic", "lightning", "crosshatch", "zigzag", "crosszag", "lockedzag"),
    "@surface": ("concentric", "zig-zag", "monotonic", "monotonicline", "alignedrectilinear", "hilbertcurve",
                 "archimedeanchords", "octagramspiral"),
}
NUMBERS = ("num", "snum", "int", "sint", "pct", "numpct")     # s: may be negative, numpct: number or percent

_TABLE = """
# process quality
layer_height|num mm
initial_layer_print_height|num mm
adaptive_layer_height|bool
line_width|num mm
initial_layer_line_width|num mm
outer_wall_line_width|num mm
inner_wall_line_width|num mm
top_surface_line_width|num mm
sparse_infill_line_width|num mm
internal_solid_infill_line_width|num mm
support_line_width|num mm
resolution|num mm
enable_arc_fitting|bool
elefant_foot_compensation|num mm
xy_contour_compensation|snum mm
xy_hole_compensation|snum mm
enable_circle_compensation|bool
circle_compensation_manual_offset|snum mm
precise_outer_wall|bool|0
precise_z_height|bool|0
slice_closing_radius|num mm|0.049
slicing_mode|regular,even_odd,close_holes|regular
# process seam
seam_position|nearest,aligned,back,random
seam_placement_away_from_overhangs|bool
seam_gap|numpct mm|15%
override_filament_scarf_seam_setting|bool
seam_slope_type|none,external,all
seam_slope_conditional|bool|1
scarf_angle_threshold|int °
seam_slope_start_height|numpct mm
seam_slope_gap|numpct mm
seam_slope_min_length|num mm
seam_slope_steps|int|10
seam_slope_entire_loop|bool|0
seam_slope_inner_walls|bool|1
apply_scarf_seam_on_circles|bool|1
role_base_wipe_speed|bool|1
wipe_speed|numpct mm/s|80%
# process walls
wall_loops|int
wall_generator|classic,arachne
wall_sequence|inner wall/outer wall,outer wall/inner wall,inner-outer-inner wall|inner wall/outer wall
is_infill_first|bool|0
detect_thin_wall|bool
detect_overhang_wall|bool
only_one_wall_top|bool
top_one_wall_type|not apply,all top,topmost|all top
top_area_threshold|pct|200%
only_one_wall_first_layer|bool|0
print_flow_ratio|num|1
initial_layer_flow_ratio|num|1
wall_transition_length|pct|100%
wall_transition_filter_deviation|pct|25%
wall_transition_angle|num °|10
wall_distribution_count|int|1
min_feature_size|pct|25%
min_bead_width|pct|85%
reduce_crossing_wall|bool
avoid_crossing_wall_includes_support|bool
max_travel_detour_distance|numpct mm
z_direction_outwall_speed_continuous|bool
embedding_wall_into_infill|bool
interface_shells|bool
fuzzy_skin|none,external,all,allwalls,disabled_fuzzy|none
fuzzy_skin_thickness|num mm|0.3
fuzzy_skin_point_distance|num mm|0.8
# process infill
sparse_infill_density|pct
sparse_infill_pattern|@pattern
fill_multiline|int
infill_direction|num °
infill_rotate_step|num °
infill_shift_step|num mm
symmetric_infill_y_axis|bool
sparse_infill_lattice_angle_1|snum °
sparse_infill_lattice_angle_2|snum °
infill_wall_overlap|pct
sparse_infill_anchor|numpct mm|400%
sparse_infill_anchor_max|numpct mm|20
minimum_sparse_infill_area|num mm²
infill_combination|bool
filter_out_gap_fill|num mm|0
skin_infill_density|pct
skeleton_infill_density|pct
skin_infill_depth|num mm
infill_lock_depth|num mm
skin_infill_line_width|num mm
skeleton_infill_line_width|num mm
locked_skin_infill_pattern|@pattern
locked_skeleton_infill_pattern|@pattern
# process surfaces
top_shell_layers|int
top_shell_thickness|num mm
bottom_shell_layers|int
bottom_shell_thickness|num mm
top_surface_pattern|@surface
bottom_surface_pattern|@surface
internal_solid_infill_pattern|@surface|zig-zag
top_surface_density|pct
bottom_surface_density|pct
top_solid_infill_flow_ratio|num|1
top_color_penetration_layers|int
bottom_color_penetration_layers|int
infill_instead_top_bottom_surfaces|bool
ensure_vertical_shell_thickness|disabled,partial,enabled|enabled
detect_narrow_internal_solid_infill|bool|1
detect_floating_vertical_shell|bool
ironing_type|no ironing,top,topmost,solid
ironing_pattern|concentric,zig-zag|zig-zag
ironing_speed|num mm/s
ironing_flow|pct
ironing_spacing|num mm
ironing_inset|num mm
ironing_direction|num °|45
# process bridges
bridge_flow|num
bridge_angle|num °|0
thick_bridges|bool|0
bridge_no_support|bool
max_bridge_length|num mm
internal_bridge_support_thickness|num mm
# process speed
initial_layer_speed|num mm/s
initial_layer_infill_speed|num mm/s
outer_wall_speed|num mm/s
inner_wall_speed|num mm/s
sparse_infill_speed|num mm/s
internal_solid_infill_speed|num mm/s
vertical_shell_speed|numpct mm/s
top_surface_speed|num mm/s
gap_infill_speed|num mm/s
bridge_speed|num mm/s
support_speed|num mm/s
support_interface_speed|num mm/s
travel_speed|num mm/s
travel_speed_z|num mm/s
small_perimeter_speed|numpct mm/s
small_perimeter_threshold|num mm
enable_overhang_speed|bool
overhang_1_4_speed|num mm/s
overhang_2_4_speed|num mm/s
overhang_3_4_speed|num mm/s
overhang_4_4_speed|num mm/s
overhang_totally_speed|num mm/s
smooth_speed_discontinuity_area|bool|1
smooth_coefficient|num
layer_time_smoothing|bool
layer_time_smoothing_threshold|num s
enable_height_slowdown|bool
slowdown_start_height|num mm
slowdown_start_speed|num mm/s
slowdown_start_acc|num mm/s²
slowdown_end_height|num mm
slowdown_end_speed|num mm/s
slowdown_end_acc|num mm/s²
# process acceleration
default_acceleration|num mm/s²
initial_layer_acceleration|num mm/s²
outer_wall_acceleration|num mm/s²
inner_wall_acceleration|num mm/s²
top_surface_acceleration|num mm/s²
sparse_infill_acceleration|numpct mm/s²
travel_acceleration|num mm/s²
initial_layer_travel_acceleration|num mm/s²
accel_to_decel_enable|bool|0
accel_to_decel_factor|pct|50%
default_jerk|num mm/s|0
outer_wall_jerk|num mm/s|9
inner_wall_jerk|num mm/s|9
infill_jerk|num mm/s|9
top_surface_jerk|num mm/s|9
initial_layer_jerk|num mm/s|9
travel_jerk|num mm/s|9
# process support
enable_support|bool
support_type|normal(auto),tree(auto),normal(manual),tree(manual)
support_style|default,grid,snug,tree_slim,tree_strong,tree_hybrid,tree_organic
support_threshold_angle|int °
support_on_build_plate_only|bool
support_critical_regions_only|bool|0
support_remove_small_overhang|bool|1
enforce_support_layers|int|0
support_top_z_distance|num mm
support_bottom_z_distance|num mm
support_object_xy_distance|num mm
support_object_first_layer_gap|num mm|0.2
top_z_overrides_xy_distance|bool|0
support_expansion|snum mm
support_base_pattern|default,rectilinear,rectilinear-grid,honeycomb,lightning,hollow
support_base_pattern_spacing|num mm
support_angle|num °|0
support_interface_top_layers|int
support_interface_bottom_layers|sint
support_interface_pattern|auto,rectilinear,concentric,rectilinear_interlaced,grid
support_interface_spacing|num mm
support_bottom_interface_spacing|num mm|0.5
support_interface_loop_pattern|bool
independent_support_layer_height|bool|1
tree_support_branch_distance|num mm|5
tree_support_branch_diameter|num mm
tree_support_branch_angle|num °
tree_support_branch_diameter_angle|num °|5
tree_support_wall_count|sint
enable_support_ironing|bool
support_ironing_pattern|concentric,zig-zag
support_ironing_speed|num mm/s
support_ironing_flow|pct
support_ironing_spacing|num mm
support_ironing_inset|num mm
support_ironing_direction|num °
# process adhesion
brim_type|auto_brim,brim_ears,outer_only,inner_only,outer_and_inner,no_brim|auto_brim
brim_width|num mm
brim_object_gap|num mm
skirt_loops|int
skirt_distance|num mm
skirt_height|int
draft_shield|disabled,enabled
raft_layers|int
raft_contact_distance|num mm|0.1
raft_expansion|num mm|1.5
raft_first_layer_density|pct|90%
raft_first_layer_expansion|snum mm|-1
# process multi
enable_prime_tower|bool
prime_tower_width|num mm
prime_tower_brim_width|snum mm
prime_tower_infill_gap|pct|150%
prime_tower_max_speed|num mm/s
prime_tower_lift_speed|num mm/s
prime_tower_lift_height|snum mm
prime_tower_enable_framework|bool
prime_tower_flat_ironing|bool
prime_tower_rib_wall|bool|1
prime_tower_rib_width|num mm|8
prime_tower_extra_rib_length|snum mm|0
prime_tower_fillet_wall|bool|1
prime_tower_skip_points|bool|1
wipe_tower_no_sparse_layers|bool
flush_into_infill|bool|0
flush_into_objects|bool|0
flush_into_support|bool|1
wall_filament|int
sparse_infill_filament|int
solid_infill_filament|int
support_filament|int
support_interface_filament|int
support_interface_not_for_body|bool|1
interlocking_beam|bool|0
interlocking_beam_width|num mm|0.8
interlocking_beam_layer_count|int|2
interlocking_depth|int|2
interlocking_boundary_avoidance|int|2
interlocking_orientation|num °|22.5
mmu_segmented_region_max_width|num mm|0
mmu_segmented_region_interlocking_depth|num mm|0
ooze_prevention|bool|0
standby_temperature_delta|sint °C
# process other
print_sequence|by layer,by object
spiral_mode|bool
spiral_mode_smooth|bool|0
spiral_mode_max_xy_smoothing|numpct mm|200%
timelapse_type|0,1|0
reduce_infill_retraction|bool
exclude_object|bool|1
enable_wrapping_detection|bool
gcode_add_line_number|bool|0
filename_format|text
process_notes|text
# filament temperature
nozzle_temperature|int °C
nozzle_temperature_initial_layer|int °C
nozzle_temperature_range_low|int °C
nozzle_temperature_range_high|int °C
textured_plate_temp|int °C
textured_plate_temp_initial_layer|int °C
hot_plate_temp|int °C
hot_plate_temp_initial_layer|int °C
cool_plate_temp|int °C
cool_plate_temp_initial_layer|int °C
supertack_plate_temp|int °C
supertack_plate_temp_initial_layer|int °C
eng_plate_temp|int °C
eng_plate_temp_initial_layer|int °C
chamber_temperatures|int °C
temperature_vitrification|int °C
# filament flow
filament_flow_ratio|num
filament_max_volumetric_speed|num mm³/s
filament_adaptive_volumetric_speed|bool
volumetric_speed_coefficients|text
enable_pressure_advance|bool|0
pressure_advance|num|0.02
filament_diameter|num mm
filament_shrink|pct
filament_velocity_adaptation_factor|num
filament_scarf_seam_type|none,external,all
filament_scarf_height|numpct mm
filament_scarf_gap|numpct mm
filament_scarf_length|num mm
# filament cooling
fan_min_speed|int %
fan_max_speed|int %
fan_cooling_layer_time|int s
slow_down_for_layer_cooling|bool
slow_down_layer_time|int s
slow_down_min_speed|num mm/s
no_slow_down_for_cooling_on_outwalls|bool
close_fan_the_first_x_layers|int
first_x_layer_fan_speed|num %
first_x_layer_part_fan_speed|num %
full_fan_speed_layer|int
reduce_fan_stop_start_freq|bool
enable_overhang_bridge_fan|bool|1
overhang_fan_speed|int %
overhang_fan_threshold|0%,10%,25%,50%,75%,95%
overhang_threshold_participating_cooling|0%,10%,25%,50%,75%,95%|95%
pre_start_fan_time|num s
additional_cooling_fan_speed|int %
additional_fan_full_speed_layer|int
close_additional_fan_first_x_layers|int
ironing_fan_speed|sint %
cooling_slowdown_logic|text
cooling_perimeter_transition_distance|num mm
activate_air_filtration|bool
during_print_exhaust_fan_speed|int %
complete_print_exhaust_fan_speed|int %
# filament speed
filament_bridge_speed|num mm/s
override_process_overhang_speed|bool
filament_enable_overhang_speed|bool
filament_overhang_1_4_speed|num mm/s
filament_overhang_2_4_speed|num mm/s
filament_overhang_3_4_speed|num mm/s
filament_overhang_4_4_speed|num mm/s
filament_overhang_totally_speed|num mm/s
# filament retraction
filament_retraction_length|num? mm
filament_retraction_speed|num? mm/s
filament_deretraction_speed|num? mm/s
filament_retract_restart_extra|snum? mm
filament_retraction_minimum_travel|num? mm
filament_retract_when_changing_layer|bool?
filament_retract_before_wipe|numpct? mm
filament_wipe|bool?
filament_wipe_distance|num? mm
filament_z_hop|num? mm
filament_z_hop_types|Auto Lift,Normal Lift,Slope Lift,Spiral Lift,nil
filament_long_retractions_when_cut|bool?
filament_retraction_distances_when_cut|num? mm
filament_long_retractions_when_ec|bool?
filament_retraction_distances_when_ec|num? mm
long_retractions_when_ec|bool
retraction_distances_when_ec|num mm
filament_retract_length_nc|num mm
# filament multi
filament_change_length|num mm
filament_change_length_nc|num mm
filament_prime_volume|num mm³
filament_prime_volume_nc|num mm³
filament_minimal_purge_on_wipe_tower|num mm³
filament_flush_temp|int °C
filament_flush_temp_fast|int °C
filament_flush_volumetric_speed|num mm³/s
filament_ramming_volumetric_speed|snum mm³/s
filament_ramming_volumetric_speed_nc|snum mm³/s
filament_ramming_travel_time|num s
filament_ramming_travel_time_nc|num s
filament_pre_cooling_temperature|int °C
filament_pre_cooling_temperature_nc|int °C
filament_preheat_temperature_delta|sint °C
filament_cooling_before_tower|num °C
filament_tower_interface_pre_extrusion_dist|num mm
filament_tower_interface_pre_extrusion_length|num mm
filament_tower_ironing_area|num mm²
filament_tower_interface_purge_volume|num mm
filament_tower_interface_print_temp|sint °C
# filament holes
circle_compensation_speed|num mm/s
diameter_limit|num mm
counter_coef_1|snum
counter_coef_2|snum
counter_coef_3|snum
counter_limit_min|snum mm
counter_limit_max|snum mm
hole_coef_1|snum
hole_coef_2|snum
hole_coef_3|snum
hole_limit_min|snum mm
hole_limit_max|snum mm
# filament material
filament_density|num g/cm³
filament_cost|num
filament_soluble|bool
filament_is_support|bool
required_nozzle_HRC|int
filament_adhesiveness_category|int
impact_strength_z|num
filament_notes|text
filament_start_gcode|code
filament_end_gcode|code
"""

# These belong to the profile itself and are nothing to adjust.
IDENTITY = {
    "name", "type", "from", "version", "inherits", "include", "instantiation", "description", "setting_id",
    "filament_id", "compatible_printers", "compatible_printers_condition", "compatible_prints",
    "compatible_prints_condition", "print_settings_id", "filament_settings_id", "print_extruder_id",
    "print_extruder_variant", "filament_extruder_id", "filament_extruder_variant", "filament_extruder_compatibility",
    "filament_type", "filament_vendor", "filament_metal_stickiness", "filament_printable",
    "filament_support_printable", "default_filament_colour", "wall_infill_order",
}
_IDENTITY_PREFIX = "filament_dev_"      # drying in the AMS, not used for slicing
_IN_BOTH = {"first_x_layer_fan_speed", "pre_start_fan_time"}    # process profiles have them, the filament decides
RANGE = ("nozzle_temperature_range_low", "nozzle_temperature_range_high")
NOZZLE = ("nozzle_temperature", "nozzle_temperature_initial_layer")


class ValueProblem(Exception):
    """args: key of the text, values for the text"""


@dataclass(frozen=True)
class Option:
    kind: str              # process or filament
    key: str
    group: str
    type: str              # bool, choice, text, code or one of NUMBERS
    unit: str = ""
    choices: tuple = ()
    default: str | None = None
    nullable: bool = False     # "nil" takes the value of the printer profile

    @property
    def label(self):
        name = f"option.{self.kind}.{self.key}"
        return t(name) if has(name) else self.key.replace("_", " ").capitalize()

    def choice_label(self, value):
        for name in (f"choice.{self.key}.{value}", f"choice.{value}"):
            if has(name):
                return t(name)
        return value


def _parse_line(kind, group, line):
    key, spec, default = (line.split("|") + [None])[:3]
    if spec in PATTERNS:
        return Option(kind, key, group, "choice", "", PATTERNS[spec], default)
    if "," in spec:
        return Option(kind, key, group, "choice", "", tuple(spec.split(",")), default)
    type_, _, unit = spec.partition(" ")
    nullable = type_.endswith("?")
    type_ = type_.rstrip("?")
    choices = ("1", "0") + (("nil",) if nullable else ()) if type_ == "bool" else ()
    return Option(kind, key, group, type_, unit, choices, default, nullable)


@lru_cache(maxsize=None)
def catalogue():
    """{(kind, key): Option} in a useful order"""
    result, kind, group = {}, "", ""
    for line in _TABLE.strip().splitlines():
        if line.startswith("# "):
            kind, group = line[2:].split()
        else:
            option = _parse_line(kind, group, line)
            result[kind, option.key] = option
    return result


def available(kind, profile):
    """[(Option, value of the profile)]: known settings first, then the ones that only the profile knows."""
    result = []
    for (its_kind, key), option in catalogue().items():
        if its_kind == kind and (key in profile or option.default is not None):
            default = [option.default] if kind == "filament" else option.default
            result.append((option, profile.get(key, default)))
    for key in sorted(profile):
        if ((kind, key) not in catalogue() and key not in IDENTITY and not key.startswith(_IDENTITY_PREFIX)
                and not (kind == "process" and key in _IN_BOTH)):
            result.append((Option(kind, key, "other", "text"), profile[key]))
    return result


def label(kind, key):
    return catalogue().get((kind, key), Option(kind, key, "other", "text")).label


def as_text(value):
    """Several values (one per nozzle) become one text, equal ones are shown once."""
    if isinstance(value, list):
        parts = [str(part) for part in value]
        return parts[0] if parts and len(set(parts)) == 1 else "; ".join(parts)
    return "" if value is None else str(value)


def shown(option, value):
    """The value as the user hears it."""
    text = as_text(value)
    if option.type in ("choice", "bool"):
        return "; ".join(option.choice_label(part) for part in text.split("; "))
    if text == "nil":
        return t("choice.nil")
    if not text:
        return t("advanced.empty")
    if option.type == "code":
        return text.strip().splitlines()[0] if text.strip() else t("advanced.empty")
    if option.unit and not text.endswith("%"):
        return f"{text} {option.unit}"
    return text


def _check_number(option, text):
    text = text.strip().replace(",", ".")
    if option.nullable and text in ("", "nil"):
        return "nil"
    if option.type == "pct" or option.type == "numpct" or option.unit == "%":
        percent = text.endswith("%")
        text = text.rstrip("% ")
    else:
        percent = False
    if not re.fullmatch(r"[+-]?(\d+(\.\d*)?|\.\d+)", text):
        raise ValueProblem("advanced.not_a_number", {})
    if "int" in option.type and float(text) != int(float(text)):
        raise ValueProblem("advanced.not_whole", {})
    if float(text) < 0 and not option.type.startswith("s"):
        raise ValueProblem("advanced.negative", {})
    number = f"{float(text):.10g}"
    return number + "%" if option.type == "pct" or (percent and option.type == "numpct") else number


def parse(option, text, old):
    """New value in the shape of the old one. Several values are separated by semicolons."""
    if option.type in NUMBERS:
        parts = [_check_number(option, part) for part in text.split(";")]
    elif option.type in ("text", "code"):
        parts = [text]
        if isinstance(old, list) and len(old) > 1 and text.count(";") == len(old) - 1 and option.type == "text":
            parts = [part.strip() for part in text.split(";")]
    else:
        parts = text.split("; ")
    if not isinstance(old, list):
        if len(parts) > 1:
            raise ValueProblem("advanced.one_value", {})
        return parts[0]
    count = max(1, len(old))
    if len(parts) == 1:
        return parts * count
    if len(parts) != count:
        raise ValueProblem("advanced.count", {"count": count})
    return parts


def same(first, second):
    """Equal for Bambu Studio? It writes 0.20 as 0.2 and turns single values into lists."""
    def normal(value):
        parts = value if isinstance(value, list) else [value]
        result = []
        for part in map(str, parts):
            try:
                result.append(f"{float(part.rstrip('%')):.6g}" + ("%" if part.endswith("%") else ""))
            except ValueError:
                result.append(part.strip())
        return result if len(set(result)) != 1 else result[:1]
    return normal(first) == normal(second)


def temperature_warnings(profile, changes):
    """[(temperature, low, high)] for changed nozzle temperatures outside the range of the filament."""
    result = []
    merged = {**profile, **changes}
    try:
        # A widened range must not silence the warning, so the range comes from the profile.
        low, high = (float(as_text(profile[key]).split(";")[0]) for key in RANGE)
        for key in NOZZLE:
            if key in changes:
                values = merged[key] if isinstance(merged[key], list) else [merged[key]]
                result += [(int(float(value)), int(low), int(high)) for value in values
                           if not low <= float(value) <= high]
    except (KeyError, ValueError):
        pass
    return sorted(set(result))
