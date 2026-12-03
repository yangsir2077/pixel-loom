"""Pixel Loom Studio — modern local web workbench hosted over DocumentService & Bridge."""
from __future__ import annotations

import base64
import hashlib
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
import mimetypes
import os
from pathlib import Path
import secrets
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from urllib.parse import parse_qs, quote, unquote, urlparse
import webbrowser

from PIL import Image

from . import __version__
from .bridge import Bridge
from .messages import user_error
from .model import Document, Layer, MAX_PROJECT_BYTES, PixelError, atomic_json, integer
from .paths import RUNTIME, WORKSPACE, load_workspace_override, prepare, save_workspace_override
from .pixel_art import audit_pixel_art, list_palettes
from .service import DocumentService, JSON_TYPE, png_bytes
from .sheet_export import check_sidecars, export_paths
from .updates import check_update_status, load_update_prefs, save_update_prefs
from .workflows import symmetric_ops

def _exec_tk_picker_dialog(cfg: dict) -> str:
    """Open native OS file/directory picker dialog and return chosen path (or empty string)."""
    import tkinter as tk
    from tkinter import filedialog

    root = tk.Tk()
    root.withdraw()
    try:
        root.attributes("-topmost", True)
    except Exception:
        pass
    try:
        kind = cfg.get("kind")
        if kind == "directory":
            out = filedialog.askdirectory(title=cfg.get("title") or "选择文件夹", initialdir=cfg.get("initialdir") or None)
        elif kind == "open_project":
            out = filedialog.askopenfilename(
                title=cfg.get("title") or "打开 Pixel Loom 工程",
                initialdir=cfg.get("initialdir") or None,
                filetypes=cfg.get("filetypes") or [("Pixel Loom 工程", "*.pixloom"), ("所有文件", "*.*")],
            )
        else:
            out = filedialog.asksaveasfilename(
                title=cfg.get("title") or "选择保存位置",
                initialdir=cfg.get("initialdir") or None,
                initialfile=cfg.get("initialfile") or "",
                defaultextension=cfg.get("defaultextension") or "",
                filetypes=cfg.get("filetypes") or [("所有文件", "*.*")],
            )
    finally:
        root.destroy()
    return out or ""


def run_native_picker_inline(spec_json: str) -> None:
    """Entrypoint helper for frozen builds (`--pick-dialog`) where `-c` is unavailable."""
    cfg = json.loads(spec_json)
    chosen = _exec_tk_picker_dialog(cfg)
    out_file = cfg.get("output_file")
    if out_file:
        Path(out_file).write_text(chosen, encoding="utf-8")
    elif sys.stdout is not None and hasattr(sys.stdout, "buffer"):
        sys.stdout.buffer.write(chosen.encode("utf-8"))


_TK_PICKER_SCRIPT = """
import json, sys, tkinter as tk
from tkinter import filedialog
cfg = json.loads(sys.argv[1])
root = tk.Tk()
root.withdraw()
try:
    root.attributes("-topmost", True)
except Exception:
    pass
kind = cfg.get("kind")
if kind == "directory":
    out = filedialog.askdirectory(title=cfg.get("title") or "选择文件夹", initialdir=cfg.get("initialdir") or None)
elif kind == "open_project":
    out = filedialog.askopenfilename(
        title=cfg.get("title") or "打开 Pixel Loom 工程",
        initialdir=cfg.get("initialdir") or None,
        filetypes=cfg.get("filetypes") or [("Pixel Loom 工程", "*.pixloom"), ("所有文件", "*.*")],
    )
else:
    out = filedialog.asksaveasfilename(
        title=cfg.get("title") or "选择保存位置",
        initialdir=cfg.get("initialdir") or None,
        initialfile=cfg.get("initialfile") or "",
        defaultextension=cfg.get("defaultextension") or "",
        filetypes=cfg.get("filetypes") or [("所有文件", "*.*")],
    )
root.destroy()
sys.stdout.buffer.write((out or "").encode("utf-8"))
""".strip()


