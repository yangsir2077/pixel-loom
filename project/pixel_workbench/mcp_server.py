"""Headless-first MCP server (auto-attaches to live desktop editor when open) with 9 focused tools."""
from __future__ import annotations

import base64
from functools import wraps
import json
import os
import sys
from typing import Literal

from mcp.server.fastmcp import FastMCP
from mcp.types import CallToolResult, ImageContent, TextContent, ToolAnnotations
from pydantic import StrictInt

from . import __version__
from .lifecycle import live_client
from .model import PixelError
from .operations import NativeOperation, full_schema, guide
from .paths import prepare
from .pixel_art import list_palettes
from .service import DocumentService, compact_state

server = FastMCP(
    "Pixel Loom",
    instructions=(
        "Pixel Loom draws crisp pixel art, converts images to pixel art, edits layers/animations, and exports PNG/spritesheets/GIF locally. "
        "It runs headless out of the box and automatically syncs with the desktop editor when open. "
        "Strict palette lock is OFF by default: pass any #RRGGBB/#RRGGBBAA color or load curated palettes via pixel_palettes / palette_preset. "
        "Workflow: pixel_canvas(new) or pixel_pixelize(path) -> pixel_draw(ops) -> inspect preview + pixel_validate() -> pixel_export(path). "
        "Call pixel_help(operation='<op>') for exact fields; use symmetry='x', gradient(dither='step'|'bayer4'), auto_shade, rim_light(mode='cavity_rim'), split_layers, and animate_fx."
    ),
    log_level="WARNING",
)
server._mcp_server.version = __version__
READ = ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
EDIT = ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=False, openWorldHint=False)


class Backend:
    """Routes requests to the live desktop editor if running, otherwise an in-process headless service."""

    def __init__(self):
        self._service: DocumentService | None = None

    def service(self) -> DocumentService:
        if self._service is None:
            prepare()
            self._service = DocumentService(mode="headless")
        return self._service

    def request(self, endpoint: str, payload: dict | None = None, query: dict | None = None, timeout: int = 30) -> dict:
        if os.environ.get("PIXEL_LOOM_HEADLESS") != "1":
            client = live_client()
            if client is not None:
                return client.request(endpoint, payload=payload, query=query, timeout=timeout)
        svc = self.service()
        method = "POST" if payload is not None else "GET"
        q = {k: [str(v)] for k, v in (query or {}).items() if v is not None}
        data, _ = svc.dispatch(method, endpoint, query=q, payload=payload)
        return data


_backend = Backend()


def result(data: dict, images: list[ImageContent] | None = None) -> CallToolResult:
    return CallToolResult(
        content=[TextContent(type="text", text=json.dumps(data, ensure_ascii=False)), *(images or [])],
        structuredContent=data,
    )


def image_content(encoded_b64: str) -> ImageContent:
    return ImageContent(type="image", data=encoded_b64, mimeType="image/png")


def safe(function):
    @wraps(function)
    def wrapped(*args, **kwargs):
        try:
            return function(*args, **kwargs)
        except (RuntimeError, ValueError, OSError, KeyError) as exc:
            data = {
                "ok": False,
                "code": getattr(exc, "code", "INVALID_ARGUMENT"),
                "error": str(exc),
                "recovery": getattr(exc, "recovery", None) or "Check pixel_canvas(action='status') or pixel_help().",
            }
            if getattr(exc, "details", None) is not None:
                data["details"] = exc.details
            return CallToolResult(
                isError=True,
                content=[TextContent(type="text", text=json.dumps(data, ensure_ascii=False))],
                structuredContent=data,
            )

    return wrapped


