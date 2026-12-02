# Pixel Loom

Read `README.md` first.
- Core source, tests and developer commands live in `project/`; follow `project/AGENTS.md` and run commands from `project/`.
- MCP runs headless-first with 9 focused tools (`pixel_canvas`, `pixel_draw`, `pixel_pixelize`, `pixel_preview`, `pixel_inspect`, `pixel_export`, `pixel_palettes`, `pixel_validate`, `pixel_help`) and auto-attaches to a running desktop editor when present.
- Standalone CLI (`pixel-loom-cli` / `python -m pixel_workbench.cli`) operates directly on images and `.pixloom` files without needing a background editor.
- Keep temporary test outputs, logs, private artwork, tokens, caches and build outputs out of this delivery.
