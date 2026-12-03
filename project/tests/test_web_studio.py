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
        parsed = options(["--pick-dialog", "{}"])
        self.assertEqual(parsed.pick_dialog, "{}")

    def test_strict_palette_error_is_localized_and_palette_lock_ui_present(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            doc = Document(16, 16, "StrictPaletteCheck")
            doc.palette = ["#00000000", "#112233ff"]
            doc.strict_palette = True
            srv = StudioServer(doc=doc, workspace=root / "work", runtime=root / "run", enable_bridge=False)
            hdr = {"X-Studio-Token": srv.studio_token}
            try:
                status, _, raw_err = _http_call(
                    f"{srv.url}/api/command",
                    method="POST",
                    headers=hdr,
                    payload={"ops": [{"op": "pixel", "x": 1, "y": 1, "color": "#38bdf8ff"}], "label": "bad color"},
                )
                self.assertEqual(status, 400)
                err_data = json.loads(raw_err)
                self.assertFalse(err_data["ok"])
                self.assertIn("不在当前调色板内", err_data["error"])
                self.assertNotIn("palette_add", err_data["error"])
                self.assertIn("outside the palette", err_data["detail"])

                s_unlock, _, raw_unlock = _http_call(
                    f"{srv.url}/api/command",
                    method="POST",
                    headers=hdr,
                    payload={"ops": [{"op": "palette_lock", "enabled": False}], "label": "unlock"},
                )
                self.assertEqual(s_unlock, 200)
                self.assertFalse(json.loads(raw_unlock)["strict_palette"])

                s_draw, _, raw_draw = _http_call(
                    f"{srv.url}/api/command",
                    method="POST",
                    headers=hdr,
                    payload={"ops": [{"op": "pixel", "x": 1, "y": 1, "color": "#38bdf8ff"}], "label": "free color"},
                )
                self.assertEqual(s_draw, 200)

                _, _, raw_html = _http_call(f"{srv.url}/")
                self.assertIn('id="btn-palette-lock"', raw_html.decode("utf-8"))
                _, _, raw_js = _http_call(f"{srv.url}/assets/app.js")
                js_txt = raw_js.decode("utf-8")
                self.assertIn("btn-palette-lock", js_txt)
                self.assertIn("data.strict_palette", js_txt)
            finally:
                srv.close()

    def test_milestone1_layer_selection_tags_and_color_replace_workflow(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            doc = Document(16, 16, "Milestone1Check")
            doc.apply([
                {"op": "rect", "x": 2, "y": 2, "width": 6, "height": 6, "color": "#ff5500ff"},
                {"op": "frame_add", "after": 0, "copy_from": 0},
            ], "seed 2 frames")
            srv = StudioServer(doc=doc, workspace=root / "work", runtime=root / "run", enable_bridge=False)
            hdr = {"X-Studio-Token": srv.studio_token}
            try:
                _, _, raw_html = _http_call(f"{srv.url}/")
                html = raw_html.decode("utf-8")
                for marker in ("btn-layer-dup", "btn-layer-merge", "selection-bar", "timeline-tags-bar", "modal-tag", "btn-replace-color"):
                    self.assertIn(marker, html)
                _, _, raw_js = _http_call(f"{srv.url}/assets/app.js")
                js_txt = raw_js.decode("utf-8")
                for marker in ("onionTintCanvas", "activeTag", "btn-sel-extract", "btn-replace-run"):
                    self.assertIn(marker, js_txt)

                # 1. Duplicate & merge down
                s_dup, _, raw_dup = _http_call(
                    f"{srv.url}/api/command",
                    method="POST",
                    headers=hdr,
                    payload={"ops": [{"op": "layer_duplicate", "layer": doc.layers[0].id}], "label": "dup"},
                )
                self.assertEqual(s_dup, 200)
                st_dup = json.loads(raw_dup)
                self.assertEqual(len(st_dup["layers"]), 2)

                s_merge, _, raw_merge = _http_call(
                    f"{srv.url}/api/command",
                    method="POST",
                    headers=hdr,
                    payload={"ops": [{"op": "layer_merge_down", "layer": st_dup["layers"][1]["id"]}], "label": "merge"},
                )
                self.assertEqual(s_merge, 200)
                st_merge = json.loads(raw_merge)
                self.assertEqual(len(st_merge["layers"]), 1)

                # 2. Extract selection into new layer atomically + rotate_cw
                base_layer = st_merge["layers"][0]["id"]
                s_ext, _, raw_ext = _http_call(
                    f"{srv.url}/api/command",
                    method="POST",
                    headers=hdr,
                    payload={
                        "ops": [
                            {"op": "layer_add", "id": "sel_part", "name": "选区层"},
                            {"op": "region_copy", "source_layer": base_layer, "source_frame": 0, "layer": "sel_part", "frame": 0, "rect": [2, 2, 4, 4], "x": 2, "y": 2},
                            {"op": "clear", "layer": base_layer, "frame": 0, "clip": [2, 2, 4, 4]},
                            {"op": "select", "layer": "sel_part"},
                            {"op": "selection_set"},
                        ],
                        "label": "extract",
                    },
                )
                self.assertEqual(s_ext, 200)
                st_ext = json.loads(raw_ext)
                self.assertEqual(len(st_ext["layers"]), 2)
                self.assertTrue(st_ext["cel_matrix"]["sel_part"][0])

                s_rot, _, _ = _http_call(
                    f"{srv.url}/api/command",
                    method="POST",
                    headers=hdr,
                    payload={"ops": [{"op": "region_transform", "rect": [2, 2, 4, 4], "kind": "rotate_cw"}], "label": "rot"},
                )
                self.assertEqual(s_rot, 200)

                # 3. Color replace across multiple frames + animation tag set & delete
                s_rep, _, raw_rep = _http_call(
                    f"{srv.url}/api/command",
                    method="POST",
                    headers=hdr,
                    payload={
                        "ops": [
                            {"op": "replace", "frame": 0, "layer": "sel_part", "old_color": "#ff5500ff", "color": "#22cc88ff"},
                            {"op": "tag_set", "name": "walk_clip", "start": 0, "end": 1, "direction": "pingpong"},
                        ],
                        "label": "rep+tag",
                    },
                )
                self.assertEqual(s_rep, 200)
                st_rep = json.loads(raw_rep)
                self.assertTrue(any(t["name"] == "walk_clip" and t["direction"] == "pingpong" for t in st_rep["tags"]))

                s_tdel, _, raw_tdel = _http_call(
                    f"{srv.url}/api/command",
                    method="POST",
                    headers=hdr,
                    payload={"ops": [{"op": "tag_delete", "name": "walk_clip"}], "label": "del tag"},
                )
                self.assertEqual(s_tdel, 200)
                self.assertEqual(json.loads(raw_tdel)["tags"], [])
            finally:
                srv.close()

    def test_milestone2_pixelize_dry_run_crop_and_ref_overlay_ui(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            srv = StudioServer(
                doc=Document(16, 16, "OriginalCanvas"),
                workspace=root / "work",
                runtime=root / "run",
                enable_bridge=False,
            )
            hdr = {"X-Studio-Token": srv.studio_token}
            try:
                # 64x32 split sheet: red left (x=0..31), pure vivid blue right (x=32..63)
                sheet = Image.new("RGBA", (64, 32), (0, 0, 0, 0))
                for y in range(4, 28):
                    for x in range(4, 28):
                        sheet.putpixel((x, y), (220, 40, 40, 255))
                    for x in range(36, 60):
                        sheet.putpixel((x, y), (30, 120, 240, 255))
                buf = io.BytesIO()
                sheet.save(buf, format="PNG")
                data_url = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")

                # 1. Dry-run preview cropping only the right-half blue prop (x=32, y=0, w=32, h=32)
                s_dry, _, raw_dry = _http_call(
                    f"{srv.url}/api/pixelize-upload",
                    method="POST",
                    headers=hdr,
                    payload={
                        "filename": "two_props.png",
                        "data_url": data_url,
                        "crop_rect": [32, 0, 32, 32],
                        "width": 16,
                        "height": 16,
                        "colors": 4,
                        "method": "area",
                        "cleanup": True,
                        "auto_cutout": False,
                        "apply": False,
                    },
                )
                self.assertEqual(s_dry, 200)
                dry_res = json.loads(raw_dry)
                self.assertTrue(dry_res["dry_run"])
                self.assertEqual(len(dry_res["images_png"]), 2)
                self.assertEqual((dry_res["width"], dry_res["height"]), (16, 16))
                # Preview palette should reflect blue region and exclude cropped red half
                self.assertTrue(any(int(h[5:7], 16) > 200 for h in dry_res["palette"] if len(h) >= 7))
                self.assertFalse(any(int(h[1:3], 16) > 180 and int(h[5:7], 16) < 80 for h in dry_res["palette"] if len(h) >= 7))

                # Active canvas must remain untouched during dry-run preview
                _, _, raw_st = _http_call(f"{srv.url}/api/state", headers=hdr)
                self.assertEqual(json.loads(raw_st)["name"], "OriginalCanvas")

                # 2. Apply crop pixelize to create new canvas
                s_app, _, raw_app = _http_call(
                    f"{srv.url}/api/pixelize-upload",
                    method="POST",
                    headers=hdr,
                    payload={
                        "filename": "two_props.png",
                        "data_url": data_url,
                        "crop_rect": [32, 0, 32, 32],
                        "width": 16,
                        "height": 16,
                        "colors": 4,
                        "method": "area",
                        "cleanup": True,
                        "auto_cutout": False,
                        "apply": True,
                    },
                )
                self.assertEqual(s_app, 200)
                self.assertEqual(json.loads(raw_app)["name"], "two_props")

                _, _, raw_html = _http_call(f"{srv.url}/")
                html = raw_html.decode("utf-8")
                for marker in ("pix-src-canvas", "pix-out-img", "pix-cutout-tol", "btn-ref-overlay", "ref-overlay-bar"):
                    self.assertIn(marker, html)
                _, _, raw_js = _http_call(f"{srv.url}/assets/app.js")
                js_txt = raw_js.decode("utf-8")
                for marker in ("requestPixelizePreview", "state.pixelizeCrop", "refOverlay", "renderPixelizeSourceCanvas"):
                    self.assertIn(marker, js_txt)
            finally:
                srv.close()

    def test_milestone3_export_exclude_layers_and_merge_projects_godot(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            ws_proj = root / "work" / "projects"
            ws_proj.mkdir(parents=True, exist_ok=True)

            # Peer walk project (16x16, 2 frames, tag "walk", unregistered on shelf) with matching shadow layer name
            walk_doc = Document(16, 16, "walk")
            walk_doc.apply([
                {"op": "layer_set", "name": "01 阴影"},
                {"op": "rect", "x": 2, "y": 12, "width": 8, "height": 2, "color": "#111111ff"},
                {"op": "layer_add", "id": "walk_body", "name": "02 主体"},
                {"op": "rect", "layer": "walk_body", "x": 4, "y": 4, "width": 6, "height": 6, "color": "#22cc88ff"},
                {"op": "frame_add", "after": 0, "copy_from": 0},
                {"op": "tag_set", "name": "walk", "start": 0, "end": 1, "direction": "forward"},
            ], "walk clip")
            walk_path = ws_proj / "walk.pixloom"
            walk_doc.save(walk_path)

            # Different-size project should be excluded by /api/merge-candidates
            other_doc = Document(32, 32, "big_prop")
            other_doc.save(ws_proj / "big_prop.pixloom")

            # Active idle doc (16x16, 2 frames, shadow + body layers)
            idle_doc = Document(16, 16, "idle")
            idle_doc.apply([
                {"op": "layer_set", "name": "01 阴影"},
                {"op": "rect", "x": 2, "y": 12, "width": 8, "height": 2, "color": "#111111ff"},
                {"op": "layer_add", "id": "body", "name": "02 主体"},
                {"op": "rect", "layer": "body", "x": 4, "y": 4, "width": 6, "height": 6, "color": "#ff8822ff"},
                {"op": "frame_add", "after": 0, "copy_from": 0},
                {"op": "tag_set", "name": "idle", "start": 0, "end": 1, "direction": "forward"},
            ], "idle clip")
            base_shadow_id = idle_doc.layers[0].id

            srv = StudioServer(doc=idle_doc, workspace=root / "work", runtime=root / "run", enable_bridge=False)
            hdr = {"X-Studio-Token": srv.studio_token}
            try:
                # Merge-candidates API must discover unregistered same-size peer `walk.pixloom`
                s_cand, _, raw_cand = _http_call(f"{srv.url}/api/merge-candidates", headers=hdr)
                self.assertEqual(s_cand, 200)
                cands = json.loads(raw_cand)["candidates"]
                cand_names = [c["name"] for c in cands]
                self.assertIn("walk", cand_names)
                self.assertNotIn("big_prop", cand_names)

                # Pass ONLY base project's shadow layer ID (as UI checkboxes do); backend must also exclude same-named shadow layer in merged peer
                s_exp, _, raw_exp = _http_call(
                    f"{srv.url}/api/export",
                    method="POST",
                    headers=hdr,
                    payload={
                        "kind": "sheet",
                        "sheet_format": "godot",
                        "scale": 1,
                        "path": "courier_bundle.png",
                        "exclude_layers": [base_shadow_id],
                        "merge_projects": [str(walk_path)],
                    },
                )
                self.assertEqual(s_exp, 200)
                res = json.loads(raw_exp)
                self.assertTrue(res["ok"])
                self.assertEqual(res["merged_frames"], 4)
                self.assertIn("godot_hint", res)

                png_path = Path(res["path"])
                tres_path = png_path.with_suffix(".tres")
                self.assertTrue(png_path.is_file())
                self.assertTrue(tres_path.is_file())
                tres_txt = tres_path.read_text(encoding="utf-8")
                self.assertIn('&"idle"', tres_txt)
                self.assertIn('&"walk"', tres_txt)

                # Verify shadow pixels (y=12) were excluded from BOTH idle frame 0 and walk frame 2 while body pixels remain
                with Image.open(png_path) as atlas:
                    self.assertEqual(atlas.size, (64, 16))
                    self.assertEqual(atlas.getpixel((4, 12))[3], 0)
                    self.assertEqual(atlas.getpixel((4, 4))[0], 255)
                    self.assertEqual(atlas.getpixel((36, 12))[3], 0)
                    self.assertEqual(atlas.getpixel((36, 4))[1], 0xcc)

                # Verify active document shadow layer remained visible (non-destructive)
                _, _, raw_st = _http_call(f"{srv.url}/api/state", headers=hdr)
                self.assertTrue(json.loads(raw_st)["layers"][0]["visible"])

                _, _, raw_html = _http_call(f"{srv.url}/")
                html = raw_html.decode("utf-8")
                for marker in ("export-tag-select", "export-exclude-list", "export-merge-list"):
                    self.assertIn(marker, html)
                _, _, raw_js = _http_call(f"{srv.url}/assets/app.js")
                self.assertIn("populateExportOptions", raw_js.decode("utf-8"))
            finally:
                srv.close()


if __name__ == "__main__":
    unittest.main()
