---
name: pixel-loom
description: Draw, pixelize, edit and export layered pixel art and frame animations through Pixel Loom MCP or CLI. Use when creating sprites, pixelizing images, editing layers/frames, or exporting PNG/GIF/spritesheets.
---

# Pixel Loom (0.8.0)

Pixel Loom runs headless out of the box and auto-syncs with the desktop editor when open.
Strict palette lock is OFF by default: pass any `#RRGGBB` / `#RRGGBBAA` color or load a curated palette preset.

## Core 9 MCP Tools

1. `pixel_canvas(action=...)`: `status`, `new` (supports `width`, `height`, `palette="sweetie16"`), `open`, `save`, `import`, `list`, `fork`, `switch`, `undo`, `redo`.
2. `pixel_draw(ops=[...])`: Atomic batch of native ops. Returns preview PNG automatically.
   - Drawing: `pixel`, `pixels` (`[[x, y, color], ...]`), `stroke`, `line`, `rect`, `ellipse`, `polygon`, `bezier`, `fill`, `stamp`, `gradient` (`none`/`step`/`bayer2`/`bayer4` + `center`/`radius`), `auto_shade`, `rim_light` (`inner_edge`/`outer_edge`/`cavity_rim` with radial falloff), `outline` (`outer`/`inner`/`selective`), `cleanup` (`despeckle`/`dejag`), `dither`, `replace`, `clear`.
   - Symmetry & clipping: paint ops accept `symmetry="x"|"y"|"xy"`, `clip`, and `clip_layer`.
   - Structure & animation: `layer_add`, `layer_set` (supports `blend_mode`: `normal`/`multiply`/`screen`/`overlay`/`add`), `layer_move`, `layer_duplicate`, `layer_merge_down`, `split_layers` (`by_luminance`/`by_color`/`by_components`), `frame_add`, `frame_set`, `frame_duplicate_range`, composable `animate_fx` (`bob`/`shake`/`swing` with `pivot`/`pulse_glow` with `expand`/`flicker`/`particles` with `sparkle`/`squash_stretch`), `tag_set`, `region_transform` (supports `kind="rotate"`, `angle=...`), `region_copy`, `canvas_resize`, `sprite_scale`.
   - Palettes: `palette_preset`, `palette_ramp`, `palette_add`, `palette_set`, `palette_lock`, `ramp_swap` (OKLab multi-frame recolor).
3. `pixel_pixelize(path, width=48, height=48, colors=16, ...)`: One-shot image-to-pixel conversion with auto pixel-grid detection, halo-free alpha downsampling, OKLab quantization, Bayer/Floyd dithering, optional `palette_preset`, `auto_cutout=True`, and `cleanup=True`.
4. `pixel_preview(view="frame"|"contact_sheet", ...)`: Nearest-neighbor preview, isolated `layers=[...]`, `rect` zoom, or frame contact sheet.
5. `pixel_inspect(...)`: Exact ASCII pixel grid + color legend (up to 128×128).
6. `pixel_export(path, kind="png"|"sheet"|"gif"|"webp"|"apng", matte=...)`: Direct export to PNG, spritesheet (`native`/`aseprite_hash`/`aseprite_array`/`godot`), GIF (with optional opaque `--matte`), lossless RGBA animated WebP, or APNG.
7. `pixel_palettes(name=..., ramp_color=..., steps=5)`: Browse built-in curated palettes or compute hue-shifted shading ramps.
8. `pixel_validate(ops=..., comparison=True)`: Run FX-aware pixel-art quality audit (`score`, `warnings`, `orphan_pixels`, `unique_colors`) or dry-run `ops` with Before/After/Diff.
9. `pixel_help(topic="overview", operation="...")`: Get exact JSON Schema and runnable example for any op.

## Standalone CLI

Works without any background editor:
- `pixel-loom-cli setup --client codex|claude|cursor|antigravity --auto`
- `pixel-loom-cli pixelize in.png out.png --width 48 --height 48 --palette sweetie16 --dither bayer4 --cleanup`
- `pixel-loom-cli render ops.json out.webp --width 32 --height 32 --palette pico8 --scale 8 --overwrite`
- `pixel-loom-cli validate work.pixloom`
- `pixel-loom-cli preview work.pixloom card.png --card --scale 8`
- `pixel-loom-cli preview work.pixloom sheet.png --contact-sheet --backdrop dark`
- `pixel-loom-cli palettes --ramp "#3978a8ff" --steps 5`
