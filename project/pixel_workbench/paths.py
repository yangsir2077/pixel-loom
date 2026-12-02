"""Install-location-independent application and workspace paths."""
from __future__ import annotations

import json
import os
from pathlib import Path
import sys

PACKAGE = Path(__file__).resolve().parent
SOURCE_ROOT = PACKAGE.parent


def user_data_dir():
    override = os.environ.get("PIXEL_LOOM_HOME")
    if override:
        return Path(override).expanduser().resolve()
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA", str(Path.home() / "AppData" / "Local")))
        return base / "PixelLoom"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "PixelLoom"
    return Path(os.environ.get("XDG_DATA_HOME", str(Path.home() / ".local" / "share"))) / "pixel-loom"


DATA_HOME = user_data_dir()
RUNTIME = DATA_HOME / "runtime"
SESSION = RUNTIME / "session.json"
DEFAULT_WORKSPACE = (DATA_HOME / "workspace").resolve()


def workspace_config_path(runtime=None) -> Path:
    return Path(runtime or RUNTIME).resolve() / "workspace-config.json"


def load_workspace_override(runtime=None) -> Path | None:
    cfg = workspace_config_path(runtime)
    if not cfg.is_file():
        return None
    try:
        raw = json.loads(cfg.read_text(encoding="utf-8"))
        val = raw.get("workspace") if isinstance(raw, dict) else None
        if isinstance(val, str) and val.strip():
            return Path(val).expanduser().resolve()
    except (OSError, ValueError):
        pass
    return None


def save_workspace_override(path, runtime=None) -> Path:
    rt = Path(runtime or RUNTIME).resolve()
    rt.mkdir(parents=True, exist_ok=True)
    cfg = workspace_config_path(rt)
    if path is None:
        cfg.unlink(missing_ok=True)
        target = (rt.parent / "workspace").resolve()
    else:
        target = Path(path).expanduser().resolve()
        tmp = cfg.with_suffix(".tmp")
        tmp.write_text(json.dumps({"workspace": str(target)}, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(cfg)
    for sub in (target, target / "projects", target / "exports"):
        sub.mkdir(parents=True, exist_ok=True)
    return target


def resolve_initial_workspace() -> Path:
    env_ws = os.environ.get("PIXEL_LOOM_WORKSPACE")
    if env_ws:
        return Path(env_ws).expanduser().resolve()
    override = load_workspace_override(RUNTIME)
    return override if override is not None else DEFAULT_WORKSPACE


WORKSPACE = resolve_initial_workspace()


def prepare():
    for path in (DATA_HOME, RUNTIME, WORKSPACE, WORKSPACE / "projects", WORKSPACE / "exports", RUNTIME / "recovery"):
        path.mkdir(parents=True, exist_ok=True)


def resolve_workspace_path(value):
    path = Path(value).expanduser()
    return (path if path.is_absolute() else WORKSPACE / path).resolve()


def description():
    return {
        "workspace": str(WORKSPACE),
        "default_workspace": str(DEFAULT_WORKSPACE),
        "is_custom_workspace": load_workspace_override(RUNTIME) is not None,
        "projects": str(WORKSPACE / "projects"),
        "exports": str(WORKSPACE / "exports"),
        "recovery": str(RUNTIME / "recovery"),
        "data_home": str(DATA_HOME),
    }
