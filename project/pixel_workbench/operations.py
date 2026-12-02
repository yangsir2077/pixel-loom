"""Single source for operation validation, MCP argument types and discoverable help."""
from __future__ import annotations

from copy import deepcopy
from functools import lru_cache
from typing import Annotated, Any, Literal, Union

from jsonschema import Draft202012Validator
from pydantic import ConfigDict, Field, StrictBool, StrictFloat, StrictInt, StrictStr
from typing_extensions import Required, TypedDict

from .pixel_art import PALETTES


def number(low=None, high=None, description=None, float_ok=False):
    result = {"type": "number" if float_ok else "integer"}
    if low is not None:
        result["minimum"] = low
    if high is not None:
        result["maximum"] = high
    if description:
        result["description"] = description
    return result


def string(description="", max_length=120):
    return {"type": "string", "minLength": 1, "maxLength": max_length, "description": description}


def array(items, low=0, high=1024):
    return {"type": "array", "items": items, "minItems": low, "maxItems": high}


BOOL = {"type": "boolean"}
COORD = number(-4096, 4096)
FRAME = number(0, 255)
POINT = array(COORD, 2, 2)
RECT = array(number(0, 512), 4, 4)
COLOR = {
    "anyOf": [
        number(0, 255),
        {"type": "string", "pattern": "^#[0-9a-fA-F]{6}([0-9a-fA-F]{2})?$"},
        array(number(0, 255), 3, 4),
    ],
    "description": "Palette index, #RRGGBB/#RRGGBBAA, or [r,g,b,a]. Alpha 0 is transparent.",
}
PIXEL_ENTRY = {
    "type": "array",
    "prefixItems": [COORD, COORD, COLOR],
    "items": False,
    "minItems": 3,
    "maxItems": 3,
    "description": "[x, y, color] pixel entry.",
}
CLIP = {"anyOf": [string("Named region"), RECT]}
TARGET = {
    "layer": string("Stable layer id or unique layer name; defaults to active layer."),
    "frame": FRAME,
    "clip": CLIP,
}
PAINT_OPS = frozenset((
    "pixel", "pixels", "stroke", "line", "rect", "ellipse", "polygon", "bezier",
    "fill", "clear", "replace", "outline", "dither", "stamp", "gradient",
    "auto_shade", "rim_light", "cleanup",
))
SYMMETRY_OPS = frozenset((
    "pixel", "pixels", "stroke", "line", "rect", "ellipse", "polygon", "bezier", "stamp",
))
SPECS = {}


def op(name, category, description, required=(), props=None, example=None, drawing=False):
    properties = {"op": {"const": name, "type": "string"}}
    if drawing:
        properties.update(deepcopy(TARGET))
        if name in PAINT_OPS:
            properties["clip_layer"] = string(
                "Layer id/name whose nontransparent pixels in the target frame allow painting. Intersects clip or selection."
            )
        if name in SYMMETRY_OPS:
            properties["symmetry"] = {"enum": ["off", "x", "y", "xy"]}
            properties["axis_x"] = COORD
            properties["axis_y"] = COORD
    properties.update(props or {})
    SPECS[name] = {
        "category": category,
        "description": description,
        "schema": {
            "type": "object",
            "additionalProperties": False,
            "properties": properties,
            "required": ["op", *required],
        },
        "example": example or {"op": name},
    }


op("pixel", "drawing", "Set one exact RGBA pixel.", ("x", "y"),
   {"x": COORD, "y": COORD, "color": COLOR}, {"op": "pixel", "x": 4, "y": 4, "color": 22}, True)
op("pixels", "drawing", "Batch set sparse pixels: [[x, y, color], ...].", ("points",),
   {"points": array(PIXEL_ENTRY, 1, 10000)},
   {"op": "pixels", "points": [[4, 4, "#ff004dff"], [5, 4, 22]]}, True)
op("stroke", "drawing", "Connected integer-pixel pencil stroke; no antialiasing.", ("points",),
   {"points": array(POINT, 1, 100000), "color": COLOR, "size": number(1, 32)},
   {"op": "stroke", "points": [[1, 1], [4, 3], [8, 3]], "color": 22}, True)