def pick_native_path(kind: str, *, title: str = "", initialdir: str = "", initialfile: str = "", defaultextension: str = "", filetypes=None) -> str | None:
    """Launch an isolated lightweight OS native file/folder dialog without blocking Tk threads."""
    spec = {
        "kind": kind,
        "title": title,
        "initialdir": initialdir,
        "initialfile": initialfile,
        "defaultextension": defaultextension,
        "filetypes": filetypes,
    }
    creation = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    env = {**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}
    if getattr(sys, "frozen", False):
        fd, tmp_name = tempfile.mkstemp(prefix="pixloom-pick-", suffix=".txt")
        os.close(fd)
        tmp_path = Path(tmp_name)
        try:
            spec["output_file"] = str(tmp_path)
            res = subprocess.run(
                [sys.executable, "--pick-dialog", json.dumps(spec, ensure_ascii=False)],
                capture_output=True,
                timeout=180,
                creationflags=creation,
                env=env,
            )
            if res.returncode != 0 or not tmp_path.is_file():
                return None
            chosen = tmp_path.read_text(encoding="utf-8").strip()
            return chosen or None
        finally:
            tmp_path.unlink(missing_ok=True)
    res = subprocess.run(
        [sys.executable, "-c", _TK_PICKER_SCRIPT, json.dumps(spec, ensure_ascii=False)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=180,
        creationflags=creation,
        env=env,
    )
    if res.returncode != 0:
        return None
    chosen = res.stdout.strip()
    return chosen or None


def reveal_in_explorer(target: Path) -> bool:
    """Open OS file manager at folder or highlight exported/project file."""
    resolved = Path(target).resolve()
    try:
        if os.name == "nt":
            if resolved.is_file():
                subprocess.Popen(["explorer.exe", "/select,", str(resolved)])
            else:
                os.startfile(str(resolved))
            return True
        opener = "open" if sys.platform == "darwin" else "xdg-open"
        subprocess.Popen([opener, str(resolved.parent if resolved.is_file() else resolved)])
        return True
    except OSError:
        return False

STUDIO_UI_DIR = Path(__file__).resolve().parent / "studio_ui"
MAX_BODY_BYTES = 64_000_000
_BUILD_HASH_FILES = ("web_studio.py", "paths.py", "updates.py", "service.py", "model.py")


def studio_build_id() -> str:
    """Deterministic build fingerprint of core Studio backend modules on disk."""
    base = Path(__file__).resolve().parent
    h = hashlib.sha256()
    h.update(__version__.encode("utf-8"))
    for rel in _BUILD_HASH_FILES:
        p = base / rel
        if p.is_file():
            h.update(rel.encode("utf-8"))
            h.update(p.read_bytes())
    return h.hexdigest()[:16]


STUDIO_BUILD_ID = studio_build_id()

CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".webp": "image/webp",
    ".gif": "image/gif",
    ".json": "application/json; charset=utf-8",
}


