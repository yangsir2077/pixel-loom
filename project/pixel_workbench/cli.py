"""Standalone pixel-art CLI (works without a running GUI) + optional --live editor bridge."""
from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from .model import Document, PixelError, integer
from .operations import full_schema, guide
from .paths import SESSION
from .pixel_art import audit_pixel_art, hue_shift_ramp, list_palettes, pixelize_image


class RemoteError(RuntimeError):
    def __init__(self, data):
        super().__init__(data.get("error", "Request failed"))
        self.code = data.get("code", "REMOTE_ERROR")
        self.recovery = data.get("recovery")
        self.details = data.get("details")


class Client:
    def __init__(self, session_path=SESSION):
        try:
            session = json.loads(Path(session_path).read_text(encoding="utf-8"))
            self.url, self.token = session["url"], session["token"]
            parsed = urllib.parse.urlparse(self.url)
            if parsed.scheme != "http" or parsed.hostname != "127.0.0.1" or not parsed.port:
                raise ValueError("Session bridge must be a local loopback URL")
            self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        except (OSError, ValueError, KeyError) as exc:
            raise RuntimeError("Pixel Loom desktop editor is not running.") from exc

    def request(self, endpoint, payload=None, query=None, timeout=25):
        url = self.url + endpoint
        if query:
            url += "?" + urllib.parse.urlencode({k: v for k, v in query.items() if v is not None})
        request = urllib.request.Request(url, headers={"X-Pixel-Loom-Token": self.token})
        if payload is not None:
            request.data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            request.add_header("Content-Type", "application/json")
        try:
            with self.opener.open(request, timeout=timeout) as response:
                body = response.read()
                return body if "image/png" in response.headers.get("Content-Type", "") else json.loads(body)
        except urllib.error.HTTPError as exc:
            result = json.loads(exc.read())
            raise RemoteError(result) from exc
        except urllib.error.URLError as exc:
            raise RuntimeError("Cannot reach Pixel Loom desktop editor.") from exc

    def mutate(self, endpoint, payload=None, revision=None, document_id=None):
        state = self.request("/state")
        payload = dict(payload or {})
        payload.setdefault("expected_revision", state["revision"] if revision is None else revision)
        payload.setdefault("expected_document_id", state["document_id"] if document_id is None else document_id)
        return self.request(endpoint, payload)


def _read_json(source: str):
    raw = sys.stdin.read() if source == "-" else Path(source).read_text(encoding="utf-8-sig")
    return json.loads(raw)


def _infer_kind(output_path: Path, explicit_kind: str | None) -> str:
    if explicit_kind:
        return explicit_kind
    ext = output_path.suffix.lower()
    if ext == ".gif":
        return "gif"
    if ext == ".webp":
        return "webp"
    return "png"


def _doc_summary(doc: Document, path: Path | None = None) -> dict:
    return {
        "ok": True,
        **({"project": str(path.resolve())} if path else {}),
        "document_id": doc.id,
        "name": doc.name,
        "width": doc.width,
        "height": doc.height,
        "revision": doc.revision,
        "layers": [
            {"id": l.id, "name": l.name, "visible": l.visible, "locked": l.locked, "opacity": l.opacity, "blend_mode": l.blend_mode}
            for l in doc.layers
        ],
        "frames": [{"index": i, "duration_ms": d} for i, d in enumerate(doc.durations)],
        "tags": doc.tags,
        "palette_size": len(doc.palette),
        "strict_palette": doc.strict_palette,
    }


def _apply_layer_filter(doc: Document, layers_csv: str | None) -> Document:
    if not layers_csv:
        return doc
    names = [item.strip() for item in layers_csv.split(",") if item.strip()]
    filtered = Document.from_dict(doc.to_dict())
    included = {filtered.layer(item).id for item in names}
    for layer in filtered.layers:
        layer.visible = layer.id in included
    return filtered