op("line", "drawing", "Draw a line between two points.", ("x1", "y1", "x2", "y2"),
   {key: COORD for key in ("x1", "y1", "x2", "y2")} | {"color": COLOR, "size": number(1, 32)},
   {"op": "line", "x1": 1, "y1": 1, "x2": 8, "y2": 5, "color": 22}, True)
for kind in ("rect", "ellipse"):
    op(kind, "drawing", "Integer-pixel shape; width and height are sizes, not end coordinates.",
       ("x", "y", "width", "height"),
       {"x": COORD, "y": COORD, "width": number(1, 4096), "height": number(1, 4096),
        "color": COLOR, "filled": BOOL, "size": number(1, 32)},
       {"op": kind, "x": 4, "y": 4, "width": 12, "height": 8, "color": 18, "filled": True}, True)
op("polygon", "drawing", "Native filled or outlined polygon.", ("points",),
   {"points": array(POINT, 3, 1024), "color": COLOR, "filled": BOOL, "size": number(1, 32)},
   {"op": "polygon", "points": [[4, 12], [8, 3], [16, 10], [12, 15]], "color": 18}, True)
op("bezier", "drawing", "Native quadratic (3 points) or cubic (4 points) pixel curve.", ("points",),
   {"points": array(POINT, 3, 4), "color": COLOR, "size": number(1, 32)},
   {"op": "bezier", "points": [[2, 16], [2, 2], [14, 2], [14, 16]], "color": 22}, True)
op("fill", "drawing", "Flood-fill connected equal-color pixels, constrained to clip when supplied.", ("x", "y"),
   {"x": COORD, "y": COORD, "color": COLOR}, {"op": "fill", "x": 8, "y": 8, "color": 18}, True)
op("clear", "drawing", "Erase a cel, or just a named/rectangular clip.", (), {}, {"op": "clear", "clip": [4, 4, 8, 8]}, True)
op("replace", "drawing", "Replace an exact color in the target cel/clip.", ("old_color",),
   {"old_color": COLOR, "color": COLOR}, {"op": "replace", "old_color": 22, "color": 18}, True)
op("translate", "transform", "Move the whole cel by integer offsets; pixels outside the canvas are clipped.", ("dx", "dy"),
   {"dx": COORD, "dy": COORD}, {"op": "translate", "dx": 1, "dy": -1}, True)
op("flip", "transform", "Mirror the whole cel across its canvas.", (),
   {"axis": {"enum": ["horizontal", "vertical"]}}, {"op": "flip", "axis": "horizontal"}, True)
op("outline", "drawing", "Add 1px outer, inner, or material-tinted selective pixel outline.", (),
   {"color": COLOR, "mode": {"enum": ["outer", "inner", "selective"]},
    "diagonal": BOOL, "darken": number(0.05, 0.95, float_ok=True)},
   {"op": "outline", "color": 1, "mode": "outer"}, True)
op("dither", "drawing", "Fill a rectangle with a two-color checker pattern.", ("other_color",),
   {"rect": RECT, "color": COLOR, "other_color": COLOR},
   {"op": "dither", "rect": [2, 2, 8, 8], "color": 18, "other_color": 17}, True)
op("gradient", "drawing", "Fill rect/cel with a smooth, stepped, or Bayer ordered-dither pixel gradient.", ("colors",),
   {"colors": array(COLOR, 2, 8), "rect": RECT,
    "direction": {"enum": ["vertical", "horizontal", "diagonal", "radial"]},
    "dither": {"enum": ["none", "step", "bayer2", "bayer4"]},
    "center": POINT,
    "radius": number(0.5, 512, float_ok=True)},
   {"op": "gradient", "colors": ["#243d67ff", "#65bad0ff"], "direction": "vertical", "dither": "bayer4"}, True)
op("auto_shade", "drawing", "Add directional hue-shifted highlights and shadows along sprite rims.", (),
   {"light": {"enum": ["top_left", "top", "top_right", "left", "right"]},
    "highlight": COLOR, "shadow": COLOR,
    "strength": number(0.05, 0.8, float_ok=True), "thickness": number(1, 4)},
   {"op": "auto_shade", "light": "top_left", "strength": 0.35, "thickness": 1}, True)
