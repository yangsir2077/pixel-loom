"""End-to-end tests for the streamlined 9-tool headless MCP server (in-process + real stdio)."""
import asyncio
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from PIL import Image, ImageDraw


EXPECTED_TOOLS = {
    "pixel_canvas",
    "pixel_draw",
    "pixel_pixelize",
    "pixel_preview",
    "pixel_inspect",
    "pixel_export",
    "pixel_palettes",
    "pixel_validate",
    "pixel_help",
}


class McpV2Tests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.data_dir = self.root / "data"
        self.workspace = self.root / "workspace"
        self.workspace.mkdir(parents=True, exist_ok=True)

    def test_in_process_9_tools_headless(self):
        from pixel_workbench import mcp_server, paths
        from pixel_workbench.service import DocumentService

        old_env = os.environ.get("PIXEL_LOOM_HEADLESS")
        os.environ["PIXEL_LOOM_HEADLESS"] = "1"
        mcp_server._backend._service = DocumentService(workspace=self.workspace, runtime=self.data_dir)
        try:
            tools = {t.name for t in mcp_server.server._tool_manager.list_tools()}
            self.assertEqual(tools, EXPECTED_TOOLS)

            # 1. palettes & help
            pal = mcp_server.pixel_palettes(name="sweetie16")
            self.assertFalse(pal.isError)
            self.assertEqual(pal.structuredContent["count"], 16)
            ramp = mcp_server.pixel_palettes(ramp_color="#3978a8ff", steps=5)
            self.assertEqual(len(ramp.structuredContent["ramp"]), 5)
            hlp = mcp_server.pixel_help(operation="auto_shade")
            self.assertEqual(hlp.structuredContent["operation"], "auto_shade")

            # 2. canvas new + draw + validate
            c = mcp_server.pixel_canvas(action="new", width=32, height=32, name="Knight", palette="sweetie16")
            self.assertFalse(c.isError)
            val = mcp_server.pixel_validate(
                ops=[{"op": "rect", "x": 8, "y": 8, "width": 16, "height": 16, "color": "#3b5dc9ff"}],
                comparison=True,
            )
            self.assertFalse(val.isError)
            self.assertIn("audit", val.structuredContent)
            self.assertTrue(any(item.type == "image" for item in val.content))

            # Standalone pixel-art quality audit without ops
            audit_only = mcp_server.pixel_validate()
            self.assertFalse(audit_only.isError)
            self.assertEqual(audit_only.structuredContent["audit"]["opaque_pixels"], 0)

            drawn = mcp_server.pixel_draw(
                ops=[
                    {"op": "polygon", "points": [[8, 24], [12, 8], [20, 8], [24, 24]], "color": "#3b5dc9ff", "symmetry": "x"},
                    {"op": "pixels", "points": [[13, 14, "#ffcd75ff"], [18, 14, "#ffcd75ff"]]},
                    {"op": "auto_shade", "light": "top_left"},
                    {"op": "outline", "mode": "selective"},
                ],
                label="Draw knight",
            )
            self.assertFalse(drawn.isError)
            self.assertTrue(any(item.type == "image" for item in drawn.content))

            # 3. inspect & preview
            insp = mcp_server.pixel_inspect(rect=[8, 8, 16, 16])
            self.assertEqual(len(insp.structuredContent["rows"]), 16)
            prev = mcp_server.pixel_preview(view="frame", scale=4)
            self.assertTrue(any(item.type == "image" for item in prev.content))

            # 4. direct export without review gate
            out_png = self.workspace / "knight.png"
            exp = mcp_server.pixel_export(path=str(out_png), kind="png", scale=2)
            self.assertFalse(exp.isError)
            self.assertTrue(out_png.exists())

            # 5. pixelize local image
            src = self.workspace / "photo.png"
            im = Image.new("RGBA", (96, 96), (255, 255, 255, 255))
            ImageDraw.Draw(im).ellipse((20, 20, 76, 76), fill=(210, 80, 60, 255))
            im.save(src)
            pix = mcp_server.pixel_pixelize(path=str(src), width=24, height=24, palette_preset="sweetie16", dither="bayer4", auto_cutout=True)
            self.assertFalse(pix.isError)
            self.assertTrue(any(item.type == "image" for item in pix.content))
            self.assertEqual(pix.structuredContent["width"], 24)
        finally:
            mcp_server._backend._service = None
            if old_env is None:
                os.environ.pop("PIXEL_LOOM_HEADLESS", None)
            else:
                os.environ["PIXEL_LOOM_HEADLESS"] = old_env

    def test_real_stdio_mcp_client_end_to_end(self):
        src = self.workspace / "input.png"
        im = Image.new("RGBA", (64, 64), (30, 40, 70, 255))
        ImageDraw.Draw(im).rectangle((16, 16, 48, 48), fill=(240, 180, 60, 255))
        im.save(src)
        out_png = self.workspace / "exported.png"

        async def scenario():
            params = StdioServerParameters(
                command=sys.executable,
                args=[
                    "-m", "pixel_workbench", "--mcp", "--headless",
                    "--data-dir", str(self.data_dir),
                    "--workspace", str(self.workspace),
                ],
                cwd=str(Path(__file__).resolve().parents[1]),
            )
            async with stdio_client(params) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    listed = await session.list_tools()
                    self.assertEqual({t.name for t in listed.tools}, EXPECTED_TOOLS)

                    r1 = await session.call_tool("pixel_canvas", {"action": "new", "width": 16, "height": 16, "palette": "pico8"})
                    self.assertFalse(r1.isError)

                    r2 = await session.call_tool("pixel_draw", {
                        "ops": [{"op": "rect", "x": 4, "y": 4, "width": 8, "height": 8, "color": "#ff004dff"}]
                    })
                    self.assertFalse(r2.isError)
                    self.assertTrue(any(c.type == "image" for c in r2.content))

                    r3 = await session.call_tool("pixel_pixelize", {
                        "path": str(src), "width": 16, "height": 16, "colors": 4, "apply": True
                    })
                    self.assertFalse(r3.isError)
                    self.assertTrue(any(c.type == "image" for c in r3.content))

                    r4 = await session.call_tool("pixel_export", {"path": str(out_png), "kind": "png", "scale": 2})
                    self.assertFalse(r4.isError)
                    self.assertTrue(out_png.exists())

        asyncio.run(scenario())


if __name__ == "__main__":
    unittest.main()
