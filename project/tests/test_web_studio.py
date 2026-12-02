"""HTTP, security, canvas command, export, pixelize, and live Bridge sync tests for Web Studio."""
from __future__ import annotations

import base64
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from PIL import Image

from pixel_workbench import __version__
from pixel_workbench.cli import Client
from pixel_workbench.model import Document
from pixel_workbench.updates import Release, Version
from pixel_workbench.web_studio import STUDIO_BUILD_ID, StudioServer, studio_build_id


def _http_call(url: str, *, method: str = "GET", headers: dict | None = None, payload: dict | None = None):
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    req_headers = dict(headers or {})
    if payload is not None:
        req_headers.setdefault("Content-Type", "application/json")
    req = Request(url, data=data, headers=req_headers, method=method)
    try:
        with urlopen(req, timeout=5) as resp:
            return resp.status, resp.headers.get("Content-Type", ""), resp.read()
    except HTTPError as err:
        return err.code, err.headers.get("Content-Type", ""), err.read()


class WebStudioTests(unittest.TestCase):
    def test_auth_origin_and_static_asset_guards(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            srv = StudioServer(
                doc=Document(16, 16, "SecurityCheck"),
                workspace=root / "work",
                runtime=root / "run",
                enable_bridge=False,
            )
            try:
                status, ctype, raw = _http_call(f"{srv.url}/")
                self.assertEqual(status, 200)
                self.assertIn("text/html", ctype)
                html = raw.decode("utf-8")
                self.assertIn(srv.studio_token, html)
                self.assertIn(f"v{__version__}", html)
                self.assertNotIn("{{APP_VERSION}}", html)
                self.assertNotIn("tide-lantern.webp", html)
                for marker in ('data-panel="palette"', 'id="resizer-left"', 'id="floating-layer"', 'id="dropzone-left"'):
                    self.assertIn(marker, html)

                s_css, _, _ = _http_call(f"{srv.url}/assets/styles.css")
                s_js, _, raw_js = _http_call(f"{srv.url}/assets/app.js")
                self.assertEqual(s_css, 200)
                self.assertEqual(s_js, 200)
                self.assertIn("pixel-loom-studio-layout-v1", raw_js.decode("utf-8"))

                s_trav, _, _ = _http_call(f"{srv.url}/assets/../model.py")
                self.assertEqual(s_trav, 404)

                s_unauth, _, _ = _http_call(f"{srv.url}/api/state")
                self.assertEqual(s_unauth, 401)

                s_origin, _, _ = _http_call(
                    f"{srv.url}/api/state",
                    headers={"X-Studio-Token": srv.studio_token, "Origin": "https://evil.example"},
                )
                self.assertEqual(s_origin, 403)

                s_qpost, _, _ = _http_call(
                    f"{srv.url}/api/command?token={srv.studio_token}",
                    method="POST",
                    payload={"ops": [{"op": "pixel", "x": 0, "y": 0, "color": "#ff0000ff"}]},
                )
                self.assertEqual(s_qpost, 401)
            finally:
                srv.close()

    def test_symmetry_drawing_frame_png_undo_redo(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            srv = StudioServer(
                doc=Document(16, 16, "SymmetryDemo"),
                workspace=root / "work",
                runtime=root / "run",
                enable_bridge=False,
            )
            hdr = {"X-Studio-Token": srv.studio_token}
            try:
                status, _, raw = _http_call(f"{srv.url}/api/state", headers=hdr)
                self.assertEqual(status, 200)
                st = json.loads(raw)
                self.assertIn("cel_matrix", st)
                self.assertIn("sweetie16", st["palettes_list"])

                _, _, raw_same = _http_call(
                    f"{srv.url}/api/state?if_revision={st['revision']}&document_id={st['document_id']}",
                    headers=hdr,
                )
                self.assertTrue(json.loads(raw_same)["unchanged"])

                st_status, _, raw_cmd = _http_call(
                    f"{srv.url}/api/command",
                    method="POST",
                    headers=hdr,
                    payload={
                        "ops": [{"op": "pixel", "x": 2, "y": 3, "color": "#ff5500ff"}],
                        "symmetry": "x",
                        "label": "symmetry pixel",
                    },
                )
                self.assertEqual(st_status, 200)
                st2 = json.loads(raw_cmd)
                self.assertTrue(st2["can_undo"])
                active_layer = st2["active_layer"]
                self.assertTrue(st2["cel_matrix"][active_layer][0])

                s_img, _, png_bytes = _http_call(f"{srv.url}/api/frame.png?frame=0&scale=1&token={srv.studio_token}")
                self.assertEqual(s_img, 200)
                with Image.open(io.BytesIO(png_bytes)) as img:
                    self.assertEqual(img.size, (16, 16))
                    self.assertEqual(img.getpixel((2, 3))[0], 255)
                    self.assertEqual(img.getpixel((13, 3))[0], 255)

                s_undo, _, raw_undo = _http_call(f"{srv.url}/api/undo", method="POST", headers=hdr, payload={})
                self.assertEqual(s_undo, 200)
                self.assertFalse(json.loads(raw_undo)["cel_matrix"][active_layer][0])

                s_redo, _, raw_redo = _http_call(f"{srv.url}/api/redo", method="POST", headers=hdr, payload={})
                self.assertEqual(s_redo, 200)
                self.assertTrue(json.loads(raw_redo)["cel_matrix"][active_layer][0])
            finally:
                srv.close()

    def test_audit_export_download_and_pixelize_upload(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            doc = Document(16, 16, "ExportDemo")
            doc.apply([{"op": "rect", "x": 3, "y": 3, "width": 10, "height": 10, "color": "#4c8bf5ff"}], "seed")
            srv = StudioServer(doc=doc, workspace=root / "work", runtime=root / "run", enable_bridge=False)
            hdr = {"X-Studio-Token": srv.studio_token}
            try:
                s_aud, _, raw_aud = _http_call(f"{srv.url}/api/audit", headers=hdr)
                self.assertEqual(s_aud, 200)
                self.assertEqual(json.loads(raw_aud)["score"], 100)

                s_exp, _, raw_exp = _http_call(
                    f"{srv.url}/api/export",
                    method="POST",
                    headers=hdr,
                    payload={"kind": "webp", "scale": 2, "path": "demo.webp"},
                )
                self.assertEqual(s_exp, 200)
                exp_res = json.loads(raw_exp)
                self.assertTrue(Path(exp_res["path"]).is_file())

                s_dl, _, webp_bytes = _http_call(f"{srv.url}{exp_res['download_url']}")
                self.assertEqual(s_dl, 200)
                with Image.open(io.BytesIO(webp_bytes)) as out_img:
                    self.assertEqual(out_img.format, "WEBP")
                    self.assertEqual(out_img.size, (32, 32))

                # Upload pixelize test
                src = Image.new("RGBA", (32, 32), (0, 0, 0, 0))
                for y in range(6, 26):
                    for x in range(6, 26):
                        src.putpixel((x, y), (240, 180, 40, 255))
                buf = io.BytesIO()
                src.save(buf, format="PNG")
                data_url = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")

                s_pix, _, raw_pix = _http_call(
                    f"{srv.url}/api/pixelize-upload",
                    method="POST",
                    headers=hdr,
                    payload={"filename": "gem.png", "data_url": data_url, "width": 16, "height": 16, "colors": 8, "apply": True},
                )
                self.assertEqual(s_pix, 200)
                pix_res = json.loads(raw_pix)
                self.assertEqual((pix_res["width"], pix_res["height"]), (16, 16))
            finally:
                srv.close()

    def test_mcp_bridge_live_sync_into_studio(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            srv = StudioServer(
                doc=Document(16, 16, "LiveSync"),
                workspace=root / "work",
                runtime=root / "run",
                enable_bridge=True,
            )
            try:
                client = Client(root / "run" / "session.json")
                reply = client.request(
                    "/command",
                    payload={"ops": [{"op": "pixel", "x": 7, "y": 8, "color": "#38c980ff"}], "label": "mcp stroke"},
                )
                self.assertTrue(reply["ok"])
                _, _, raw = _http_call(f"{srv.url}/api/state", headers={"X-Studio-Token": srv.studio_token})
                studio_state = json.loads(raw)
                self.assertEqual(studio_state["revision"], reply["revision"])
                self.assertTrue(studio_state["cel_matrix"][studio_state["active_layer"]][0])
            finally:
                srv.close()

    def test_updates_api_and_skip_prefs(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            srv = StudioServer(
                doc=Document(16, 16, "UpdateCheck"),
                workspace=root / "work",
                runtime=root / "run",
                enable_bridge=False,
            )
            hdr = {"X-Studio-Token": srv.studio_token}
            fake_rel = Release("v9.9.0", Version.parse("v9.9.0"), "Pixel Loom 9.9.0", "New features", False)
            try:
                with patch("pixel_workbench.updates.fetch_latest", return_value=fake_rel):
                    s1, _, raw1 = _http_call(f"{srv.url}/api/updates?force=1", headers=hdr)
                self.assertEqual(s1, 200)
                d1 = json.loads(raw1)
                self.assertTrue(d1["has_update"])
                self.assertTrue(d1["is_newer"])
                self.assertEqual(d1["latest"]["number"], "9.9.0")

                s2, _, raw2 = _http_call(
                    f"{srv.url}/api/updates/prefs",
                    method="POST",
                    headers=hdr,
                    payload={"skipped_version": "9.9.0", "auto_check": False},
                )
                self.assertEqual(s2, 200)
                d2 = json.loads(raw2)
                self.assertFalse(d2["has_update"])
                self.assertEqual(d2["skipped_version"], "9.9.0")
                self.assertFalse(d2["auto_check"])

                s3, _, raw3 = _http_call(f"{srv.url}/api/updates?force=0", headers=hdr)
                self.assertEqual(s3, 200)
                self.assertFalse(json.loads(raw3)["has_update"])
            finally:
                srv.close()

    def test_workspace_override_dialog_pick_and_reveal(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            srv = StudioServer(
                doc=Document(16, 16, "CustomSave"),
                workspace=root / "work",
                runtime=root / "run",
                enable_bridge=False,
            )
            hdr = {"X-Studio-Token": srv.studio_token}
            custom_ws = root / "my-pixel-art"
            try:
                # 1. Switch default workspace directory persistently
                s_set, _, raw_set = _http_call(
                    f"{srv.url}/api/workspace/set",
                    method="POST",
                    headers=hdr,
                    payload={"path": str(custom_ws)},
                )
                self.assertEqual(s_set, 200)
                d_set = json.loads(raw_set)
                self.assertTrue(d_set["is_custom_workspace"])
                self.assertEqual(Path(d_set["workspace"]).resolve(), custom_ws.resolve())
                self.assertTrue((root / "run" / "workspace-config.json").is_file())

                # 2. Save & Export default into the newly chosen custom directory
                s_save, _, raw_save = _http_call(f"{srv.url}/api/save", method="POST", headers=hdr, payload={})
                self.assertEqual(s_save, 200)
                self.assertTrue(Path(json.loads(raw_save)["project_path"]).resolve().is_relative_to(custom_ws.resolve()))

                s_exp, _, raw_exp = _http_call(
                    f"{srv.url}/api/export",
                    method="POST",
                    headers=hdr,
                    payload={"kind": "png", "scale": 2, "path": "custom.png"},
                )
                self.assertEqual(s_exp, 200)
                exp_path = Path(json.loads(raw_exp)["path"]).resolve()
                self.assertTrue(exp_path.is_file())
                self.assertTrue(exp_path.is_relative_to(custom_ws.resolve()))

                # 3. Dialog pick & reveal endpoints (mocked OS dialogs)
                with patch("pixel_workbench.web_studio.pick_native_path", return_value=str(custom_ws / "chosen.png")):
                    s_pick, _, raw_pick = _http_call(
                        f"{srv.url}/api/dialog/pick",
                        method="POST",
                        headers=hdr,
                        payload={"kind": "save_export", "export_kind": "png"},
                    )
                    self.assertEqual(s_pick, 200)
                    self.assertFalse(json.loads(raw_pick)["cancelled"])

                with patch("pixel_workbench.web_studio.reveal_in_explorer", return_value=True) as mock_rev:
                    s_rev, _, raw_rev = _http_call(
                        f"{srv.url}/api/workspace/reveal",
                        method="POST",
                        headers=hdr,
                        payload={"target": "last_export"},
                    )
                    self.assertEqual(s_rev, 200)
                    self.assertEqual(Path(json.loads(raw_rev)["revealed"]).resolve(), exp_path)
                    mock_rev.assert_called_once()

                s_bad, _, _ = _http_call(
                    f"{srv.url}/api/workspace/reveal",
                    method="POST",
                    headers=hdr,
                    payload={"target": "C:/Windows"},
                )
                self.assertEqual(s_bad, 400)

                # 4. Reset back to default workspace
                s_res, _, raw_res = _http_call(
                    f"{srv.url}/api/workspace/set",
                    method="POST",
                    headers=hdr,
                    payload={"reset": True},
                )
                self.assertEqual(s_res, 200)
                self.assertFalse(json.loads(raw_res)["is_custom_workspace"])
                self.assertFalse((root / "run" / "workspace-config.json").exists())
            finally:
                srv.close()

    def test_health_reports_studio_build_id(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            srv = StudioServer(
                doc=Document(16, 16, "BuildIdCheck"),
                workspace=root / "work",
                runtime=root / "run",
                enable_bridge=False,
            )
            try:
                expected = studio_build_id()
                self.assertEqual(len(expected), 16)
                self.assertEqual(STUDIO_BUILD_ID, expected)
                status, _, raw = _http_call(f"{srv.url}/health")
                self.assertEqual(status, 200)
                data = json.loads(raw)
                self.assertEqual(data.get("build_id"), expected)
                studio_meta = json.loads((root / "run" / "studio.json").read_text(encoding="utf-8"))
                self.assertEqual(studio_meta.get("build_id"), expected)
            finally:
                srv.close()

    def test_export_download_chinese_filename_rfc5987(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            doc = Document(16, 16, "月光营地")
            doc.apply([{"op": "rect", "x": 2, "y": 2, "width": 12, "height": 12, "color": "#4c8bf5ff"}], "seed")
            srv = StudioServer(doc=doc, workspace=root / "work", runtime=root / "run", enable_bridge=False)
            hdr = {"X-Studio-Token": srv.studio_token}
            try:
                s_exp, _, raw_exp = _http_call(
                    f"{srv.url}/api/export",
                    method="POST",
                    headers=hdr,
                    payload={"kind": "png", "scale": 2, "path": "月光营地.png"},
                )
                self.assertEqual(s_exp, 200)
                dl_url = json.loads(raw_exp)["download_url"]
                with urlopen(f"{srv.url}{dl_url}", timeout=5) as resp:
                    self.assertEqual(resp.status, 200)
                    disp = resp.headers.get("Content-Disposition", "")
                    self.assertIn("filename*=UTF-8''", disp)
                    raw_png = resp.read()
                with Image.open(io.BytesIO(raw_png)) as img:
                    self.assertEqual(img.size, (32, 32))
            finally:
                srv.close()

    def test_windows_spec_bundles_studio_ui_and_pick_dialog_option(self):
        from pixel_workbench.entrypoints import options

        spec_path = Path(__file__).resolve().parents[1] / "tools" / "windows.spec"
        spec_text = spec_path.read_text(encoding="utf-8")
        self.assertIn("studio_ui", spec_text)
        self.assertIn("resources", spec_text)
        parsed = options(["--pick-dialog", "{}"])
        self.assertEqual(parsed.pick_dialog, "{}")


if __name__ == "__main__":
    unittest.main()