op("rim_light", "drawing", "Paint a crisp 1px+ rim highlight along inner, outer, or cavity boundaries (with optional radial falloff).", ("color",),
   {"color": COLOR,
    "secondary_color": COLOR,
    "mode": {"enum": ["inner_edge", "outer_edge", "cavity_rim"]},
    "direction": {"enum": ["all", "left", "right", "top", "bottom", "top_left", "top_right", "bottom_left", "bottom_right"]},
    "thickness": number(1, 4),
    "source_layer": TARGET["layer"],
    "against_layer": TARGET["layer"],
    "center": POINT,
    "falloff_radius": number(0.5, 512, float_ok=True)},
   {"op": "rim_light", "color": "#7ce2eaff", "mode": "inner_edge", "direction": "left", "thickness": 1}, True)
op("cleanup", "drawing", "Remove isolated stray pixels (despeckle) and optionally trim L-shaped jaggies.", (),
   {"despeckle": BOOL, "dejag": BOOL},
   {"op": "cleanup", "despeckle": True, "dejag": False}, True)

STAMP_FIELDS = {
    "name": string("Previously defined stamp name"),
    "rows": array(string("Pixel symbols; '.' skips a pixel", 512), 1, 512),
    "colors": {"type": "object", "additionalProperties": COLOR},
    "x": COORD,
    "y": COORD,
    "scale": number(1, 16),
}
op("stamp", "drawing", "Paste an ASCII pixel pattern: supply name OR rows+colors. '.' skips.", (),
   STAMP_FIELDS, {"op": "stamp", "x": 6, "y": 6, "rows": [".a.", "aaa", ".a."], "colors": {"a": 22}}, True)
op("stamp_define", "library", "Name a reusable ASCII pixel pattern.", ("name", "rows", "colors"),
   {k: STAMP_FIELDS[k] for k in ("name", "rows", "colors")},
   {"op": "stamp_define", "name": "spark", "rows": [".a.", "aaa", ".a."], "colors": {"a": 22}})
op("region_define", "selection", "Name a rectangular region; drawing clips can reference it.", ("name", "rect"),
   {"name": string(), "rect": RECT}, {"op": "region_define", "name": "eyes", "rect": [8, 8, 12, 6]})
op("region_delete", "selection", "Delete a named region definition; artwork is unchanged.", ("name",),
   {"name": string()}, {"op": "region_delete", "name": "eyes"})
op("selection_set", "selection", "Set a rectangular selection; omit rect to clear it.", (),
   {"rect": RECT}, {"op": "selection_set", "rect": [4, 4, 12, 12]})
op("region_transform", "transform", "Move, flip, 90deg rotate, or RotSprite arbitrary-angle rotate a region/selection.", ("kind",),
   {"rect": CLIP, "kind": {"enum": ["translate", "flip_horizontal", "flip_vertical", "rotate_cw", "rotate_ccw", "rotate"]},
    "dx": COORD, "dy": COORD, "angle": number(-360, 360, float_ok=True),
    "copy": BOOL, "update_region": BOOL, "layer": TARGET["layer"], "frame": FRAME},
   {"op": "region_transform", "rect": "eyes", "kind": "translate", "dx": 1, "dy": 0})
op("region_copy", "transform", "Copy source pixels with optional polygon/holes mask to target x,y.", ("rect", "x", "y"),
   {"rect": CLIP, "x": COORD, "y": COORD, "source_layer": TARGET["layer"], "source_frame": FRAME,
    "layer": TARGET["layer"], "frame": FRAME, "blend": {"enum": ["replace", "over"]},
    "polygon": array(POINT, 3, 1024), "holes": array(array(POINT, 3, 1024), 0, 32)},
   {"op": "region_copy", "rect": [4, 4, 8, 8], "x": 16, "y": 4})
op("canvas_resize", "canvas", "Pad/crop canvas bounds without scaling pixels.", ("width", "height"),
   {"width": number(1, 512), "height": number(1, 512), "anchor": {"enum": ["top_left", "center", "bottom_center"]}},
   {"op": "canvas_resize", "width": 64, "height": 64, "anchor": "center"})