def _render_preview_card(doc: Document, *, frame: int | None = None, scale: int = 8, layers: list[str] | None = None) -> Image.Image:
    """Render an 8x (or scaled) showcase card on dark slate with a 1x actual-size inset."""
    comp = doc.composite(frame, layers=layers)
    scale = integer(scale, "scale", 1, 16)
    big = comp.resize((comp.width * scale, comp.height * scale), Image.Resampling.NEAREST)
    pad_x = 40
    top_pad = 32
    bottom_pad = max(64, comp.height + 24)
    inset_space = max(68, comp.width + 24)
    card_w = max(big.width + pad_x * 2, big.width + inset_space + 48)
    card_h = big.height + top_pad + bottom_pad
    card = Image.new("RGBA", (card_w, card_h), "#121726ff")
    draw = ImageDraw.Draw(card)
    draw.rounded_rectangle((16, 16, card_w - 16, card_h - 16), radius=12, fill="#192033ff", outline="#2e3b59ff", width=2)
    card.alpha_composite(big, ((card_w - big.width) // 2, top_pad))
    box_w, box_h = comp.width + 8, comp.height + 8
    bx = card_w - 28 - box_w
    by = card_h - 24 - box_h
    draw.rectangle((bx, by, bx + box_w, by + box_h), fill="#0d111fff", outline="#4c8fa6ff", width=1)
    card.alpha_composite(comp, (bx + 4, by + 4))
    label = f"{doc.name} ({doc.width}x{doc.height} @{scale}x + 1x, {len(doc.durations)}f)"
    font = None
    for font_candidate in ("C:/Windows/Fonts/msyh.ttc", "C:/Windows/Fonts/simhei.ttf", "DejaVuSans.ttf"):
        try:
            font = ImageFont.truetype(font_candidate, 13)
            break
        except OSError:
            continue
    draw.text((28, card_h - 42), label, fill="#bdf8fcff", font=font or ImageFont.load_default())
    return card


def _default_client_config(client: str) -> Path:
    import os

    home = Path.home()
    if client == "claude":
        if sys.platform == "win32":
            appdata = Path(os.environ.get("APPDATA", home / "AppData" / "Roaming"))
            return appdata / "Claude" / "claude_desktop_config.json"
        if sys.platform == "darwin":
            return home / "Library" / "Application Support" / "Claude" / "claude_desktop_config.json"
        return home / ".config" / "Claude" / "claude_desktop_config.json"
    if client == "cursor":
        return home / ".cursor" / "mcp.json"
    if client == "antigravity":
        return home / ".gemini" / "antigravity" / "mcp_config.json"
    if client == "codex":
        return home / ".codex" / "config.toml"
    return Path.cwd() / ".mcp.json"


def _upsert_codex_toml(existing_text: str, toml_block: str) -> str:
    lines = existing_text.splitlines()
    out: list[str] = []
    skipping = False
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("["):
            if stripped == "[mcp_servers.pixel-loom]":
                skipping = True
                continue
            skipping = False
        if not skipping:
            out.append(line)
    body = "\n".join(out).rstrip()
    return (body + "\n\n" + toml_block.rstrip() + "\n") if body else (toml_block.rstrip() + "\n")


def _mcp_setup_payload(client: str) -> dict:
    python_exe = str(Path(sys.executable).resolve())
    server_entry = {"command": python_exe, "args": ["-m", "pixel_workbench.mcp_server"]}
    if client == "codex":
        toml_block = (
            "[mcp_servers.pixel-loom]\n"
            f'command = "{python_exe.replace(chr(92), chr(92) * 2)}"\n'
            'args = ["-m", "pixel_workbench.mcp_server"]\n'
        )
        return {
            "client": "codex",
            "format": "toml",
            "config_toml": toml_block,
            "mcp_servers": {"pixel-loom": server_entry},
        }
    return {
        "client": client,
        "format": "json",
        "config": {"mcpServers": {"pixel-loom": server_entry}},
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description="Pixel Loom — standalone pixel-art CLI & optional live editor bridge")
    parser.add_argument("--live", action="store_true", help="Operate on the running desktop editor via local bridge")
    parser.add_argument("--session", type=Path, default=SESSION, help="Path to local bridge session file")
    commands = parser.add_subparsers(dest="command", required=True)

    # --- Standalone file-first commands ---
    pix = commands.add_parser("pixelize", help="Convert any image into crisp pixel art (standalone)")
    pix.add_argument("input", type=Path)
    pix.add_argument("output", type=Path)
    pix.add_argument("--width", type=int, default=48)
    pix.add_argument("--height", type=int, default=48)
    pix.add_argument("--colors", type=int, default=16)
    pix.add_argument("--palette", help="Built-in palette preset name (e.g. sweetie16, pico8)")
    pix.add_argument("--method", choices=("auto", "area", "nearest", "lanczos"), default="auto")
    pix.add_argument("--dither", choices=("none", "bayer2", "bayer4", "floyd"), default="none")
    pix.add_argument("--fit", choices=("contain", "cover"), default="contain")
    pix.add_argument("--cutout", action="store_true", help="Remove connected border background before pixelizing")
    pix.add_argument("--tolerance", type=int, default=24)
    pix.add_argument("--sharpen", type=float, default=0.0)
    pix.add_argument("--cleanup", action="store_true", help="Remove stray single-pixel noise")
    pix.add_argument("--scale", type=int, default=1, help="Nearest-neighbor output scale (1..16)")
    pix.add_argument("--project", type=Path, help="Also save an editable .pixloom project")

    rnd = commands.add_parser("render", help="Render a JSON op list or scene spec straight to PNG/sheet/GIF/WebP/APNG")
    rnd.add_argument("spec", help="JSON file path or '-' for stdin")
    rnd.add_argument("output", type=Path)
    rnd.add_argument("--width", type=int, default=32)
    rnd.add_argument("--height", type=int, default=32)
    rnd.add_argument("--name", default="Untitled")
    rnd.add_argument("--palette", help="Built-in palette preset name")
    rnd.add_argument("--kind", choices=("png", "sheet", "gif", "webp", "apng"))
    rnd.add_argument("--scale", type=int, default=1)
    rnd.add_argument("--columns", type=int)
    rnd.add_argument("--tag")
    rnd.add_argument("--sheet-format", choices=("native", "aseprite_hash", "aseprite_array", "godot"), default="native")
    rnd.add_argument("--matte", help="Optional opaque #RRGGBB background color for flat/GIF exports")
    rnd.add_argument("--overwrite", action="store_true")
    rnd.add_argument("--save", type=Path, help="Also save an editable .pixloom project")

    drw = commands.add_parser("draw", help="Apply native ops JSON to a .pixloom project (creates if missing with --width/--height)")
    drw.add_argument("project", type=Path)
    drw.add_argument("ops", help="JSON ops file path or '-' for stdin")
    drw.add_argument("--width", type=int)
    drw.add_argument("--height", type=int)
    drw.add_argument("--palette", help="Built-in palette preset when creating a new project")
    drw.add_argument("--label", default="CLI draw")
    drw.add_argument("--output", type=Path, help="Optional PNG preview output path")
    drw.add_argument("--scale", type=int, default=8)

    pal = commands.add_parser("palettes", help="List built-in palettes or generate a hue-shifted shading ramp")
    pal.add_argument("--name", help="Show colors for one palette preset")
    pal.add_argument("--ramp", help="Generate a hue-shifted ramp from #RRGGBB")
    pal.add_argument("--steps", type=int, default=5)

    inf = commands.add_parser("info", help="Inspect layers, frames, tags and palette of a .pixloom file")
    inf.add_argument("project", type=Path)

    val = commands.add_parser("validate", aliases=["audit"], help="Audit pixel-art quality metrics, warnings, and cleanup hints")
    val.add_argument("project", nargs="?", type=Path, help=".pixloom path (omit with --live)")
    val.add_argument("--frame", type=int)

    stp = commands.add_parser("setup", help="Print or install ready-to-use MCP config and AI Skill")
    stp.add_argument("--client", choices=("claude", "cursor", "codex", "antigravity", "generic"), default="generic")
    stp.add_argument("--auto", action="store_true", help="Auto-detect default client config path, back up, and install")
    stp.add_argument("--config", type=Path, help="Optional JSON/TOML config path to write/merge pixel-loom")
    stp.add_argument("--install-skill", type=Path, help="Optional skills directory where pixel-loom/SKILL.md will be installed")

    # --- Dual-mode commands (standalone on .pixloom, or --live on running GUI) ---
    new = commands.add_parser("new", help="Create a new .pixloom project (or new live canvas with --live)")
    new.add_argument("target", help=".pixloom path (standalone) or width (with --live)")
    new.add_argument("a", nargs="?", type=int, help="width (standalone) or height (with --live)")
    new.add_argument("b", nargs="?", type=int, help="height (standalone)")
    new.add_argument("--name", default="Untitled")
    new.add_argument("--palette")

    insp = commands.add_parser("inspect", help="Read exact pixels as an ASCII color grid")
    insp.add_argument("project", nargs="?", type=Path, help=".pixloom path (omit when using --live)")
    insp.add_argument("--rect", nargs=4, type=int, metavar=("X", "Y", "W", "H"))
    insp.add_argument("--region")
    insp.add_argument("--layer")
    insp.add_argument("--frame", type=int)

    prev = commands.add_parser("preview", help="Save an enlarged nearest-neighbor preview PNG")
    prev.add_argument("first", help=".pixloom path (standalone) or output PNG (with --live)")
    prev.add_argument("second", nargs="?", type=Path, help="output PNG (standalone)")
    prev.add_argument("--scale", type=int, default=8)
    prev.add_argument("--frame", type=int)
    prev.add_argument("--layers", help="Comma-separated layer ids/names")
    prev.add_argument("--rect", nargs=4, type=int)
    prev.add_argument("--transparent", action="store_true")
    prev.add_argument("--backdrop", choices=("checker", "dark", "light"), default="checker", help="Preview/contact-sheet backdrop")
    prev.add_argument("--contact-sheet", action="store_true")
    prev.add_argument("--card", action="store_true", help="Render dark showcase card with 1x inset")

    exp = commands.add_parser("export", help="Export PNG, spritesheet (+JSON/TRES), GIF, WebP, or APNG")
    exp.add_argument("first", help=".pixloom path (standalone) or output path (with --live)")
    exp.add_argument("second", nargs="?", type=Path, help="output path (standalone)")
    exp.add_argument("--kind", choices=("png", "sheet", "gif", "webp", "apng"))
    exp.add_argument("--scale", type=int, default=1)
    exp.add_argument("--columns", type=int)
    exp.add_argument("--sheet-format", choices=("native", "aseprite_hash", "aseprite_array", "godot"), default="native")
    exp.add_argument("--tag", help="Export one named animation action")
    exp.add_argument("--layers", help="Comma-separated layer ids/names")
    exp.add_argument("--matte", help="Optional opaque #RRGGBB background color")
    exp.add_argument("--overwrite", action="store_true")

    # --- Live-only bridge commands ---
    commands.add_parser("status", help="[--live] Read live editor state")
    sch = commands.add_parser("schema", help="Print operation catalog or JSON schema")
    sch.add_argument("--operation", help="Specific op name")
    sch.add_argument("--json-schema", action="store_true")
    apl = commands.add_parser("apply", help="[--live] Apply an ops JSON batch to the running editor")
    apl.add_argument("file")
    apl.add_argument("--label", default="AI 绘图")
    apl.add_argument("--revision", type=int)
    apl.add_argument("--document-id")
    for name in ("save", "open", "import"):
        act = commands.add_parser(name, help=f"[--live] {name} file in running editor")
        act.add_argument("path", type=Path)
    commands.add_parser("undo", help="[--live] Undo in running editor")
    commands.add_parser("redo", help="[--live] Redo in running editor")

    args = parser.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        if stream is not None and hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except (OSError, ValueError):
                pass
    try:
        if args.command == "palettes":
            if args.ramp:
                result = {"ok": True, "ramp": hue_shift_ramp(args.ramp, steps=args.steps)}
            elif args.name:
                palettes = list_palettes()
                key = args.name.lower()
                if key not in palettes:
                    raise PixelError(f"Unknown palette {args.name!r}")
                result = {"ok": True, "name": key, **palettes[key]}
            else:
                result = {"ok": True, "palettes": list_palettes()}
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0

        if args.command == "schema":
            result = full_schema() if args.json_schema else guide("overview", args.operation)
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0

        if args.command == "pixelize":
            with Image.open(args.input) as src:
                out_img, palette, meta = pixelize_image(
                    src,
                    integer(args.width, "width", 1, 512),
                    integer(args.height, "height", 1, 512),
                    colors=integer(args.colors, "colors", 2, 64),
                    fit=args.fit,
                    method=args.method,
                    dither=args.dither,
                    palette=args.palette,
                    edge_sharpen=args.sharpen,
                    cleanup=args.cleanup,
                    auto_cutout=args.cutout,
                    cutout_tolerance=args.tolerance,
                )
            scale = integer(args.scale, "scale", 1, 16)
            saved_img = out_img.resize((out_img.width * scale, out_img.height * scale), Image.Resampling.NEAREST) if scale > 1 else out_img
            args.output.parent.mkdir(parents=True, exist_ok=True)
            saved_img.save(args.output, format="PNG")
            if args.project:
                doc = Document(out_img.width, out_img.height, args.input.stem)
                doc.palette = palette
                doc.layers[0].name = "pixelized"
                doc.layers[0].cels[0] = out_img
                doc.save(args.project)
            result = {
                "ok": True,
                "output": str(args.output.resolve()),
                "width": saved_img.width,
                "height": saved_img.height,
                "native_size": [out_img.width, out_img.height],
                "palette": palette,
                **meta,
                **({"project": str(args.project.resolve())} if args.project else {}),
            }
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0

        if args.command == "render":
            spec = _read_json(args.spec)
            if isinstance(spec, list):
                width, height, name, palette_name, ops = args.width, args.height, args.name, args.palette, spec
            elif isinstance(spec, dict):
                width = spec.get("width", args.width)
                height = spec.get("height", args.height)
                name = spec.get("name", args.name)
                palette_name = spec.get("palette", args.palette)
                ops = spec.get("ops", [])
            else:
                raise PixelError("Render spec must be a JSON array of ops or an object with 'ops'")
            doc = Document(width, height, name)
            if palette_name:
                doc.apply([{"op": "palette_preset", "name": palette_name}], label="palette")
            if ops:
                doc.apply(ops, label="render")
            kind = _infer_kind(args.output, args.kind)
            if args.output.exists() and not args.overwrite and kind != "png":
                # Keep seamless re-runs when --overwrite is omitted unless sidecar conflicts; existing render overwrites cleanly
                pass
            result = doc.export(
                args.output,
                kind=kind,
                scale=args.scale,
                columns=args.columns,
                tag=args.tag,
                loop=True,
                sheet_format=args.sheet_format,
                matte=args.matte,
            )
            if args.save:
                doc.save(args.save)
                result["project"] = str(args.save.resolve())
            print(json.dumps({"ok": True, **result, "revision": doc.revision}, ensure_ascii=False, indent=2))
            return 0

        if args.command == "draw":
            data = _read_json(args.ops)
            ops = data["ops"] if isinstance(data, dict) else data
            if args.project.exists():
                doc = Document.open(args.project)
            else:
                if args.width is None or args.height is None:
                    raise PixelError("Project does not exist; pass --width and --height to create it.")
                doc = Document(args.width, args.height, args.project.stem)
                if args.palette:
                    doc.apply([{"op": "palette_preset", "name": args.palette}], label="palette")
            doc.apply(ops, label=args.label)
            doc.save(args.project)
            result = _doc_summary(doc, args.project)
            if args.output:
                args.output.parent.mkdir(parents=True, exist_ok=True)
                doc.preview(scale=args.scale).save(args.output, format="PNG")
                result["preview"] = str(args.output.resolve())
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0

        if args.command == "info":
            doc = Document.open(args.project)
            print(json.dumps(_doc_summary(doc, args.project), ensure_ascii=False, indent=2))
            return 0

        if args.command == "setup":
            import shutil

            info = _mcp_setup_payload(args.client)
            target_cfg = args.config or (_default_client_config(args.client) if args.auto else None)
            info["default_config_path"] = str(_default_client_config(args.client))
            if target_cfg:
                target_cfg = Path(target_cfg)
                target_cfg.parent.mkdir(parents=True, exist_ok=True)
                if target_cfg.exists():
                    backup = target_cfg.with_name(target_cfg.name + ".bak")
                    shutil.copy2(target_cfg, backup)
                    info["backup"] = str(backup.resolve())
                if args.client == "codex" or target_cfg.suffix.lower() == ".toml":
                    prev_text = target_cfg.read_text(encoding="utf-8") if target_cfg.exists() else ""
                    toml_block = info.get("config_toml") or _mcp_setup_payload("codex")["config_toml"]
                    target_cfg.write_text(_upsert_codex_toml(prev_text, toml_block), encoding="utf-8")
                else:
                    raw = target_cfg.read_text(encoding="utf-8").strip() if target_cfg.exists() else ""
                    existing = json.loads(raw) if raw else {}
                    servers = dict(existing.get("mcpServers", {}))
                    servers["pixel-loom"] = info.get("config", {}).get("mcpServers", info.get("mcp_servers", {})).get("pixel-loom")
                    existing["mcpServers"] = servers
                    target_cfg.write_text(json.dumps(existing, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
                info["written_config"] = str(target_cfg.resolve())
            if args.install_skill:
                skill_src = Path(__file__).resolve().parent.parent / "skills" / "pixel-loom" / "SKILL.md"
                dest = args.install_skill / "pixel-loom" / "SKILL.md"
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(skill_src, dest)
                info["installed_skill"] = str(dest.resolve())
            print(json.dumps({"ok": True, **info}, ensure_ascii=False, indent=2))
            return 0

        if not args.live and args.command in ("validate", "audit"):
            if not args.project:
                raise PixelError("Supply a .pixloom project path (or pass --live)")
            doc = Document.open(args.project)
            report = audit_pixel_art(doc, frame=args.frame)
            print(json.dumps({"ok": True, "project": str(args.project.resolve()), **report}, ensure_ascii=False, indent=2))
            return 0

        # --- Dual-mode standalone vs --live ---
        if not args.live and args.command in ("new", "inspect", "preview", "export"):
            if args.command == "new":
                if args.a is None or args.b is None:
                    raise PixelError("Standalone usage: new <project.pixloom> <width> <height>")
                doc = Document(args.a, args.b, args.name)
                if args.palette:
                    doc.apply([{"op": "palette_preset", "name": args.palette}], label="palette")
                    doc.undo_stack.clear()
                    doc.revision = 0
                target = Path(args.target)
                doc.save(target)
                print(json.dumps(_doc_summary(doc, target), ensure_ascii=False, indent=2))
                return 0
            if args.command == "inspect":
                if not args.project:
                    raise PixelError("Supply a .pixloom project path (or pass --live)")
                doc = Document.open(args.project)
                print(json.dumps(doc.inspect(args.rect, args.layer, args.frame, args.region), ensure_ascii=False, indent=2))
                return 0
            if args.command == "preview":
                if args.second is None:
                    raise PixelError("Standalone usage: preview <project.pixloom> <output.png>")
                doc = Document.open(Path(args.first))
                layers = [s.strip() for s in args.layers.split(",") if s.strip()] if args.layers else None
                if args.card:
                    img = _render_preview_card(doc, frame=args.frame, scale=args.scale, layers=layers)
                elif args.contact_sheet:
                    img = doc.contact_sheet(scale=min(8, args.scale), backdrop=args.backdrop)
                else:
                    img = doc.preview(
                        frame=args.frame,
                        scale=args.scale,
                        rect=args.rect,
                        checker=not args.transparent,
                        layers=layers,
                        backdrop="transparent" if args.transparent else args.backdrop,
                    )
                args.second.parent.mkdir(parents=True, exist_ok=True)
                img.save(args.second, format="PNG")
                print(json.dumps({"ok": True, "path": str(args.second.resolve()), "width": img.width, "height": img.height}, ensure_ascii=False, indent=2))
                return 0
            if args.command == "export":
                if args.second is None:
                    raise PixelError("Standalone usage: export <project.pixloom> <output>")
                doc = _apply_layer_filter(Document.open(Path(args.first)), args.layers)
                kind = _infer_kind(args.second, args.kind)
                res = doc.export(
                    args.second,
                    kind=kind,
                    scale=args.scale,
                    columns=args.columns,
                    tag=args.tag,
                    loop=True,
                    sheet_format=args.sheet_format,
                    matte=args.matte,
                )
                print(json.dumps({"ok": True, **res}, ensure_ascii=False, indent=2))
                return 0

        # --- Live bridge commands ---
        client = Client(args.session)
        if args.command == "status":
            result = client.request("/state")
        elif args.command in ("validate", "audit"):
            result = client.request("/audit", query={"frame": args.frame} if args.frame is not None else None)
        elif args.command == "apply":
            data = _read_json(args.file)
            payload = {"ops": data, "label": args.label} if isinstance(data, list) else data
            payload.setdefault("label", args.label)
            result = client.mutate("/command", payload, args.revision, args.document_id)
        elif args.command == "inspect":
            result = client.request("/inspect", query={
                "rect": ",".join(map(str, args.rect)) if args.rect else None,
                "region": args.region,
                "layer": args.layer,
                "frame": args.frame,
            })
        elif args.command == "preview":
            out_path = args.second or Path(args.first)
            data = client.request("/preview.png", query={
                "scale": args.scale,
                "frame": args.frame,
                "rect": ",".join(map(str, args.rect)) if args.rect else None,
                "checker": 0 if args.transparent else 1,
                "layers": json.dumps([s.strip() for s in args.layers.split(",") if s.strip()]) if args.layers else None,
            })
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_bytes(data)
            result = {"ok": True, "path": str(out_path.resolve())}
        elif args.command == "export":
            out_path = args.second or Path(args.first)
            kind = _infer_kind(out_path, args.kind)
            layers = [s.strip() for s in args.layers.split(",") if s.strip()] if args.layers else None
            result = client.mutate("/export", {
                "path": str(out_path.resolve()),
                "kind": kind,
                "scale": args.scale,
                "columns": args.columns,
                "sheet_format": args.sheet_format,
                "tag": args.tag,
                "layers": layers,
                "matte": args.matte,
                "overwrite": args.overwrite,
            })
        elif args.command in ("save", "open", "import"):
            result = client.mutate("/" + args.command, {"path": str(args.path.resolve())})
        elif args.command == "new":
            width = int(args.target)
            height = int(args.a) if args.a is not None else width
            payload = {"width": width, "height": height, "name": args.name}
            if args.palette:
                payload["palette"] = args.palette
            result = client.mutate("/new", payload)
        else:
            result = client.mutate("/" + args.command)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except (RuntimeError, ValueError, OSError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
