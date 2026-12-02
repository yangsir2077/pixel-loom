"""Tests for pixel_art algorithms, upgraded drawing ops, blend modes and v1/v2 legacy roundtrip."""
from pathlib import Path
import tempfile
import unittest

import numpy as np
from PIL import Image, ImageDraw

from pixel_workbench.model import Document, PixelError, pixels
from pixel_workbench.pixel_art import (
    PALETTES,
    audit_pixel_art,
    detect_pixel_grid,
    get_palette,
    hue_shift_ramp,
    list_palettes,
    oklab_to_srgb,
    pixelize_image,
    rotsprite_rotate,
    srgb_to_oklab,
)


class PixelArtEngineTests(unittest.TestCase):
    def test_curated_palettes_and_oklab_roundtrip(self):
        palettes = list_palettes()
        self.assertIn("sweetie16", palettes)
        self.assertIn("pico8", palettes)
        self.assertIn("endesga32", palettes)
        self.assertEqual(palettes["pico8"]["count"], 16)
        self.assertTrue(get_palette("sweetie16")[0].endswith("00"))

        ramp = hue_shift_ramp("#3978a8ff", steps=5)
        self.assertEqual(len(ramp), 5)
        self.assertEqual(ramp[2], "#3978a8ff")

        sample = np.array([[0, 0, 0], [255, 255, 255], [220, 60, 40], [45, 130, 210]], dtype=np.uint8)
        rt = oklab_to_srgb(srgb_to_oklab(sample))
        self.assertTrue(np.all(np.abs(rt.astype(int) - sample.astype(int)) <= 2))

    def test_pixelize_auto_grid_detection_and_halo_free_area_downsample(self):
        # 1) Upscaled 8x8 pixel sprite with 1px inner details (4x block size -> 32x32)
        tiny = Image.new("RGBA", (8, 8))
        for y in range(8):
            for x in range(8):
                if 1 <= x <= 6 and 1 <= y <= 6:
                    tiny.putpixel((x, y), (220, 60, 50, 255))
        tiny.putpixel((3, 3), (255, 240, 120, 255))
        tiny.putpixel((4, 4), (40, 50, 90, 255))
        upscaled = tiny.resize((32, 32), Image.Resampling.NEAREST)
        self.assertEqual(detect_pixel_grid(upscaled), 4)
        out, pal, meta = pixelize_image(upscaled, 8, 8, colors=8, method="auto")
        self.assertEqual(meta["detected_grid"], 4)
        self.assertEqual(out.size, (8, 8))
        self.assertEqual(out.getpixel((3, 3)), (255, 240, 120, 255))
        self.assertEqual(out.getpixel((2, 2)), (220, 60, 50, 255))
        self.assertEqual(out.getpixel((0, 0)), (0, 0, 0, 0))

        # 2) Anti-aliased sprite on transparent background: area downsample must not create dark edge halos
        aa = Image.new("RGBA", (128, 128), (0, 0, 0, 0))
        ImageDraw.Draw(aa).ellipse((24, 24, 104, 104), fill=(255, 240, 120, 255))
        out_aa, _, meta_aa = pixelize_image(aa, 32, 32, colors=8, method="area", dither="bayer4")
        self.assertEqual(meta_aa["method_used"], "area")
        visible = [p for p in pixels(out_aa) if p[3] > 0]
        self.assertTrue(visible)
        # Every visible pixel must stay bright yellow, never darkened by transparent (0,0,0,0) bleed
        self.assertTrue(all(p[0] > 180 and p[1] > 160 for p in visible))

    def test_pixelize_dither_palette_cutout_and_cleanup(self):
        # Gradient image on solid white background
        img = Image.new("RGBA", (64, 64), (255, 255, 255, 255))
        d = ImageDraw.Draw(img)
        for y in range(16, 48):
            c = int(80 + (y - 16) * 4)
            d.line((16, y, 47, y), fill=(c, 40, 60, 255))
        img.putpixel((2, 2), (200, 10, 10, 255))  # stray corner dot outside subject

        for dither in ("none", "bayer2", "bayer4", "floyd"):
            out, pal, _ = pixelize_image(
                img, 24, 24, colors=8, palette="sweetie16", dither=dither, auto_cutout=True, cleanup=True
            )
            self.assertEqual(out.size, (24, 24))
            allowed = set(PALETTES["sweetie16"])
            self.assertTrue(set(pal) <= allowed)
            # Corner white background was removed by cutout
            self.assertEqual(out.getpixel((0, 0)), (0, 0, 0, 0))

    def test_native_ops_pixels_symmetry_gradient_autoshade_outline_cleanup_blend(self):
        doc = Document(24, 24)
        self.assertFalse(doc.strict_palette)
        doc.apply([
            {"op": "palette_preset", "name": "sweetie16"},
            {"op": "palette_ramp", "color": "#3b5dc9ff", "steps": 5},
            {"op": "pixels", "points": [[4, 4, "#ff0000"], [5, 4, "#00ff00"]], "symmetry": "x"},
        ])
        comp = doc.composite()
        self.assertEqual(comp.getpixel((4, 4)), (255, 0, 0, 255))
        self.assertEqual(comp.getpixel((19, 4)), (255, 0, 0, 255))  # mirrored across x=12

        # Symmetry erase also mirrors
        doc.apply([{"op": "pixel", "x": 4, "y": 4, "color": "#00000000", "symmetry": "x"}])
        comp2 = doc.composite()
        self.assertEqual(comp2.getpixel((4, 4))[3], 0)
        self.assertEqual(comp2.getpixel((19, 4))[3], 0)

        # Gradient, auto_shade, selective outline, cleanup
        doc2 = Document(16, 16)
        doc2.apply([
            {"op": "rect", "x": 4, "y": 4, "width": 8, "height": 8, "color": "#41a6f6ff", "filled": True},
            {"op": "auto_shade", "light": "top_left", "strength": 0.4, "thickness": 1},
            {"op": "outline", "mode": "selective", "darken": 0.45},
            {"op": "pixel", "x": 0, "y": 0, "color": "#ffffffff"},  # orphan dot
            {"op": "cleanup", "despeckle": True, "dejag": True},
        ])
        img = doc2.composite()
        self.assertEqual(img.getpixel((0, 0))[3], 0)  # orphan despeckled
        self.assertNotEqual(img.getpixel((4, 4)), img.getpixel((11, 11)))  # lit vs shaded rim
        self.assertEqual(img.getpixel((3, 5))[3], 255)  # selective outer outline created

        # Gradient + layer blend_mode + merge_down
        doc3 = Document(16, 16)
        doc3.apply([
            {"op": "gradient", "rect": [0, 0, 16, 16], "colors": ["#29366fff", "#73eff7ff"], "direction": "vertical", "dither": "bayer4"},
            {"op": "layer_add", "id": "shade", "name": "shade"},
            {"op": "rect", "layer": "shade", "x": 0, "y": 0, "width": 16, "height": 16, "color": "#808080ff"},
            {"op": "layer_set", "layer": "shade", "blend_mode": "multiply", "opacity": 200},
        ])
        blended = doc3.composite().tobytes()
        doc3.apply([{"op": "layer_merge_down", "layer": "shade"}])
        self.assertEqual(len(doc3.layers), 1)
        self.assertEqual(doc3.composite().tobytes(), blended)

    def test_rotsprite_rotate_and_legacy_metadata_roundtrip(self):
        patch = Image.new("RGBA", (8, 8))
        ImageDraw.Draw(patch).rectangle((2, 2, 5, 5), fill=(255, 0, 77, 255))
        rotated = rotsprite_rotate(patch, 45)
        self.assertGreater(rotated.width, 8)
        self.assertTrue(all(p in ((0, 0, 0, 0), (255, 0, 77, 255)) for p in pixels(rotated)))

        doc = Document(16, 16)
        doc.apply([
            {"op": "rect", "x": 4, "y": 4, "width": 6, "height": 4, "color": "#ef7d57ff"},
            {"op": "region_transform", "rect": [4, 4, 6, 4], "kind": "rotate", "angle": 30},
        ])
        self.assertIsNotNone(doc.composite().getbbox())

        # Legacy v2 metadata roundtrips cleanly without deleted modules
        raw = doc.to_dict()
        raw["format"] = "pixel-loom/v2"
        raw["protections"] = {"r1": {"layer": doc.layers[0].id, "frames": [doc.frame_ids[0]], "rect": [0, 0, 2, 2]}}
        raw["material"] = {"configured": True}
        raw["character_profile"] = {"name": "Hero"}
        reopened = Document.from_dict(raw)
        self.assertEqual(reopened.to_dict(), raw)

    def test_rim_light_stepped_radial_gradient_split_layers_animate_fx_and_audit(self):
        # 1) rim_light (cavity_rim between frame & inner cavity) + stepped radial gradient
        doc = Document(24, 24, name="LanternTest")
        doc.apply([
            {"op": "layer_set", "name": "chamber"},
            {"op": "rect", "layer": "chamber", "x": 6, "y": 6, "width": 12, "height": 12, "color": "#142c57ff", "filled": True},
            {"op": "gradient", "layer": "chamber", "clip_layer": "chamber",
             "colors": ["#ecffffff", "#2ea4c2ff", "#0e1f45ff"],
             "direction": "radial", "dither": "step", "center": [12, 12], "radius": 7.0},
            {"op": "layer_add", "name": "frame"},
            {"op": "rect", "layer": "frame", "x": 4, "y": 4, "width": 16, "height": 16, "color": "#d99d43ff", "filled": False, "size": 2},
            {"op": "layer_add", "name": "rim"},
            {"op": "rim_light", "layer": "rim", "source_layer": "frame", "against_layer": "chamber",
             "mode": "cavity_rim", "color": "#bdf8fcff", "secondary_color": "#4c8fa6ff",
             "center": [12, 12], "falloff_radius": 16.5, "thickness": 1},
        ])
        rim_cel = doc.layer("rim").cels[0]
        # Pixel on inner rim of frame (5, 11) touches chamber (6, 11) -> lit primary cyan; outer corner (4, 4) untouched
        self.assertEqual(rim_cel.getpixel((5, 11)), (189, 248, 252, 255))
        self.assertNotEqual(rim_cel.getpixel((5, 6)), (189, 248, 252, 255))  # radial falloff transitions at corners
        self.assertEqual(rim_cel.getpixel((4, 4))[3], 0)
        # Chamber center is pure stepped highlight
        self.assertEqual(doc.layer("chamber").cels[0].getpixel((12, 12)), (236, 255, 255, 255))

        # 2) animate_fx expands frames and animates cleanly
        doc.apply([
            {"op": "animate_fx", "effect": "pulse_glow", "layers": ["rim"], "frames": 4, "duration_ms": 110, "tag": "pulse"},
            {"op": "animate_fx", "effect": "flicker", "layers": ["chamber"], "frames": 4, "amplitude": 1.2},
            {"op": "animate_fx", "effect": "particles", "layers": ["rim"], "frames": 4, "count": 3, "rect": [7, 7, 10, 10]},
        ])
        self.assertEqual(len(doc.durations), 4)
        self.assertEqual(doc.tags["pulse"], {"start": 0, "end": 3, "direction": "forward"})

        # 3) split_layers across luminance / color / components + remaining effects
        for mode in ("by_luminance", "by_color", "by_components"):
            d2 = Document(16, 16)
            d2.apply([
                {"op": "rect", "x": 2, "y": 2, "width": 5, "height": 5, "color": "#181c2eff"},
                {"op": "rect", "x": 9, "y": 9, "width": 5, "height": 5, "color": "#ffffffff"},
                {"op": "split_layers", "mode": mode, "max_layers": 2, "keep_source": False},
            ])
            self.assertGreaterEqual(len(d2.layers), 2)

        for eff in ("bob", "shake", "swing", "squash_stretch"):
            d3 = Document(16, 16)
            d3.apply([
                {"op": "rect", "x": 6, "y": 3, "width": 4, "height": 10, "color": "#5be0ebff"},
                {"op": "animate_fx", "effect": eff, "frames": 4, "amplitude": 1.5, "pivot": [8, 3]},
            ])
            self.assertEqual(len(d3.durations), 4)

        # Composable stacking + swing top-pivot invariance + pulse_glow expand + particles sparkle
        comp_doc = Document(24, 24)
        comp_doc.apply([
            {"op": "rect", "x": 10, "y": 4, "width": 4, "height": 14, "color": "#f5c66aff"},
            {"op": "animate_fx", "effect": "flicker", "frames": 8, "amplitude": 1.4},
            {"op": "animate_fx", "effect": "swing", "frames": 8, "amplitude": 2.0, "pivot": [12, 4]},
        ])
        # Frame 2 (quarter-cycle peak): top pivot row y=4 stays fixed, bottom row y=17 shifts right
        f2 = comp_doc.composite(2)
        self.assertEqual(f2.getpixel((10, 4))[3], 255)
        self.assertEqual(f2.getpixel((10, 17))[3], 0)
        self.assertEqual(f2.getpixel((15, 17))[3], 255)

        glow_doc = Document(20, 20)
        glow_doc.apply([
            {"op": "rect", "x": 7, "y": 7, "width": 6, "height": 6, "color": "#5be0ebff"},
            {"op": "animate_fx", "effect": "pulse_glow", "frames": 8, "amplitude": 0.8, "expand": True},
            {"op": "animate_fx", "effect": "particles", "frames": 8, "count": 4, "rect": [5, 5, 10, 10], "sparkle": True},
        ])
        px_f0 = sum(1 for p in pixels(glow_doc.composite(0)) if p[3] > 0)
        px_f4 = sum(1 for p in pixels(glow_doc.composite(4)) if p[3] > 0)
        self.assertGreater(px_f0, px_f4)

        # 4) audit_pixel_art ignores intentional FX layers cleanly while catching subject orphans
        fx_doc = Document(20, 20)
        fx_doc.apply([
            {"op": "layer_set", "name": "body"},
            {"op": "rect", "layer": "body", "x": 6, "y": 6, "width": 8, "height": 8, "color": "#2ea4c2ff"},
            {"op": "layer_add", "name": "sparks"},
            {"op": "layer_set", "layer": "sparks", "blend_mode": "add", "opacity": 200},
            {"op": "pixel", "layer": "sparks", "x": 2, "y": 2, "color": "#ecffffff"},
            {"op": "layer_add", "name": "shadow"},
            {"op": "rect", "layer": "shadow", "x": 6, "y": 15, "width": 8, "height": 2, "color": "#0a0f1e77"},
        ])
        fx_report = audit_pixel_art(fx_doc, frame=0)
        self.assertEqual(fx_report["score"], 100)
        self.assertEqual(fx_report["orphan_pixels"], 0)
        self.assertEqual(fx_report["fx_layers"], 2)

        # Subject orphan dot still gets flagged
        doc.apply([{"op": "pixel", "layer": "frame", "frame": 0, "x": 0, "y": 0, "color": "#ffffffff"}])
        report = audit_pixel_art(doc, frame=0)
        self.assertGreaterEqual(report["orphan_pixels"], 1)
        self.assertIn([0, 0], report["orphan_samples"])
        self.assertTrue(any("orphan" in w for w in report["warnings"]))

        # 5) ramp_swap + full-alpha animated WebP, APNG, and matted GIF export
        fx_doc.apply([
            {"op": "frame_add", "copy_from": 0, "duration_ms": 90},
            {"op": "pixel", "layer": "sparks", "frame": 1, "x": 3, "y": 2, "color": "#ecffffff"},
            {"op": "ramp_swap", "layers": ["body"], "source": ["#2ea4c2ff"], "target": ["#f77622ff"], "tolerance": 0.05},
        ])
        self.assertEqual(fx_doc.layer("body").cels[0].getpixel((8, 8)), (247, 118, 34, 255))
        self.assertEqual(fx_doc.layer("body").cels[1].getpixel((8, 8)), (247, 118, 34, 255))

        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            webp_out = tmp_dir / "anim.webp"
            apng_out = tmp_dir / "anim.png"
            gif_matte_out = tmp_dir / "anim_matte.gif"
            fx_doc.export(webp_out, kind="webp", scale=2)
            fx_doc.export(apng_out, kind="apng", scale=2)
            fx_doc.export(gif_matte_out, kind="gif", scale=2, matte="#161c2c")
            self.assertTrue(webp_out.exists() and apng_out.exists() and gif_matte_out.exists())
            with Image.open(webp_out) as im_w:
                self.assertEqual(getattr(im_w, "n_frames", 1), 2)
                self.assertEqual(im_w.convert("RGBA").getpixel((0, 0))[3], 0)
            with Image.open(apng_out) as im_a:
                self.assertEqual(getattr(im_a, "n_frames", 1), 2)
            with Image.open(gif_matte_out) as im_g:
                self.assertEqual(getattr(im_g, "n_frames", 1), 2)
                self.assertEqual(im_g.convert("RGB").getpixel((0, 0)), (0x16, 0x1c, 0x2c))


if __name__ == "__main__":
    unittest.main()