def find_app_browser() -> str | None:
    """Locate Edge or Chrome on Windows/macOS/Linux for chromeless --app mode."""
    candidates = []
    if os.name == "nt":
        for env_key in ("PROGRAMFILES(X86)", "PROGRAMFILES", "LOCALAPPDATA"):
            base = os.environ.get(env_key)
            if base:
                candidates.append(Path(base) / "Microsoft" / "Edge" / "Application" / "msedge.exe")
                candidates.append(Path(base) / "Google" / "Chrome" / "Application" / "chrome.exe")
        for drive_path in (
            Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"),
            Path(r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"),
            Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe"),
        ):
            candidates.append(drive_path)
    elif sys.platform == "darwin":
        candidates.extend([
            Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"),
            Path("/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"),
        ])
    else:
        for cmd in ("google-chrome", "chromium", "chromium-browser", "microsoft-edge"):
            found = shutil.which(cmd)
            if found:
                return found
    for path in candidates:
        if path.is_file():
            return str(path)
    return None


def open_studio_window(url: str, runtime_dir: Path | None = None) -> bool:
    """Open the Studio URL in an isolated frameless app window if Edge/Chrome exists."""
    browser = find_app_browser()
    profile_dir = (Path(runtime_dir or RUNTIME) / "studio-profile").resolve()
    profile_dir.mkdir(parents=True, exist_ok=True)
    if browser:
        args = [
            browser,
            f"--app={url}",
            "--window-size=1440,900",
            f"--user-data-dir={profile_dir}",
            "--no-first-run",
            "--no-default-browser-check",
        ]
        try:
            creation = 0
            if os.name == "nt":
                creation = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
            subprocess.Popen(
                args,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=creation,
            )
            return True
        except OSError:
            pass
    try:
        return webbrowser.open(url)
    except Exception:
        return False


def _load_initial_document(project: str | Path | None, runtime_dir: Path) -> tuple[Document, Path | None]:
    if project:
        target = Path(project).expanduser().resolve()
        return Document.open(target), target
    last_file = runtime_dir / "last-project.json"
    if last_file.exists():
        try:
            candidate = json.loads(last_file.read_text(encoding="utf-8")).get("path")
            if candidate and Path(candidate).is_file():
                target = Path(candidate).resolve()
                return Document.open(target), target
        except (OSError, ValueError, KeyError, PixelError):
            pass
    return Document(48, 48, "Untitled"), None


class StudioServer:
    """Local HTTP backend uniting Web Studio UI, DocumentService, and live MCP Bridge."""

    def __init__(
        self,
        *,
        doc: Document | None = None,
        project: str | Path | None = None,
        workspace: str | Path | None = None,
        runtime: str | Path | None = None,
        port: int = 0,
        enable_bridge: bool = True,
    ):
        self.runtime = Path(runtime or RUNTIME).resolve()
        self.workspace = Path(workspace or WORKSPACE).resolve()
        for folder in (self.workspace / "projects", self.workspace / "exports", self.runtime / "recovery"):
            folder.mkdir(parents=True, exist_ok=True)

        self.lock = threading.RLock()
        if doc is not None:
            initial_doc, initial_path = doc, None
        else:
            initial_doc, initial_path = _load_initial_document(project, self.runtime)

        self.service = DocumentService(initial_doc, workspace=self.workspace, runtime=self.runtime, mode="studio")
        if initial_path is not None:
            self.service.path = initial_path
            self.service.saved_fingerprint = initial_doc.fingerprint()
            self.service.remember_path()

        self.studio_token = secrets.token_urlsafe(32)
        self.studio_path = self.runtime / "studio.json"
        self.bridge = Bridge(session_path=self.runtime / "session.json") if enable_bridge else None
        self.default_workspace = (self.runtime.parent / "workspace").resolve()
        self._last_export_path: Path | None = None
        self._audit_cache: dict[str, object] = {"key": None, "score": 100}
        self._stop_event = threading.Event()
        self._closed = False

        owner = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *args):
                pass

            def _send(self, status: int, body: bytes | str | dict, content_type: str = JSON_TYPE, extra_headers: dict | None = None):
                if isinstance(body, dict):
                    raw = json.dumps(body, ensure_ascii=False).encode("utf-8")
                elif isinstance(body, str):
                    raw = body.encode("utf-8")
                else:
                    raw = body
                try:
                    self.send_response(status)
                    self.send_header("Content-Type", content_type)
                    self.send_header("Content-Length", str(len(raw)))
                    self.send_header("Cache-Control", "no-store")
                    self.send_header("X-Content-Type-Options", "nosniff")
                    if status >= 400:
                        self.send_header("Connection", "close")
                        self.close_connection = True
                    if extra_headers:
                        for k, v in extra_headers.items():
                            self.send_header(k, v)
                    self.end_headers()
                    self.wfile.write(raw)
                except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                    pass

            def _allowed_origin(self) -> bool:
                origin = self.headers.get("Origin")
                if not origin:
                    return True
                return origin in (owner.url, f"http://localhost:{owner.port}")

            def _check_auth(self, query: dict, *, allow_query: bool = False) -> bool:
                header_tok = self.headers.get("X-Studio-Token", "")
                if header_tok and hmac.compare_digest(header_tok, owner.studio_token):
                    return True
                if allow_query:
                    q_tok = (query.get("token") or [""])[0]
                    if q_tok and hmac.compare_digest(q_tok, owner.studio_token):
                        return True
                return False

            def _read_json(self) -> dict:
                try:
                    size = int(self.headers.get("Content-Length", "0"))
                except ValueError:
                    raise PixelError("Invalid Content-Length")
                if not 0 <= size <= MAX_BODY_BYTES:
                    raise PixelError("Request body too large")
                if size == 0:
                    return {}
                raw = self.rfile.read(size)
                data = json.loads(raw.decode("utf-8-sig"))
                if not isinstance(data, dict):
                    raise PixelError("Request body must be a JSON object")
                return data

            def do_GET(self):
                parsed = urlparse(self.path)
                query = parse_qs(parsed.query)
                if not self._allowed_origin():
                    self._send(403, {"ok": False, "error": "Cross-origin access forbidden"})
                    return

                if parsed.path == "/health" or parsed.path == "/api/health":
                    self._send(200, {"ok": True, "app": "Pixel Loom Studio", "version": __version__, "build_id": STUDIO_BUILD_ID})
                    return

                if parsed.path in ("/", "/index.html"):
                    html_file = STUDIO_UI_DIR / "index.html"
                    if not html_file.is_file():
                        self._send(500, {"ok": False, "error": "Studio UI assets missing"})
                        return
                    html = html_file.read_text(encoding="utf-8")
                    html = html.replace("{{STUDIO_TOKEN}}", owner.studio_token)
                    html = html.replace("{{APP_VERSION}}", __version__)
                    self._send(200, html, CONTENT_TYPES[".html"])
                    return

                if parsed.path.startswith("/assets/"):
                    rel = unquote(parsed.path[len("/assets/"):]).lstrip("/")
                    target = (STUDIO_UI_DIR / rel).resolve()
                    if not target.is_relative_to(STUDIO_UI_DIR.resolve()) or not target.is_file():
                        self._send(404, {"ok": False, "error": "Asset not found"})
                        return
                    ctype = CONTENT_TYPES.get(target.suffix.lower()) or mimetypes.guess_type(target.name)[0] or "application/octet-stream"
                    self._send(200, target.read_bytes(), ctype)
                    return

                if parsed.path in ("/api/frame.png", "/api/export-download"):
                    if not self._check_auth(query, allow_query=True):
                        self._send(401, {"ok": False, "error": "Invalid or missing studio token"})
                        return
                elif parsed.path.startswith("/api/"):
                    if not self._check_auth(query, allow_query=False):
                        self._send(401, {"ok": False, "error": "Invalid or missing studio token"})
                        return
                else:
                    self._send(404, {"ok": False, "error": "Not found"})
                    return

                try:
                    self._handle_api_get(parsed.path, query)
                except Exception as exc:
                    self._send_error(exc)

            def _handle_api_get(self, path: str, query: dict):
                qval = lambda k, d=None: query.get(k, [d])[0]
                if path == "/api/updates":
                    data = check_update_status(owner.runtime, force=(qval("force", "0") == "1"))
                    self._send(200, data)
                    return
                with owner.lock:
                    if path == "/api/state":
                        if qval("if_revision") is not None and qval("document_id") == owner.service.doc.id:
                            try:
                                if int(qval("if_revision")) == owner.service.doc.revision:
                                    self._send(200, {
                                        "ok": True,
                                        "unchanged": True,
                                        "document_id": owner.service.doc.id,
                                        "revision": owner.service.doc.revision,
                                    })
                                    return
                            except ValueError:
                                pass
                        self._send(200, owner.enriched_state())
                        return

                    if path == "/api/frame.png":
                        doc = owner.service.doc
                        frame = integer(int(qval("frame", doc.active_frame)), "frame", 0, len(doc.durations) - 1)
                        scale = integer(int(qval("scale", 1)), "scale", 1, 32)
                        checker_flag = qval("checker", "0") == "1"
                        layer_id = qval("layer")
                        layers = [layer_id] if layer_id else None
                        image = doc.preview(frame=frame, scale=scale, checker=checker_flag, layers=layers)
                        self._send(200, png_bytes(image), "image/png")
                        return

                    if path == "/api/export-download":
                        req_path = qval("path", "")
                        if not req_path:
                            raise PixelError("path query parameter is required")
                        exports_root = (owner.workspace / "exports").resolve()
                        candidate = Path(req_path)
                        target = (candidate if candidate.is_absolute() else exports_root / candidate).resolve()
                        is_last = owner._last_export_path is not None and target == owner._last_export_path.resolve()
                        if (not target.is_relative_to(exports_root) and not is_last) or not target.is_file():
                            raise PixelError("Export file not found in workspace exports directory", code="NOT_FOUND")
                        ctype = CONTENT_TYPES.get(target.suffix.lower()) or "application/octet-stream"
                        ascii_name = "".join(ch if 32 <= ord(ch) < 127 and ch not in '"\\;' else "_" for ch in target.name).strip("_") or f"export{target.suffix or '.bin'}"
                        disposition = f'attachment; filename="{ascii_name}"; filename*=UTF-8\'\'{quote(target.name)}'
                        self._send(
                            200,
                            target.read_bytes(),
                            ctype,
                            {"Content-Disposition": disposition},
                        )
                        return

                    if path == "/api/audit":
                        data, _ = owner.service.dispatch("GET", "/audit", query=query)
                        self._send(200, data)
                        return

                    if path == "/api/palettes":
                        data, _ = owner.service.dispatch("GET", "/palettes", query=query)
                        self._send(200, data)
                        return

                    if path == "/api/merge-candidates":
                        doc = owner.service.doc
                        cur_norm = os.path.normcase(str(Path(owner.service.path).resolve())) if owner.service.path else None
                        seen = set()
                        candidates = []

                        def _add_candidate(raw_path, meta=None):
                            try:
                                resolved = Path(raw_path).resolve()
                            except OSError:
                                return
                            norm = os.path.normcase(str(resolved))
                            if cur_norm and norm == cur_norm:
                                return
                            if norm in seen or not resolved.is_file():
                                return
                            seen.add(norm)
                            if meta and meta.get("width") is not None and meta.get("height") is not None:
                                w, h = int(meta["width"]), int(meta["height"])
                                name = meta.get("name") or resolved.stem
                                frames = int(meta.get("frames") or 1)
                            else:
                                try:
                                    if resolved.stat().st_size > MAX_PROJECT_BYTES:
                                        return
                                    raw_obj = json.loads(resolved.read_text(encoding="utf-8-sig"))
                                    w = int(raw_obj["width"])
                                    h = int(raw_obj["height"])
                                    name = str(raw_obj.get("name") or resolved.stem)
                                    durs = raw_obj.get("durations") or [100]
                                    frames = max(1, len(durs))
                                except (OSError, ValueError, KeyError, TypeError):
                                    return
                            if w == doc.width and h == doc.height:
                                candidates.append({
                                    "path": str(resolved),
                                    "name": name,
                                    "width": w,
                                    "height": h,
                                    "frames": frames,
                                })

                        for item in owner.service.projects.listing(owner.service.path, page=0, limit=100):
                            if item.get("available") and item.get("path"):
                                _add_candidate(item["path"], item)

                        scan_dirs = [owner.workspace / "projects"]
                        if owner.service.path and owner.service.path.parent != (owner.workspace / "projects"):
                            scan_dirs.append(owner.service.path.parent)
                        for sdir in scan_dirs:
                            if not sdir.is_dir():
                                continue
                            try:
                                disk_files = sorted(
                                    (fp for fp in sdir.glob("*.pixloom") if fp.is_file()),
                                    key=lambda fp: fp.stat().st_mtime,
                                    reverse=True,
                                )[:50]
                            except OSError:
                                disk_files = []
                            for fp in disk_files:
                                _add_candidate(fp)

                        self._send(200, {"ok": True, "candidates": candidates[:40]})
                        return

                    if path == "/api/workspace":
                        data, _ = owner.service.dispatch("GET", "/workspace", query=query)
                        data["default_workspace"] = str(owner.default_workspace)
                        data["is_custom_workspace"] = load_workspace_override(owner.runtime) is not None
                        data["current_project_path"] = str(owner.service.path) if owner.service.path else None
                        self._send(200, data)
                        return

                    self._send(404, {"ok": False, "error": f"Unknown API endpoint: {path}"})

            def _drain_small_body(self):
                try:
                    cl = int(self.headers.get("Content-Length", "0") or "0")
                    if 0 < cl <= 65536:
                        self.rfile.read(cl)
                except (ValueError, OSError):
                    pass

            def do_POST(self):
                parsed = urlparse(self.path)
                query = parse_qs(parsed.query)
                if not self._allowed_origin():
                    self._drain_small_body()
                    self._send(403, {"ok": False, "error": "Cross-origin access forbidden"})
                    return
                if not parsed.path.startswith("/api/"):
                    self._drain_small_body()
                    self._send(404, {"ok": False, "error": "Not found"})
                    return
                if not self._check_auth(query, allow_query=False):
                    self._drain_small_body()
                    self._send(401, {"ok": False, "error": "Invalid or missing studio token"})
                    return
                try:
                    payload = self._read_json()
                    self._handle_api_post(parsed.path, payload)
                except Exception as exc:
                    self._send_error(exc)

            def _handle_api_post(self, path: str, payload: dict):
                if path == "/api/dialog/pick":
                    kind = str(payload.get("kind") or "directory")
                    if kind not in ("directory", "open_project", "save_project", "save_export"):
                        raise PixelError("Unsupported dialog kind")
                    with owner.lock:
                        ws = owner.workspace
                        doc_name = "".join(ch if ch.isalnum() or ch in "-_" else "-" for ch in owner.service.doc.name).strip("-") or "artwork"
                    if kind == "directory":
                        initial = str(payload.get("initialdir") or ws)
                        chosen = pick_native_path("directory", title="选择 Pixel Loom 默认保存工作区文件夹", initialdir=initial)
                    elif kind == "open_project":
                        initial = str(ws / "projects")
                        chosen = pick_native_path("open_project", title="打开本地 .pixloom 工程", initialdir=initial, filetypes=[("Pixel Loom 工程", "*.pixloom"), ("所有文件", "*.*")])
                    elif kind == "save_project":
                        initial = str(ws / "projects")
                        chosen = pick_native_path("save_project", title="工程另存为", initialdir=initial, initialfile=str(payload.get("filename") or f"{doc_name}.pixloom"), defaultextension=".pixloom", filetypes=[("Pixel Loom 工程", "*.pixloom")])
                    else:
                        exp_kind = str(payload.get("export_kind") or "png")
                        ext_map = {
                            "png": (".png", [("透明 PNG", "*.png")]),
                            "sheet": (".png", [("精灵表 PNG", "*.png")]),
                            "gif": (".gif", [("动图 GIF", "*.gif")]),
                            "webp": (".webp", [("无损动图 WebP", "*.webp")]),
                            "apng": (".png", [("无损动图 APNG", "*.png")]),
                        }
                        dext, ftypes = ext_map.get(exp_kind, (".png", [("所有文件", "*.*")]))
                        initial = str(ws / "exports")
                        chosen = pick_native_path("save_export", title="选择导出保存路径", initialdir=initial, initialfile=str(payload.get("filename") or f"{doc_name}{dext}"), defaultextension=dext, filetypes=ftypes)
                    self._send(200, {"ok": True, "path": chosen, "cancelled": chosen is None})
                    return

                with owner.lock:
                    if path == "/api/command":
                        ops = payload.get("ops")
                        if not isinstance(ops, list) or not ops:
                            raise PixelError("ops must be a non-empty list")
                        symmetry = payload.get("symmetry", "off")
                        if symmetry == "none":
                            symmetry = "off"
                        if symmetry and symmetry != "off":
                            expanded = []
                            w, h = owner.service.doc.width, owner.service.doc.height
                            for op in ops:
                                expanded.extend(symmetric_ops(op, w, h, symmetry))
                            ops = expanded
                        owner.service.doc.apply(
                            ops,
                            label=payload.get("label", "Studio 画板操作"),
                            expected_revision=payload.get("expected_revision"),
                            expected_document_id=payload.get("expected_document_id"),
                            source="手动",
                        )
                        view_only = all(op.get("op") in ("select", "selection_set") for op in ops)
                        if not view_only:
                            owner.service.autosave()
                        self._send(200, {"ok": True, **owner.enriched_state()})
                        return

                    if path == "/api/undo":
                        owner.service.dispatch("POST", "/undo", payload=payload)
                        self._send(200, {"ok": True, **owner.enriched_state()})
                        return

                    if path == "/api/redo":
                        owner.service.dispatch("POST", "/redo", payload=payload)
                        self._send(200, {"ok": True, **owner.enriched_state()})
                        return

                    if path == "/api/new":
                        owner.service.dispatch("POST", "/new", payload={"discard_changes": True, **payload})
                        self._send(200, {"ok": True, **owner.enriched_state()})
                        return

                    if path == "/api/save":
                        save_payload = dict(payload)
                        if save_payload.get("path"):
                            p = Path(str(save_payload["path"]))
                            if not p.is_absolute() and "/" not in str(p) and "\\" not in str(p):
                                save_payload["path"] = str(Path("projects") / p)
                        elif not owner.service.path:
                            safe_name = "".join(ch if ch.isalnum() or ch in "-_" else "-" for ch in owner.service.doc.name).strip("-") or "untitled"
                            save_payload["path"] = str(Path("projects") / f"{safe_name}.pixloom")
                            save_payload.setdefault("overwrite", True)
                        owner.service.dispatch("POST", "/save", payload=save_payload)
                        self._send(200, {"ok": True, **owner.enriched_state()})
                        return

                    if path == "/api/open":
                        open_payload = {"discard_changes": True, **payload}
                        if open_payload.get("path"):
                            p = Path(str(open_payload["path"]))
                            if not p.is_absolute() and "/" not in str(p) and "\\" not in str(p):
                                open_payload["path"] = str(Path("projects") / p)
                        owner.service.dispatch("POST", "/open", payload=open_payload)
                        self._send(200, {"ok": True, **owner.enriched_state()})
                        return

                    if path == "/api/projects":
                        result, _ = owner.service.dispatch("POST", "/projects", payload=payload)
                        self._send(200, {**result, **owner.enriched_state()})
                        return

                    if path == "/api/export":
                        import uuid as _uuid
                        exp_payload = dict(payload)
                        exclude_raw = exp_payload.pop("exclude_layers", None) or []
                        exclude_set = {str(x) for x in exclude_raw}
                        merge_raw = exp_payload.pop("merge_projects", None) or []
                        raw_path = str(exp_payload.get("path") or "").strip()
                        if not raw_path:
                            kind = exp_payload.get("kind", "png")
                            ext = {"png": ".png", "sheet": ".png", "gif": ".gif", "webp": ".webp", "apng": ".png"}.get(kind, ".png")
                            stem = "".join(ch if ch.isalnum() or ch in "-_" else "-" for ch in owner.service.doc.name).strip("-") or "export"
                            raw_path = f"{stem}{ext}"
                        p = Path(raw_path)
                        if not p.is_absolute() and "/" not in raw_path and "\\" not in raw_path:
                            exp_payload["path"] = str(Path("exports") / p)
                        exp_payload.setdefault("overwrite", True)

                        if merge_raw:
                            if exp_payload.get("kind", "png") != "sheet":
                                raise PixelError("合并多动作工程导出仅支持「精灵表 + JSON / Godot」格式")
                            base_doc = Document.from_dict(owner.service.doc.to_dict())
                            exclude_names = {
                                lyr.name for lyr in base_doc.layers
                                if lyr.id in exclude_set or lyr.name in exclude_set
                            }
                            docs_to_merge = [(base_doc, base_doc.name)]
                            for mp in merge_raw:
                                mpath = owner.service.resolve(str(mp))
                                sub_doc = Document.open(mpath)
                                if (sub_doc.width, sub_doc.height) != (base_doc.width, base_doc.height):
                                    raise PixelError(f"工程尺寸不一致：{sub_doc.name} 为 {sub_doc.width}×{sub_doc.height}，无法与 {base_doc.width}×{base_doc.height} 合并")
                                docs_to_merge.append((sub_doc, sub_doc.name or mpath.stem))

                            all_cels = []
                            all_durations = []
                            merged_tags = {}
                            offset = 0
                            for idx_doc, (d_item, d_label) in enumerate(docs_to_merge):
                                if exclude_set:
                                    vis_count = 0
                                    for lyr in d_item.layers:
                                        matched = (
                                            lyr.id in exclude_set
                                            or lyr.name in exclude_set
                                            or (idx_doc > 0 and lyr.name in exclude_names)
                                        )
                                        if matched:
                                            lyr.visible = False
                                        elif lyr.visible:
                                            vis_count += 1
                                    if vis_count == 0:
                                        raise PixelError("导出至少需要保留一个可见图层")
                                n_frames = len(d_item.durations)
                                if offset + n_frames > 256:
                                    raise PixelError("合并后总帧数超过 256 帧上限")
                                for f_idx in range(n_frames):
                                    all_cels.append(d_item.composite(f_idx))
                                    all_durations.append(d_item.durations[f_idx])
                                if d_item.tags:
                                    for tname, tinfo in d_item.tags.items():
                                        out_name = tname
                                        while out_name in merged_tags:
                                            out_name = f"{out_name}_{d_label}"
                                        merged_tags[out_name] = {
                                            "start": offset + int(tinfo["start"]),
                                            "end": offset + int(tinfo["end"]),
                                            "direction": tinfo.get("direction", "forward"),
                                        }
                                else:
                                    tname = d_label
                                    while tname in merged_tags:
                                        tname = f"{tname}_clip"
                                    merged_tags[tname] = {"start": offset, "end": offset + n_frames - 1, "direction": "forward"}
                                offset += n_frames

                            combined = Document(base_doc.width, base_doc.height, base_doc.name)
                            combined.frame_ids = [_uuid.uuid4().hex for _ in range(offset)]
                            combined.durations = all_durations
                            combined.layers = [Layer(_uuid.uuid4().hex[:12], "merged", all_cels)]
                            combined.active_layer = combined.layers[0].id
                            combined.tags = merged_tags
                            target = owner.service.resolve(exp_payload["path"])
                            sheet_format = exp_payload.get("sheet_format", "native")
                            outputs = export_paths(target, "sheet", sheet_format)
                            check_sidecars(target, "sheet", sheet_format)
                            if any(o.exists() for o in outputs) and not exp_payload.get("overwrite", True):
                                raise PixelError("Export already exists.", code="FILE_EXISTS")
                            res_exp = combined.export(
                                target, "sheet", int(exp_payload.get("scale", 1)),
                                exp_payload.get("columns"), exp_payload.get("tag"),
                                loop=True, sheet_format=sheet_format, matte=exp_payload.get("matte"),
                            )
                            result = {"ok": True, **res_exp, "revision": owner.service.doc.revision, "merged_frames": offset, "tags": list(merged_tags.keys())}
                        else:
                            if exclude_set:
                                kept = [lyr.id for lyr in owner.service.doc.layers if lyr.id not in exclude_set and lyr.name not in exclude_set]
                                if not kept:
                                    raise PixelError("导出至少需要保留一个可见图层")
                                exp_payload["layers"] = kept
                            result, _ = owner.service.dispatch("POST", "/export", payload=exp_payload)

                        if exp_payload.get("kind") == "sheet" and exp_payload.get("sheet_format") == "godot":
                            result["godot_hint"] = "提示：导入 Godot 4 时建议启用 Nearest 过滤、整数缩放，并关闭该贴图导入设置中的 fix_alpha_border 以保持像素锐利。"
                        exported_file = Path(result.get("path", exp_payload["path"])).resolve()
                        owner._last_export_path = exported_file
                        exports_root = (owner.workspace / "exports").resolve()
                        if exported_file.is_relative_to(exports_root):
                            rel = exported_file.relative_to(exports_root).as_posix()
                            result["download_url"] = f"/api/export-download?path={quote(rel)}&token={owner.studio_token}"
                        else:
                            result["download_url"] = f"/api/export-download?path={quote(str(exported_file))}&token={owner.studio_token}"
                        self._send(200, result)
                        return

                    if path == "/api/validate":
                        result, _ = owner.service.dispatch("POST", "/validate", payload=payload)
                        self._send(200, result)
                        return

                    if path == "/api/pixelize-upload":
                        data_url = payload.get("data_url", "")
                        if not data_url:
                            raise PixelError("data_url is required")
                        b64 = data_url.split(",", 1)[1] if "," in data_url else data_url
                        raw_bytes = base64.b64decode(b64)
                        if not raw_bytes or len(raw_bytes) > 40_000_000:
                            raise PixelError("Uploaded image is empty or exceeds 40MB")
                        with Image.open(io.BytesIO(raw_bytes)) as img:
                            rgba_img = img.convert("RGBA")
                        crop_rect = payload.get("crop_rect")
                        if crop_rect is not None:
                            if not isinstance(crop_rect, (list, tuple)) or len(crop_rect) != 4:
                                raise PixelError("crop_rect must be [x, y, width, height]")
                            cx, cy, cw, ch = (int(v) for v in crop_rect)
                            cx = max(0, min(rgba_img.width - 1, cx))
                            cy = max(0, min(rgba_img.height - 1, cy))
                            cw = max(1, min(rgba_img.width - cx, cw))
                            ch = max(1, min(rgba_img.height - cy, ch))
                            if (cx, cy, cw, ch) != (0, 0, rgba_img.width, rgba_img.height):
                                rgba_img = rgba_img.crop((cx, cy, cx + cw, cy + ch))
                        with tempfile.TemporaryDirectory(prefix="pixloom-upload-") as tmpdir:
                            src_path = Path(tmpdir) / "source.png"
                            rgba_img.save(src_path, format="PNG")
                            pix_payload = {k: v for k, v in payload.items() if k not in ("data_url", "filename", "crop_rect")}
                            pix_payload["path"] = str(src_path)
                            pix_payload.setdefault("discard_changes", True)
                            if not pix_payload.get("name") and payload.get("filename"):
                                pix_payload["name"] = Path(str(payload["filename"])).stem
                            result = owner.service.pixelize_action(pix_payload)
                        if payload.get("apply", True):
                            result.update(owner.enriched_state())
                        self._send(200, result)
                        return

                    if path == "/api/workspace/set":
                        reset = bool(payload.get("reset"))
                        if reset:
                            new_ws = save_workspace_override(None, runtime=owner.runtime)
                        else:
                            raw_ws = str(payload.get("path") or "").strip()
                            if not raw_ws:
                                raise PixelError("path is required when reset is false")
                            new_ws = save_workspace_override(raw_ws, runtime=owner.runtime)
                        owner.workspace = new_ws
                        owner.service.workspace = new_ws
                        owner.service.projects.workspace = new_ws
                        self._send(200, {
                            "ok": True,
                            "workspace": str(new_ws),
                            "projects_directory": str(new_ws / "projects"),
                            "exports_directory": str(new_ws / "exports"),
                            "default_workspace": str(owner.default_workspace),
                            "is_custom_workspace": load_workspace_override(owner.runtime) is not None,
                            **owner.enriched_state(),
                        })
                        return

                    if path == "/api/workspace/reveal":
                        target_kind = str(payload.get("target") or "exports")
                        if target_kind == "workspace":
                            chosen = owner.workspace
                        elif target_kind == "projects":
                            chosen = owner.workspace / "projects"
                        elif target_kind == "exports":
                            chosen = owner.workspace / "exports"
                        elif target_kind == "current":
                            chosen = owner.service.path if (owner.service.path and owner.service.path.exists()) else (owner.workspace / "projects")
                        elif target_kind == "last_export":
                            chosen = owner._last_export_path if (owner._last_export_path and owner._last_export_path.exists()) else (owner.workspace / "exports")
                        else:
                            raise PixelError("target must be workspace, projects, exports, current, or last_export")
                        reveal_in_explorer(chosen)
                        self._send(200, {"ok": True, "revealed": str(chosen)})
                        return

                    if path == "/api/updates/prefs":
                        prefs = load_update_prefs(owner.runtime)
                        if "auto_check" in payload:
                            prefs["auto_check"] = bool(payload["auto_check"])
                        if "skipped_version" in payload:
                            sv = payload["skipped_version"]
                            prefs["skipped_version"] = str(sv)[:64] if isinstance(sv, str) and sv else None
                        save_update_prefs(owner.runtime, prefs)
                        self._send(200, check_update_status(owner.runtime, force=False))
                        return

                    if path == "/api/shutdown":
                        owner.service.closing = True
                        owner._stop_event.set()
                        self._send(200, {"ok": True, "closing": True})
                        threading.Thread(target=owner.close, daemon=True).start()
                        return

                    self._send(404, {"ok": False, "error": f"Unknown API endpoint: {path}"})

            def _send_error(self, exc: Exception):
                code = getattr(exc, "code", "INVALID_ARGUMENT")
                status = 409 if code in ("REVISION_CONFLICT", "DOCUMENT_CONFLICT", "UNSAVED_CHANGES", "FILE_EXISTS", "REQUEST_ID_REUSED") else 404 if code == "NOT_FOUND" else 400
                self._send(status, {
                    "ok": False,
                    "error": user_error(exc),
                    "detail": str(exc),
                    "code": code,
                    "recovery": getattr(exc, "recovery", None),
                })

        self.server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
        self.server.daemon_threads = True
        self.port = self.server.server_address[1]
        self.url = f"http://127.0.0.1:{self.port}"
        atomic_json(
            self.studio_path,
            {"url": self.url, "token": self.studio_token, "version": __version__, "build_id": STUDIO_BUILD_ID, "pid": os.getpid()},
        )

        self._http_thread = threading.Thread(target=self.server.serve_forever, daemon=True, name="pixel-loom-studio-http")
        self._http_thread.start()
        self._pump_thread = threading.Thread(target=self._pump_loop, daemon=True, name="pixel-loom-studio-pump")
        self._pump_thread.start()

    def _pump_loop(self):
        while not self._stop_event.is_set() and not self.service.closing:
            if self.bridge is not None:
                with self.lock:
                    self.bridge.pump(self.service.dispatch)
            time.sleep(0.015)

    def enriched_state(self) -> dict:
        state = self.service.state()
        doc = self.service.doc
        cel_matrix = {
            layer.id: [bool(cel.getbbox()) for cel in layer.cels]
            for layer in doc.layers
        }
        cache_key = (doc.id, doc.revision)
        if self._audit_cache["key"] != cache_key:
            self._audit_cache = {"key": cache_key, "score": audit_pixel_art(doc)["score"]}
        return {
            **state,
            "cel_matrix": cel_matrix,
            "palettes_list": sorted(list_palettes().keys()),
            "projects": self.service.projects.listing(self.service.path, page=0, limit=50),
            "audit_score": self._audit_cache["score"],
            "bridge_url": self.bridge.url if self.bridge else None,
        }

    def close(self):
        with self.lock:
            if self._closed:
                return
            self._closed = True
            self._stop_event.set()
            try:
                self.service.autosave()
            except OSError:
                pass
            if self.bridge is not None:
                self.bridge.close()
        self.server.shutdown()
        self.server.server_close()
        try:
            if self.studio_path.exists():
                info = json.loads(self.studio_path.read_text(encoding="utf-8"))
                if info.get("token") == self.studio_token:
                    self.studio_path.unlink(missing_ok=True)
        except (OSError, ValueError, KeyError):
            pass


def main(project=None, port: int = 0, open_browser: bool = True):
    prepare()
    studio = StudioServer(project=project, port=port)

    def stop(*_):
        studio._stop_event.set()
        studio.service.closing = True

    try:
        signal.signal(signal.SIGINT, stop)
        signal.signal(signal.SIGTERM, stop)
    except ValueError:
        pass

    if open_browser:
        open_studio_window(studio.url, studio.runtime)

    try:
        while not studio._stop_event.is_set() and not studio.service.closing:
            time.sleep(0.1)
    finally:
        studio.close()