op("sprite_scale", "canvas", "Nearest-neighbor scale every cel, preserving crisp pixel edges.", ("width", "height"),
   {"width": number(1, 512), "height": number(1, 512)}, {"op": "sprite_scale", "width": 64, "height": 64})
op("layer_add", "layers", "Add an empty layer above existing layers; names and ids must be unique.", (),
   {"name": string(), "id": string()}, {"op": "layer_add", "name": "eyes", "id": "eyes"})
op("layer_set", "layers", "Rename a layer or set visibility, lock, opacity (0-255), or blend_mode.", (),
   {"layer": TARGET["layer"], "name": string(), "visible": BOOL, "locked": BOOL,
    "opacity": number(0, 255), "blend_mode": {"enum": ["normal", "multiply", "screen", "overlay", "add"]}},
   {"op": "layer_set", "layer": "eyes", "locked": True})
op("layer_move", "layers", "Move a layer to a bottom-to-top stack index.", ("index",),
   {"layer": TARGET["layer"], "index": number(0, 63)}, {"op": "layer_move", "index": 0})
op("layer_delete", "layers", "Delete an unlocked layer; the last layer cannot be deleted.", (),
   {"layer": TARGET["layer"]}, {"op": "layer_delete", "layer": "eyes"})
op("layer_duplicate", "layers", "Duplicate all cels of a layer with a fresh id.", (),
   {"layer": TARGET["layer"], "name": string(), "id": string()}, {"op": "layer_duplicate", "name": "eyes-copy"})
op("layer_merge_down", "layers", "Merge layer into its visible unlocked neighbor below, baking opacity and blend_mode.", (),
   {"layer": TARGET["layer"]}, {"op": "layer_merge_down"})
op("split_layers", "layers", "Split a sprite layer into editable layers by luminance, color clusters, or connected parts.", (),
   {"layer": TARGET["layer"],
    "mode": {"enum": ["by_luminance", "by_color", "by_components"]},
    "max_layers": number(2, 8),
    "keep_source": BOOL,
    "prefix": string()},
   {"op": "split_layers", "mode": "by_luminance", "max_layers": 3, "keep_source": False})
op("frame_add", "animation", "Insert one copied or blank frame after a frame.", (),
   {"after": FRAME, "copy_from": FRAME, "blank": BOOL, "duration_ms": number(16, 60000)},
   {"op": "frame_add", "after": 0, "copy_from": 0, "duration_ms": 120})
op("frame_set", "animation", "Set a frame's duration in milliseconds.", ("duration_ms",),
   {"frame": FRAME, "duration_ms": number(16, 60000)}, {"op": "frame_set", "frame": 0, "duration_ms": 120})
op("frame_delete", "animation", "Delete one frame; keep at least one frame.", (),
   {"frame": FRAME}, {"op": "frame_delete", "frame": 1})
op("frame_move", "animation", "Move a frame with all its cels and timing.", ("frame", "index"),
   {"frame": FRAME, "index": FRAME}, {"op": "frame_move", "frame": 2, "index": 1})
op("frame_duplicate_range", "animation", "Duplicate an inclusive frame range after a frame.", ("start", "end", "after"),
   {"start": FRAME, "end": FRAME, "after": FRAME}, {"op": "frame_duplicate_range", "start": 0, "end": 3, "after": 3})
op("animate_fx", "animation", "Generate composable cyclic loop animation (bob, shake, swing, pulse_glow, flicker, particles, squash_stretch).", ("effect",),
   {"effect": {"enum": ["bob", "shake", "swing", "pulse_glow", "flicker", "particles", "squash_stretch"]},
    "frames": number(2, 64),
    "start_frame": FRAME,
    "duration_ms": number(16, 60000),
    "tag": string(),
    "layers": array(TARGET["layer"], 1, 64),
    "amplitude": number(0.1, 16.0, float_ok=True),
    "angle": number(0.0, 45.0, float_ok=True),
    "color": COLOR,
    "secondary_color": COLOR,
    "count": number(1, 64),
    "rect": RECT,
    "direction": {"enum": ["up", "down", "left", "right", "radial"]},
    "phase": number(-4.0, 4.0, float_ok=True),
    "seed": number(0, 1000000),
    "pivot": POINT,
    "expand": BOOL,
    "sparkle": BOOL},
   {"op": "animate_fx", "effect": "bob", "frames": 4, "amplitude": 1.0, "duration_ms": 140})
