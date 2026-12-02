"""Subprocess tests for the standalone out-of-the-box CLI (no background editor needed)."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from PIL import Image, ImageDraw


class StandaloneCliTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def run_cli(self, *args):
        proc = subprocess.run(
            [sys.executable, "-m", "pixel_workbench.cli", *map(str, args)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
        )
        self.assertEqual(proc.returncode, 0, msg=f"CLI failed: {proc.stderr}\n{proc.stdout}")
        return json.loads(proc.stdout)

    def test_palettes_and_ramp(self):
        all_p = self.run_cli("palettes")
        self.assertTrue(all_p["ok"])
        self.assertIn("sweetie16", all_p["palettes"])
        one = self.run_cli("palettes", "--name", "pico8")
        self.assertEqual(one["count"], 16)
        ramp = self.run_cli("palettes", "--ramp", "#3978a8ff", "--steps", "5")
        self.assertEqual(len(ramp["ramp"]), 5)

    def test_pixelize_standalone_with_project_and_cutout(self):
        src = self.root / "photo.png"
        im = Image.new("RGBA", (128, 128), (240, 240, 240, 255))
        ImageDraw.Draw(im).ellipse((28, 28, 100, 100), fill=(40, 120, 210, 255))
        im.save(src)

        out_png = self.root / "sprite.png"
        out_proj = self.root / "sprite.pixloom"
        res = self.run_cli(
            "pixelize", src, out_png,
            "--width", "32", "--height", "32", "--palette", "sweetie16",
            "--dither", "bayer4", "--cutout", "--cleanup", "--scale", "2",
            "--project", out_proj,
        )
        self.assertTrue(res["ok"])
        self.assertEqual((res["width"], res["height"]), (64, 64))
        self.assertTrue(out_png.exists() and out_proj.exists())
        with Image.open(out_png) as rendered:
            self.assertEqual(rendered.size, (64, 64))
            self.assertEqual(rendered.getpixel((0, 0))[3], 0)

    def test_render_new_draw_preview_inspect_export_info(self):
        spec = self.root / "spec.json"
        spec.write_text(json.dumps({
            "width": 16,
            "height": 16,
            "name": "Slime",
            "palette": "sweetie16",
            "ops": [
                {"op": "polygon", "points": [[3, 12], [5, 5], [11, 5], [13, 12]], "color": "#38b764ff"},
                {"op": "auto_shade", "light": "top_left"},
                {"op": "outline", "mode": "selective"},
                {"op": "frame_add", "copy_from": 0, "duration_ms": 180},
                {"op": "translate", "frame": 1, "dx": 0, "dy": -1},
                {"op": "tag_set", "name": "idle", "start": 0, "end": 1, "direction": "pingpong"},
            ],
        }), encoding="utf-8")

        gif_out = self.root / "slime.gif"
        proj_out = self.root / "slime.pixloom"
        res = self.run_cli("render", spec, gif_out, "--scale", "2", "--save", proj_out)
        self.assertTrue(res["ok"])
        self.assertEqual(res["kind"], "gif")
        self.assertTrue(gif_out.exists() and proj_out.exists())

        info = self.run_cli("info", proj_out)
        self.assertEqual(info["width"], 16)
        self.assertEqual(len(info["frames"]), 2)

        insp = self.run_cli("inspect", proj_out, "--rect", "0", "0", "8", "8")
        self.assertEqual(len(insp["rows"]), 8)

        prev = self.root / "sheet_preview.png"
        self.run_cli("preview", proj_out, prev, "--contact-sheet", "--scale", "2")
        self.assertTrue(prev.exists())

        sheet = self.root / "atlas.png"
        exp = self.run_cli("export", proj_out, sheet, "--kind", "sheet", "--sheet-format", "godot", "--scale", "2")
        self.assertTrue(exp["ok"])
        self.assertTrue(sheet.exists() and sheet.with_suffix(".json").exists() and sheet.with_suffix(".tres").exists())

        # Create blank + incremental draw
        proj2 = self.root / "blank.pixloom"
        self.run_cli("new", proj2, "16", "16", "--palette", "pico8")
        ops2 = self.root / "ops2.json"
        ops2.write_text(json.dumps([{"op": "rect", "x": 2, "y": 2, "width": 4, "height": 4, "color": "#ff004dff"}]), encoding="utf-8")
        prev2 = self.root / "prev2.png"
        draw_res = self.run_cli("draw", proj2, ops2, "--output", prev2, "--scale", "4")
        self.assertEqual(draw_res["revision"], 1)
        self.assertTrue(prev2.exists())

        # validate & preview --card & setup
        val_res = self.run_cli("validate", proj_out)
        self.assertTrue(val_res["ok"])
        self.assertIn("score", val_res)
        self.assertIn("unique_colors", val_res)

        card_out = self.root / "card.png"
        card_res = self.run_cli("preview", proj_out, card_out, "--card", "--scale", "4")
        self.assertTrue(card_res["ok"])
        self.assertTrue(card_out.exists())

        codex_setup = self.run_cli("setup", "--client", "codex")
        self.assertIn("pixel-loom", codex_setup["config_toml"])

        cfg_path = self.root / "mcp.json"
        skills_dir = self.root / "skills_dest"
        claude_setup = self.run_cli("setup", "--client", "claude", "--config", cfg_path, "--install-skill", skills_dir)
        self.assertTrue(cfg_path.exists())
        self.assertIn("pixel-loom", json.loads(cfg_path.read_text(encoding="utf-8"))["mcpServers"])
        self.assertTrue((skills_dir / "pixel-loom" / "SKILL.md").exists())

        # TOML setup upsert + backup + render --overwrite + webp/matte + dark backdrop
        toml_path = self.root / "config.toml"
        toml_path.write_text('model = "test"\n\n[mcp_servers.pixel-loom]\ncommand = "old"\n', encoding="utf-8")
        codex_write = self.run_cli("setup", "--client", "codex", "--config", toml_path)
        self.assertTrue(Path(codex_write["backup"]).exists())
        self.assertEqual(toml_path.read_text(encoding="utf-8").count("[mcp_servers.pixel-loom]"), 1)

        dark_sheet = self.root / "dark_sheet.png"
        self.run_cli("preview", proj_out, dark_sheet, "--contact-sheet", "--backdrop", "dark", "--scale", "2")
        self.assertTrue(dark_sheet.exists())

        webp_out = self.root / "slime.webp"
        self.run_cli("render", spec, webp_out, "--kind", "webp", "--scale", "2", "--overwrite")
        self.assertTrue(webp_out.exists())
        gif_matte = self.root / "slime_matte.gif"
        self.run_cli("export", proj_out, gif_matte, "--kind", "gif", "--scale", "2", "--matte", "#161c2c", "--overwrite")
        self.assertTrue(gif_matte.exists())


if __name__ == "__main__":
    unittest.main()
