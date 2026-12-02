# Pixel Loom

In the complete handoff, read `../README.md` first. In a standalone source archive, read this directory's `README.md`.
Do not add personal artwork, tokens, client settings, caches or build outputs to the repository.

## Development

- Run from this source directory (`project/`, containing `pyproject.toml`) with `.venv\Scripts\python.exe`. Install with `python -m pip install -e .`.
- Pixel Loom is a headless-first pixel-art MCP server, standalone CLI, and Tkinter desktop editor sharing the `Document` / `DocumentService` model.
- Core pixel algorithms (OKLab quantization, alpha-premultiplied area downsampling, pixel-grid detection, Bayer/Floyd dithering, curated palettes, hue-shifted ramps, layer blend modes, auto-shading, selective outline, cleanup, RotSprite rotation) live in `pixel_workbench/pixel_art.py`.
- Keep operation validation, JSON Schema and MCP argument types synchronized in `pixel_workbench/operations.py`; regenerate `docs/operations.schema.json` when adding or changing operations.
- Validate changes from `project/` with:
  - `.\.venv\Scripts\python.exe -m unittest discover -s tests -v`
  - `.\.venv\Scripts\python.exe -m tests.gui_smoke`
  - `.\.venv\Scripts\python.exe -m tests.gui_editing_smoke`
  - `.\.venv\Scripts\python.exe tools/build_release.py --check`
- Keep stdout protocol-clean in MCP entry points. Never print tokens or local client settings.
- Store runtime state in the per-user data directory (`paths.py`). Never rely on the source checkout being writable.