op("tag_set", "animation", "Define an inclusive named animation range (idle, walk, etc.).", ("name", "start", "end"),
   {"name": string(), "start": FRAME, "end": FRAME, "direction": {"enum": ["forward", "reverse", "pingpong"]}},
   {"op": "tag_set", "name": "idle", "start": 0, "end": 3, "direction": "pingpong"})
op("tag_delete", "animation", "Delete an animation tag; frames are unchanged.", ("name",),
   {"name": string()}, {"op": "tag_delete", "name": "idle"})
op("select", "selection", "Change the active cel.", (),
   {"layer": TARGET["layer"], "frame": FRAME}, {"op": "select", "layer": "eyes", "frame": 0})
op("palette_add", "palette", "Append unique RGBA colors to the palette (up to 256).", ("colors",),
   {"colors": array(COLOR, 1, 256)}, {"op": "palette_add", "colors": ["#75c3c9ff"]})
op("palette_set", "palette", "Replace the palette, optionally remapping existing pixels to nearest colors.", ("colors",),
   {"colors": array(COLOR, 1, 256), "remap": BOOL},
   {"op": "palette_set", "colors": ["#00000000", "#080f13ff", "#75c3c9ff"], "remap": True})
op("palette_preset", "palette", "Load a built-in curated palette (pico8, sweetie16, endesga32, etc.).", ("name",),
   {"name": {"enum": list(PALETTES)}, "remap": BOOL},
   {"op": "palette_preset", "name": "sweetie16", "remap": False})
op("palette_ramp", "palette", "Generate a hue-shifted shading ramp from one base color and append it.", ("color",),
   {"color": COLOR, "steps": number(2, 16),
    "dark_shift": number(0.0, 1.0, float_ok=True), "light_shift": number(0.0, 1.0, float_ok=True)},
   {"op": "palette_ramp", "color": "#3978a8ff", "steps": 5})
op("palette_lock", "palette", "Enable or disable strict palette-only drawing.", ("enabled",),
   {"enabled": BOOL}, {"op": "palette_lock", "enabled": True})
op("ramp_swap", "palette", "Swap a color ramp in OKLab space across selected layers/frames (preserves alpha & shading structure).", ("source", "target"),
   {"source": array(COLOR, 1, 32),
    "target": array(COLOR, 1, 32),
    "layers": array(TARGET["layer"], 1, 64),
    "frames": array(FRAME, 1, 64),
    "tolerance": number(0.0, 0.5, float_ok=True),
    "update_palette": BOOL},
   {"op": "ramp_swap", "source": ["#2ea4c2ff", "#5be0ebff"], "target": ["#d96b27ff", "#ffd166ff"]})
op("rename", "canvas", "Rename the document.", ("name",), {"name": string()}, {"op": "rename", "name": "forest-creature"})
op("reference_context", "reference", "Set portable reference context metadata.", ("data",),
   {"data": {"type": "object"}}, {"op": "reference_context", "data": {}})


@lru_cache(maxsize=None)
def validator(name):
    return Draft202012Validator(SPECS[name]["schema"])


def validate(operation):
    if not isinstance(operation, dict) or operation.get("op") not in SPECS:
        raise ValueError("Unknown operation. Read pixel_help(topic='operations') for supported op names.")
    errors = sorted(validator(operation["op"]).iter_errors(operation), key=lambda error: str(list(error.path)))
    if errors:
        error = errors[0]
        field = ".".join(map(str, error.path)) or "operation"
        raise ValueError(f"{field}: {error.message}")