@server.tool(annotations=EDIT, structured_output=False)
@safe
def pixel_canvas(
    action: Literal["status", "new", "open", "save", "import", "list", "fork", "switch", "undo", "redo"] = "status",
    width: StrictInt = 32,
    height: StrictInt = 32,
    name: str = "Untitled",
    path: str | None = None,
    project_id: str | None = None,
    palette: str | None = None,
    discard_changes: bool = False,
    overwrite: bool = False,
    include_preview: bool = False,
) -> CallToolResult:
    """Create, open, save, list, fork, switch, undo/redo, or inspect the current pixel canvas.

    - status: read current document size, layers, frames, revision, and workspace info.
    - new: create a blank canvas (1..512px) with optional built-in palette preset (e.g. 'sweetie16', 'pico8').
    - open / save / import: load or save .pixloom projects, or import a <=512px PNG.
    - list / fork / switch: manage projects in the workspace.
    - undo / redo: step backward or forward in edit history.
    """
    if action == "status":
        data = _backend.request("/state", query={"compact": 1})
    elif action == "list":
        data = compact_state(_backend.request("/projects"))
    elif action in ("fork", "switch"):
        payload = {"action": action}
        if name != "Untitled":
            payload["name"] = name
        if path is not None:
            payload["path"] = path
        if project_id is not None:
            payload["project_id"] = project_id
        data = compact_state(_backend.request("/projects", payload=payload))
    elif action == "new":
        payload = {"width": width, "height": height, "name": name, "discard_changes": discard_changes}
        if palette is not None:
            payload["palette"] = palette
        data = compact_state(_backend.request("/new", payload=payload))
    elif action in ("open", "import"):
        if not path:
            raise PixelError(f"path is required for {action}")
        data = compact_state(_backend.request("/" + action, payload={"path": path, "discard_changes": discard_changes}))
    elif action == "save":
        payload = {"overwrite": overwrite}
        if path is not None:
            payload["path"] = path
        data = compact_state(_backend.request("/save", payload=payload))
    elif action in ("undo", "redo"):
        data = compact_state(_backend.request("/" + action, payload={}))
    else:
        raise PixelError(f"Unknown action: {action}")

    images = []
    if include_preview:
        snap = _backend.request("/snapshot")
        if "preview_png" in snap:
            images.append(image_content(snap["preview_png"]))
    return result(data, images)


@server.tool(annotations=EDIT, structured_output=False)
@safe
def pixel_draw(
    ops: list[NativeOperation],
    label: str = "AI drawing",
    include_preview: bool = True,
    scale: StrictInt | None = None,
    expected_revision: StrictInt | None = None,
    expected_document_id: str | None = None,
) -> CallToolResult:
    """Apply an atomic batch of native drawing, layer, frame, palette, or transform operations.

    Supported ops: pixel, pixels, stroke, line, rect, ellipse, polygon, bezier, fill, clear,
    replace, outline (outer/inner/selective), dither, gradient (none/step/bayer2/bayer4),
    auto_shade, rim_light (inner_edge/outer_edge/cavity_rim), cleanup, stamp, stamp_define,
    region_define, region_delete, selection_set, region_transform, region_copy, translate,
    flip, canvas_resize, sprite_scale, layer_add, layer_set, layer_move, layer_delete,
    layer_duplicate, layer_merge_down, split_layers, frame_add, frame_set, frame_delete,
    frame_move, frame_duplicate_range, animate_fx, tag_set, tag_delete, select,
    palette_add, palette_set, palette_preset, palette_ramp, palette_lock, ramp_swap, rename.
    Call pixel_help(operation='<op>') for exact fields. Returns an updated preview PNG by default.
    """
    payload: dict = {"ops": ops, "label": label, "include_preview": include_preview}
    if scale is not None:
        payload["scale"] = scale
    if expected_revision is not None:
        payload["expected_revision"] = expected_revision
    if expected_document_id is not None:
        payload["expected_document_id"] = expected_document_id
    data = _backend.request("/command", payload=payload)
    encoded = data.pop("preview_png", None)
    images = [image_content(encoded)] if encoded else []
    return result(compact_state(data), images)


