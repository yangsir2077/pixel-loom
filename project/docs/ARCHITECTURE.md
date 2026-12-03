# Architecture (0.8.1)

`Document` (`model.py`) stores full-canvas RGBA cels per layer and frame. Edits clone validated state, execute an atomic batch, and commit a single undo step. Strict palette locking is disabled by default (`strict_palette = False`) so arbitrary `#RRGGBB` / `#RRGGBBAA` colors work immediately while syncing the project palette; strict mode remains opt-in via `palette_lock`.

`pixel_art.py` provides the core pure-local pixel-art algorithms:
- Curated pixel palettes (`default`, `pico8`, `sweetie16`, `dawnbringer16`, `endesga32`, `gameboy`, `grayscale8`, `pastel16`, `resurrect64`) and HSV/OKLab `hue_shift_ramp`.
- High-quality `pixelize_image`: optional connected background cutout, periodic pixel-grid detection (`detect_pixel_grid`), alpha-premultiplied area downsampling (eliminating dark/white edge halos), deterministic OKLab K-Means++ quantization, Bayer 2×2/4×4 and Floyd-Steinberg dithering, and single-pixel despeckle.
- Native drawing helpers: `blend_layers` (`normal`, `multiply`, `screen`, `overlay`, `add`), Bayer-dithered `draw_gradient`, directional `apply_auto_shade`, `apply_outline` (`outer`, `inner`, `selective`), `cleanup_pixels` (despeckle + L-jaggy trimming), and 3× `rotsprite_rotate`.

`operations.py` is the single source of truth for JSON Schema validation (`Draft202012Validator`), focused help, and Pydantic discriminated MCP schemas.

`DocumentService` (`service.py`) manages workspace paths, revisions, request-id idempotency, recovery autosave, project library iterations, image pixelization, and direct PNG / spritesheet (native, Aseprite hash/array, Godot 4 SpriteFrames) / GIF exports without blocking review gates. Legacy `.pixloom` v1/v2 metadata fields are preserved on round-trip via `_legacy_metadata`.

## Transports & Entrypoints

- **Headless-first MCP (`mcp_server.py`)**: Exposes 9 focused tools over stdio (`mcp` SDK). Checks for a running desktop editor session via `live_client()`; if none is running (or `PIXEL_LOOM_HEADLESS=1`), executes directly against an in-process headless `DocumentService` without spawning subprocesses or COM objects.
- **Standalone CLI (`cli.py`)**: Operates directly on local images and `.pixloom` files (`pixelize`, `render`, `draw`, `new`, `preview`, `inspect`, `export`, `info`, `palettes`), with `--live` available to target a running desktop editor.
- **Pixel Loom Studio (`web_studio.py`, `studio_ui/`)**: Modern zero-external-dependency HTML5/CSS/JS desktop workbench sharing the same `DocumentService` and loopback `Bridge` (`bridge.py`).

## Limits

Canvas sides: 1–512 pixels. Layers: 64. Frames: 256. Total cel pixels: 8M. History: 40 steps. Preview/contact images: 4M output pixels. Exports: 16M output pixels.