def guide(topic="overview", operation=None):
    if operation:
        if operation not in SPECS:
            raise ValueError(f"Unknown operation {operation!r}; available: {', '.join(SPECS)}")
        return {"operation": operation, **deepcopy(SPECS[operation])}
    if topic == "operations":
        return {
            "operations": {name: {"category": value["category"], "description": value["description"]} for name, value in SPECS.items()},
            "next": "Call pixel_help(operation='<op>') to get its exact schema and runnable example.",
        }
    selected = {name: value for name, value in SPECS.items() if value["category"] == topic}
    if selected:
        return {"topic": topic, "operations": deepcopy(selected)}
    return {
        "topics": list(dict.fromkeys(["overview", "operations", *[value["category"] for value in SPECS.values()]])),
        "workflow": [
            "pixel_canvas(action='new', width=32, height=32, palette='sweetie16')  # or pixel_pixelize(path=...)",
            "pixel_draw(ops=[...])  # supports symmetry, gradient, auto_shade, rim_light, split_layers, animate_fx",
            "pixel_validate() or pixel_preview(layers=[...]) to check quality and details",
            "pixel_export(path='out.png', kind='png'|'sheet'|'gif')",
        ],
        "coordinates": "Integer pixels; origin top-left. x right, y down. Frame/palette/layer indexes are 0-based. Rects are [x, y, width, height].",
        "palette": "Strict palette lock is OFF by default: pass any #RRGGBB/#RRGGBBAA or palette index. Use palette_preset / palette_ramp for curated ramps.",
        "tips": "Use symmetry='x' for mirrored sprites, gradient(dither='step'|'bayer4'), auto_shade, rim_light(mode='cavity_rim') for crisp inner/edge bounce, split_layers to separate tones, ramp_swap for instant palette variants, composable animate_fx(effect='bob'|'swing'|'flicker'|'pulse_glow'|'particles') for layered cyclic loops, and pixel_validate() for FX-aware pixel-art QA.",
    }


def full_schema():
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "title": "Pixel Loom edit operation",
        "oneOf": [deepcopy(item["schema"]) for item in SPECS.values()],
    }


def python_type(schema):
    if "const" in schema:
        result = Literal[schema["const"]]
    elif "enum" in schema:
        result = Literal[tuple(schema["enum"])]
    elif "anyOf" in schema:
        result = Union[tuple(python_type(item) for item in schema["anyOf"])]
    elif schema.get("type") == "array" and "prefixItems" in schema and schema.get("items") is False:
        result = tuple[tuple(python_type(item) for item in schema["prefixItems"])]
    else:
        result = {"integer": StrictInt, "number": Union[StrictInt, StrictFloat], "string": StrictStr,
                  "boolean": StrictBool, "null": type(None)}.get(schema.get("type"))
        if schema.get("type") == "array":
            result = list[python_type(schema["items"])]
        elif schema.get("type") == "object":
            extra = schema.get("additionalProperties", {})
            result = dict[str, python_type(extra)] if isinstance(extra, dict) and extra else dict
        if result is None:
            result = object
    constraints = {
        dest: schema[source]
        for source, dest in [
            ("minimum", "ge"), ("maximum", "le"),
            ("minLength", "min_length"), ("maxLength", "max_length"),
            ("pattern", "pattern"), ("minItems", "min_length"),
            ("maxItems", "max_length"), ("description", "description"),
        ]
        if source in schema
    }
    return Annotated[result, Field(**constraints)] if constraints else result


def operation_type():
    types = []
    for name, item in SPECS.items():
        schema = item["schema"]
        fields = {
            key: Required[python_type(value)] if key in schema["required"] else python_type(value)
            for key, value in schema["properties"].items()
        }
        model = TypedDict("".join(part.title() for part in name.split("_")) + "Operation", fields, total=False)
        model.__pydantic_config__ = ConfigDict(extra="forbid")
        model.__doc__ = item["description"]
        types.append(model)
    return Annotated[Union[tuple(types)], Field(discriminator="op")]


EditOperation = operation_type()

NativeOperation = Annotated[dict[str, Any], Field(json_schema_extra={
    "properties": {"op": {"type": "string", "enum": list(SPECS)}},
    "required": ["op"],
    "description": "Native op object. Call pixel_help(operation='<op>') for exact fields and examples.",
})]