@server.tool(annotations=EDIT, structured_output=False)
@safe
def pixel_pixelize(
    path: str,
    width: StrictInt = 48,
    height: StrictInt = 48,
    colors: StrictInt = 16,
    palette_preset: str | None = None,
    method: Literal["auto", "area", "nearest", "lanczos"] = "auto",
    dither: Literal["none", "bayer2", "bayer4", "floyd"] = "none",
    auto_cutout: bool = False,
    cutout_tolerance: StrictInt = 24,
    fit: Literal["contain", "cover"] = "contain",
    crop: list[StrictInt] | None = None,
    brightness: float = 1.0,
    contrast: float = 1.0,
    saturation: float = 1.0,
    edge_sharpen: float = 0.0,
    cleanup: bool = False,
    apply: bool = True,
    name: str | None = None,
    discard_changes: bool = True,
) -> CallToolResult:
    """Convert any local PNG/JPEG/WebP/BMP/GIF into crisp pixel art in one step.

    Uses auto pixel-grid detection, alpha-premultiplied area downsampling (no dark edge halos),
    perceptual OKLab K-Means++ palette quantization, optional Bayer/Floyd dithering, curated
    palette snapping, and optional automatic background removal (auto_cutout=True).
    Set apply=False to preview original vs. pixelized without modifying the active canvas.
    """
    payload = {
        "path": path,
        "width": width,
        "height": height,
        "colors": colors,
        "method": method,
        "dither": dither,
        "auto_cutout": auto_cutout,
        "cutout_tolerance": cutout_tolerance,
        "fit": fit,
        "brightness": brightness,
        "contrast": contrast,
        "saturation": saturation,
        "edge_sharpen": edge_sharpen,
        "cleanup": cleanup,
        "apply": apply,
        "discard_changes": discard_changes,
    }
    if palette_preset is not None:
        payload["palette_preset"] = palette_preset
    if crop is not None:
        payload["crop"] = crop
    if name is not None:
        payload["name"] = name
    data = _backend.request("/pixelize", payload=payload, timeout=120)
    images = [image_content(b64) for b64 in data.pop("images_png", [])]
    return result(compact_state(data) if apply else data, images)


@server.tool(annotations=READ, structured_output=False)
@safe
def pixel_preview(
    view: Literal["frame", "contact_sheet"] = "frame",
    frame: StrictInt | None = None,
    scale: StrictInt | None = None,
    rect: list[StrictInt] | None = None,
    layers: list[str] | None = None,
    checker: bool = True,
    frames: list[StrictInt] | None = None,
    tag: str | None = None,
    columns: StrictInt = 6,
    labels: bool = True,
) -> CallToolResult:
    """Render crisp nearest-neighbor PNG preview of the canvas, isolated layers, zoomed rect, or animation contact sheet."""
    if view == "contact_sheet":
        query = {
            "frames": ",".join(map(str, frames)) if frames is not None else None,
            "tag": tag,
            "columns": columns,
            "scale": scale if scale is not None else 3,
            "labels": int(labels),
        }
        data = _backend.request("/contact-snapshot", query=query)
    else:
        query = {
            "frame": frame,
            "scale": scale,
            "rect": ",".join(map(str, rect)) if rect is not None else None,
            "layers": json.dumps(layers) if layers is not None else None,
            "checker": int(checker),
        }
        data = _backend.request("/snapshot", query=query)
    encoded = data.pop("preview_png", None)
    return result(data, [image_content(encoded)] if encoded else [])


@server.tool(annotations=READ, structured_output=False)
@safe
def pixel_inspect(
    rect: list[StrictInt] | None = None,
    region: str | None = None,
    layer: str | None = None,
    frame: StrictInt | None = None,
) -> CallToolResult:
    """Read exact pixels as an ASCII character grid + RGBA color legend (up to 128x128)."""
    query = {
        "rect": ",".join(map(str, rect)) if rect is not None else None,
        "region": region,
        "layer": layer,
        "frame": frame,
    }
    return result(_backend.request("/inspect", query=query))


@server.tool(annotations=EDIT, structured_output=False)
@safe
def pixel_export(
    path: str,
    kind: Literal["png", "sheet", "gif", "webp", "apng"] = "png",
    scale: StrictInt = 1,
    columns: StrictInt | None = None,
    tag: str | None = None,
    layers: list[str] | None = None,
    sheet_format: Literal["native", "aseprite_hash", "aseprite_array", "godot"] = "native",
    matte: str | None = None,
    overwrite: bool = True,
) -> CallToolResult:
    """Export the canvas or selected layers/tag to PNG, spritesheet (+JSON/Godot TRES), GIF (optional matte), WebP, or APNG."""
    payload = {
        "path": path,
        "kind": kind,
        "scale": scale,
        "columns": columns,
        "tag": tag,
        "layers": layers,
        "sheet_format": sheet_format,
        "overwrite": overwrite,
    }
    if matte is not None:
        payload["matte"] = matte
    return result(_backend.request("/export", payload=payload))


@server.tool(annotations=READ, structured_output=False)
@safe
def pixel_palettes(
    name: str | None = None,
    ramp_color: str | None = None,
    steps: StrictInt = 5,
) -> CallToolResult:
    """List built-in curated pixel palettes (pico8, sweetie16, endesga32, etc.) or generate a hue-shifted shading ramp."""
    query = {"name": name, "ramp_color": ramp_color, "steps": steps}
    return result(_backend.request("/palettes", query=query))


@server.tool(annotations=READ, structured_output=False)
@safe
def pixel_validate(
    ops: list[NativeOperation] | None = None,
    comparison: bool = False,
    audit: bool = True,
    expected_revision: StrictInt | None = None,
    expected_document_id: str | None = None,
) -> CallToolResult:
    """Audit current pixel-art quality (empty ops) OR dry-run a batch of ops without altering the document; comparison=True shows Before/After/Diff."""
    payload: dict = {"include_preview": True, "comparison": comparison, "audit": audit}
    if ops is not None:
        payload["ops"] = ops
    if expected_revision is not None:
        payload["expected_revision"] = expected_revision
    if expected_document_id is not None:
        payload["expected_document_id"] = expected_document_id
    data = _backend.request("/validate", payload=payload)
    encoded = data.pop("preview_png", None)
    return result(compact_state(data), [image_content(encoded)] if encoded else [])


@server.tool(annotations=READ, structured_output=False)
@safe
def pixel_help(topic: str = "overview", operation: str | None = None) -> CallToolResult:
    """Get concise workflow tips, operation categories, or exact JSON Schema + example for any operation."""
    return result(guide(topic, operation))


@server.resource("pixel-loom://schema/operations", mime_type="application/json")
def schema_resource() -> str:
    """Complete edit-operation JSON Schema."""
    return json.dumps(full_schema(), ensure_ascii=False)


@server.resource("pixel-loom://palettes", mime_type="application/json")
def palettes_resource() -> str:
    """Built-in curated pixel-art color palettes."""
    return json.dumps(list_palettes(), ensure_ascii=False)


@server.prompt(name="draw_pixel_art")
def draw_pixel_art_prompt(brief: str, size: str = "32x32", palette: str = "sweetie16") -> str:
    """Draw a pixel-art sprite or illustration cleanly using Pixel Loom tools."""
    return (
        f"Create pixel art in Pixel Loom: {brief}\n"
        f"Target size: {size}, palette preset: {palette}.\n"
        "1. Call pixel_canvas(action='new', width=..., height=..., palette=...) and pixel_palettes(name=...) to inspect colors.\n"
        "2. Build structure in layers: silhouette (symmetry='x' if symmetric), gradient(dither='step'|'bayer4'), "
        "auto_shade(light='top_left'), rim_light(mode='cavity_rim'|'inner_edge'), outline(mode='selective'), and optional animate_fx.\n"
        "3. Inspect preview images after each batch, run pixel_validate() to audit quality, refine with pixel_draw, and export with pixel_export."
    )


@server.prompt(name="pixelize_image")
def pixelize_image_prompt(path: str, size: str = "48x48", colors: int = 16) -> str:
    """Convert a local image to crisp pixel art and optionally refine or animate it."""
    return (
        f"Pixelize {path} at {size} using {colors} colors.\n"
        "1. Call pixel_pixelize(path=..., width=..., height=..., colors=..., method='auto', auto_cutout=True, cleanup=True).\n"
        "2. Inspect the result and call pixel_validate() to check colors/orphans/edges.\n"
        "3. Optionally run split_layers(mode='by_luminance'|'by_color') + animate_fx(effect='pulse_glow'|'bob'|'particles') and export with pixel_export."
    )


for _tool in server._tool_manager.list_tools():
    _argument_model = _tool.fn_metadata.arg_model
    _argument_model.model_config = {**_argument_model.model_config, "extra": "forbid"}
    _argument_model.model_rebuild(force=True)
    _tool.parameters = _argument_model.model_json_schema()


def run():
    import anyio
    from mcp.server.stdio import stdio_server

    if sys.stdin is None or sys.stdout is None:
        raise RuntimeError("MCP needs the console entry point PixelLoomMCP.exe, not the windowed GUI executable")
    if hasattr(sys.stdin, "reconfigure"):
        sys.stdin.reconfigure(encoding="utf-8", errors="replace")
        sys.stdout.reconfigure(encoding="utf-8", newline="\n", write_through=True)

    async def serve():
        async with stdio_server(stdin=anyio.wrap_file(sys.stdin), stdout=anyio.wrap_file(sys.stdout)) as (reader, writer):
            await server._mcp_server.run(reader, writer, server._mcp_server.create_initialization_options())

    anyio.run(serve)


if __name__ == "__main__":
    from .entrypoints import mcp_main
    mcp_main()
