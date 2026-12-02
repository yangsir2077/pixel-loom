"""Core pixel-art algorithms: curated palettes, OKLab quantization, pixelization, shading and compositing."""
from __future__ import annotations

import colorsys
import math
from typing import Iterable

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFilter

PALETTE_DEFAULT = [
    "#00000000", "#181c2eff", "#30364fff", "#505977ff",
    "#79839bff", "#b1b9ccff", "#e4e8efff", "#ffffffff",
    "#743f5bff", "#b8526aff", "#eb7374ff", "#ffb69aff",
    "#a86435ff", "#df9445ff", "#f5c66aff", "#fff0a6ff",
    "#284d4aff", "#3b8069ff", "#6cbc8bff", "#b0e4a3ff",
    "#243d67ff", "#3978a8ff", "#65bad0ff", "#b1e9e3ff",
    "#543e7aff", "#8864b1ff", "#c29cd1ff", "#f1c4deff",
]

PALETTES: dict[str, list[str]] = {
    "default": PALETTE_DEFAULT,
    "pico8": [
        "#00000000", "#000000ff", "#1d2b53ff", "#7e2553ff", "#008751ff",
        "#ab5236ff", "#5f574fff", "#c2c3c7ff", "#fff1e8ff", "#ff004dff",
        "#ffa300ff", "#ffec27ff", "#00e436ff", "#29adffff", "#83769cff",
        "#ff77a8ff", "#ffccaaff",
    ],
    "sweetie16": [
        "#00000000", "#1a1c2cff", "#5d275dff", "#b13e53ff", "#ef7d57ff",
        "#ffcd75ff", "#a7f070ff", "#38b764ff", "#257179ff", "#29366fff",
        "#3b5dc9ff", "#41a6f6ff", "#73eff7ff", "#f4f4f4ff", "#94b0c2ff",
        "#566c86ff", "#333c57ff",
    ],
    "dawnbringer16": [
        "#00000000", "#140c1cff", "#442434ff", "#30346dff", "#4e4a4eff",
        "#854c30ff", "#346524ff", "#d04648ff", "#757161ff", "#597dceff",
        "#d27d2cff", "#8595a1ff", "#6daa2cff", "#d2aa99ff", "#6dc2caff",
        "#dad45eff", "#deeed6ff",
    ],
    "endesga32": [
        "#00000000", "#be4a2fff", "#d77643ff", "#ead4aaff", "#e4a672ff",
        "#b86f50ff", "#733e39ff", "#3e2731ff", "#a22633ff", "#e43b44ff",
        "#f77622ff", "#feae34ff", "#fee761ff", "#63c74dff", "#3e8948ff",
        "#265c42ff", "#193c3eff", "#124e89ff", "#0099dbff", "#2ce8f5ff",
        "#ffffffff", "#c0cbdcff", "#8b9bb4ff", "#5a6988ff", "#3a4466ff",
        "#262b44ff", "#181425ff", "#ff0044ff", "#68386cff", "#b55088ff",
        "#f6757aff", "#e8b796ff", "#c28569ff",
    ],
    "gameboy": [
        "#00000000", "#0f380fff", "#306230ff", "#8bac0fff", "#9bbc0fff",
    ],
    "grayscale8": [
        "#00000000", "#0f1014ff", "#282b33ff", "#494f5cff", "#6e7687ff",
        "#949db0ff", "#bac2d1ff", "#dee3ecff", "#ffffffff",
    ],
    "pastel16": [
        "#00000000", "#2f293eff", "#54486bff", "#8a7a9eff", "#f7f4f2ff",
        "#f6b7c3ff", "#f9d6b8ff", "#f8ecc2ff", "#cde7b0ff", "#a7dbc5ff",
        "#a8d5e5ff", "#b8c0f0ff", "#dec2ebff", "#e898a8ff", "#d4a383ff",
        "#7ea6b8ff", "#6f8f7eff",
    ],
    "resurrect64": [
        "#00000000", "#2e222fff", "#3e3546ff", "#625565ff", "#966c6cff",
        "#ab947aff", "#694f62ff", "#7f708aff", "#9babb2ff", "#c7dcd0ff",
        "#ffffffff", "#6e2727ff", "#b33831ff", "#ea4f36ff", "#f57d4aff",
        "#ae2334ff", "#e83b3bff", "#fb6b1dff", "#f79617ff", "#f9c22bff",
        "#7a3045ff", "#9e4539ff", "#cd683dff", "#e6904eff", "#fbb954ff",
        "#4c3e24ff", "#676633ff", "#a2a947ff", "#d5e04bff", "#fbff86ff",
        "#165a4cff", "#239063ff", "#1ebc73ff", "#91db69ff", "#cddf6cff",
        "#313638ff", "#374e4aff", "#547e64ff", "#92a984ff", "#b2ba90ff",
        "#0b5e65ff", "#0b8a8fff", "#0eaf9bff", "#30e1b9ff", "#8ff8e2ff",
        "#323353ff", "#484a77ff", "#4d65b4ff", "#4d9be6ff", "#8fd3ffff",
        "#45293fff", "#6b3e75ff", "#905ea9ff", "#a884f3ff", "#eaadedff",
        "#753c54ff", "#a24b6fff", "#cf657fff", "#ed8099ff", "#831c5dff",
        "#c32454ff", "#f04f78ff", "#f68181ff", "#fca790ff", "#fdcbb0ff",
    ],
}

BAYER2 = np.array([[0, 2], [3, 1]], dtype=np.float32) / 4.0 - 0.375
BAYER4 = (
    np.array(
        [
            [0, 8, 2, 10],
            [12, 4, 14, 6],
            [3, 11, 1, 9],
            [15, 7, 13, 5],
        ],
        dtype=np.float32,
    )
    / 16.0
    - 0.46875
)


def _hex(rgba_tuple: tuple[int, int, int, int]) -> str:
    return "#" + "".join(f"{int(v):02x}" for v in rgba_tuple)


def _parse_hex_rgba(value: str) -> tuple[int, int, int, int]:
    raw = value.strip().lstrip("#")
    if len(raw) == 6:
        return (int(raw[0:2], 16), int(raw[2:4], 16), int(raw[4:6], 16), 255)
    if len(raw) == 8:
        return (int(raw[0:2], 16), int(raw[2:4], 16), int(raw[4:6], 16), int(raw[6:8], 16))
    raise ValueError(f"Invalid hex color: {value!r}")


def list_palettes() -> dict[str, dict]:
    """Return all built-in curated pixel palettes with opaque color counts."""
    return {
        name: {
            "count": sum(1 for c in colors if not c.endswith("00")),
            "colors": list(colors),
        }
        for name, colors in PALETTES.items()
    }


def get_palette(name: str) -> list[str]:
    key = name.strip().lower()
    if key not in PALETTES:
        raise ValueError(f"Unknown palette {name!r}; available: {', '.join(PALETTES)}")
    return list(PALETTES[key])


def srgb_to_oklab(rgb_uint8: np.ndarray) -> np.ndarray:
    """Convert uint8 sRGB array (..., 3) to float32 OKLab (..., 3)."""
    c = np.asarray(rgb_uint8, dtype=np.float32) / 255.0
    linear = np.where(c <= 0.04045, c / 12.92, np.power(np.maximum((c + 0.055) / 1.055, 0.0), 2.4))
    r, g, b = linear[..., 0], linear[..., 1], linear[..., 2]
    l = np.cbrt(np.maximum(0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b, 0.0))
    m = np.cbrt(np.maximum(0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b, 0.0))
    s = np.cbrt(np.maximum(0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b, 0.0))
    L = 0.2104542553 * l + 0.7936177850 * m - 0.0040720468 * s
    a = 1.9779984951 * l - 2.4285922050 * m + 0.4505937099 * s
    b_ch = 0.0259040371 * l + 0.7827717662 * m - 0.8086757660 * s
    return np.stack([L, a, b_ch], axis=-1)


def oklab_to_srgb(lab: np.ndarray) -> np.ndarray:
    """Convert float32 OKLab array (..., 3) back to uint8 sRGB (..., 3)."""
    lab = np.asarray(lab, dtype=np.float32)
    L, a, b_ch = lab[..., 0], lab[..., 1], lab[..., 2]
    l_ = L + 0.3963377774 * a + 0.2158037573 * b_ch
    m_ = L - 0.1055613458 * a - 0.0638541728 * b_ch
    s_ = L - 0.0894841775 * a - 1.2914855480 * b_ch
    l = l_ * l_ * l_
    m = m_ * m_ * m_
    s = s_ * s_ * s_
    r = +4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s
    g = -1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s
    b = -0.0041960863 * l - 0.7034186147 * m + 1.7076147010 * s
    linear = np.clip(np.stack([r, g, b], axis=-1), 0.0, 1.0)
    srgb = np.where(linear <= 0.0031308, linear * 12.92, 1.055 * np.power(linear, 1.0 / 2.4) - 0.055)
    return np.clip(np.rint(srgb * 255.0), 0, 255).astype(np.uint8)


def _shift_hue_towards(hue: float, target_hue: float, amount: float) -> float:
    """Move hue along shortest arc toward target_hue by signed fraction amount."""
    diff = (target_hue - hue + 0.5) % 1.0 - 0.5
    return (hue + diff * amount) % 1.0


def hue_shift_ramp(
    base_rgba: tuple[int, int, int, int] | str,
    steps: int = 5,
    dark_shift: float = 0.22,
    light_shift: float = 0.18,
) -> list[str]:
    """Generate a hue-shifted pixel-art shading ramp from shadow (0) to highlight (steps-1)."""
    if isinstance(base_rgba, str):
        base_rgba = _parse_hex_rgba(base_rgba)
    steps = max(2, min(16, int(steps)))
    r, g, b, a = base_rgba
    h, s, v = colorsys.rgb_to_hsv(r / 255.0, g / 255.0, b / 255.0)
    mid = (steps - 1) / 2.0
    ramp: list[str] = []
    for i in range(steps):
        t = (i - mid) / max(mid, 1.0)  # -1 (shadow) .. 0 (base) .. +1 (highlight)
        if abs(t) < 1e-6:
            ramp.append(_hex((r, g, b, a if a else 255)))
            continue
        if t < 0:
            strength = -t
            nh = _shift_hue_towards(h, 0.67, dark_shift * strength) if s > 0.05 else h
            ns = min(1.0, s * (1.0 + 0.25 * strength) + (0.04 * strength if s > 0.02 else 0.0))
            nv = max(0.06, v * (1.0 - 0.58 * strength))
        else:
            strength = t
            nh = _shift_hue_towards(h, 0.14, light_shift * strength) if s > 0.05 else h
            ns = max(0.0, s * (1.0 - 0.30 * strength))
            nv = min(1.0, v + (1.0 - v) * (0.62 * strength))
        nr, ng, nb = colorsys.hsv_to_rgb(nh, ns, nv)
        ramp.append(_hex((round(nr * 255), round(ng * 255), round(nb * 255), a if a else 255)))
    return list(dict.fromkeys(ramp))


def detect_pixel_grid(image: Image.Image) -> int | None:
    """Detect uniform upscaled pixel-art block size >= 2 if clearly present."""
    rgba = image.convert("RGBA")
    w, h = rgba.size
    if w < 16 or h < 16:
        return None
    arr = np.asarray(rgba, dtype=np.int16)
    # Use RGB + Alpha diffs to detect block boundaries
    dx = np.abs(arr[:, 1:, :] - arr[:, :-1, :]).sum(axis=(0, 2))
    dy = np.abs(arr[1:, :, :] - arr[:-1, :, :]).sum(axis=(1, 2))
    best_k = None
    best_score = 0.0
    max_k = min(24, w // 4, h // 4)
    for k in range(2, max_k + 1):
        bx = dx[k - 1 :: k]
        by = dy[k - 1 :: k]
        if len(bx) < 3 or len(by) < 3:
            continue
        interior_x = np.delete(dx, np.arange(k - 1, len(dx), k))
        interior_y = np.delete(dy, np.arange(k - 1, len(dy), k))
        if len(interior_x) == 0 or len(interior_y) == 0:
            continue
        cap_x = float(bx.sum()) / max(float(dx.sum()), 1.0)
        cap_y = float(by.sum()) / max(float(dy.sum()), 1.0)
        if cap_x < 0.8 or cap_y < 0.8:
            continue
        mean_bx = float(bx.mean())
        mean_by = float(by.mean())
        mean_ix = float(interior_x.mean()) + 1.0
        mean_iy = float(interior_y.mean()) + 1.0
        ratio = min(mean_bx / mean_ix, mean_by / mean_iy)
        active_x = float((bx > 0).mean())
        active_y = float((by > 0).mean())
        score = ratio * (0.5 + 0.5 * min(active_x, active_y))
        if w % k == 0 and h % k == 0:
            score *= 1.25
        if ratio > 4.5 and score > best_score:
            best_score = score
            best_k = k
    return best_k


def _place_fit(image: Image.Image, target_size: tuple[int, int], fit: str) -> tuple[Image.Image, tuple[int, int, int, int]]:
    """Compute resized source box and paste offset without premultiplication artifacts."""
    tw, th = target_size
    sw, sh = image.size
    if fit == "cover":
        scale = max(tw / sw, th / sh)
        cw = max(1, round(tw / scale))
        ch = max(1, round(th / scale))
        left = max(0, (sw - cw) // 2)
        top = max(0, (sh - ch) // 2)
        cropped = image.crop((left, top, min(sw, left + cw), min(sh, top + ch)))
        return cropped, (0, 0, tw, th)
    ratio = min(tw / sw, th / sh)
    rw = max(1, round(sw * ratio))
    rh = max(1, round(sh * ratio))
    ox = (tw - rw) // 2
    oy = (th - rh) // 2
    return image, (ox, oy, rw, rh)


def _resize_rgba_clean(image: Image.Image, target_size: tuple[int, int], resample: str, alpha_threshold: int) -> Image.Image:
    """Resize RGBA cleanly; 'area' premultiplies alpha to eliminate dark/white edge halos."""
    tw, th = target_size
    if image.size == (tw, th):
        out = image.copy()
        arr = np.asarray(out, dtype=np.uint8).copy()
        mask = arr[..., 3] >= alpha_threshold
        arr[~mask] = 0
        arr[mask, 3] = 255
        return Image.fromarray(arr, "RGBA")
    if resample == "nearest":
        resized = image.resize((tw, th), Image.Resampling.NEAREST)
        arr = np.asarray(resized, dtype=np.uint8).copy()
        mask = arr[..., 3] >= alpha_threshold
        arr[~mask] = 0
        arr[mask, 3] = 255
        return Image.fromarray(arr, "RGBA")
    if resample == "lanczos":
        # Still premultiply alpha so Lanczos doesn't pull transparent black/white into edges
        arr = np.asarray(image, dtype=np.float32)
        a = arr[..., 3:4] / 255.0
        rgb_pm = Image.fromarray(np.clip(np.rint(arr[..., :3] * a), 0, 255).astype(np.uint8), "RGB")
        a_img = Image.fromarray(arr[..., 3].astype(np.uint8), "L")
        rgb_r = np.asarray(rgb_pm.resize((tw, th), Image.Resampling.LANCZOS), dtype=np.float32)
        a_r = np.asarray(a_img.resize((tw, th), Image.Resampling.LANCZOS), dtype=np.float32)
    else:
        # "area": premultiply alpha + BOX filter when downscaling (or NEAREST when upscaling)
        arr = np.asarray(image, dtype=np.float32)
        a = arr[..., 3:4] / 255.0
        rgb_pm = Image.fromarray(np.clip(np.rint(arr[..., :3] * a), 0, 255).astype(np.uint8), "RGB")
        a_img = Image.fromarray(arr[..., 3].astype(np.uint8), "L")
        filt = Image.Resampling.BOX if (tw <= image.width and th <= image.height) else Image.Resampling.BILINEAR
        rgb_r = np.asarray(rgb_pm.resize((tw, th), filt), dtype=np.float32)
        a_r = np.asarray(a_img.resize((tw, th), filt), dtype=np.float32)
    mask = a_r >= float(alpha_threshold)
    out = np.zeros((th, tw, 4), dtype=np.uint8)
    if np.any(mask):
        denom = np.maximum(a_r[mask] / 255.0, 1e-4)[:, None]
        out[mask, :3] = np.clip(np.rint(rgb_r[mask] / denom), 0, 255).astype(np.uint8)
        out[mask, 3] = 255
    return Image.fromarray(out, "RGBA")


def _kmeans_oklab(lab_points: np.ndarray, k: int, iterations: int = 18) -> np.ndarray:
    """Deterministic K-Means++ in OKLab space; returns (k, 3) float32 centroids."""
    n = len(lab_points)
    if n <= k:
        return lab_points.copy()
    # Subsample deterministically for speed on large images
    if n > 12000:
        idx = np.linspace(0, n - 1, 12000, dtype=np.int32)
        sample = lab_points[idx]
    else:
        sample = lab_points
    # Deterministic K-Means++ initialization
    # Start with pixel nearest to median lightness to stay deterministic
    rng = np.random.default_rng(42)
    centroids = np.empty((k, 3), dtype=np.float32)
    # Pick deterministic first point: median L
    first_idx = int(np.argsort(sample[:, 0])[len(sample) // 2])
    centroids[0] = sample[first_idx]
    dist_sq = np.sum((sample - centroids[0]) ** 2, axis=1)
    for c in range(1, k):
        total = float(dist_sq.sum())
        if total <= 1e-12:
            centroids[c] = sample[rng.integers(0, len(sample))]
        else:
            probs = dist_sq / total
            next_idx = int(rng.choice(len(sample), p=probs))
            centroids[c] = sample[next_idx]
        new_dist = np.sum((sample - centroids[c]) ** 2, axis=1)
        dist_sq = np.minimum(dist_sq, new_dist)
    for _ in range(iterations):
        # Assign in chunks to bound peak memory
        dists = np.sum((sample[:, None, :] - centroids[None, :, :]) ** 2, axis=2)
        labels = np.argmin(dists, axis=1)
        new_centroids = centroids.copy()
        for c in range(k):
            members = sample[labels == c]
            if len(members) > 0:
                new_centroids[c] = members.mean(axis=0)
        if np.allclose(new_centroids, centroids, atol=1e-4):
            centroids = new_centroids
            break
        centroids = new_centroids
    return centroids


def quantize_oklab(
    image: Image.Image,
    colors: int = 16,
    palette: list[str] | str | None = None,
    dither: str = "none",
) -> tuple[Image.Image, list[str]]:
    """Quantize opaque pixels in OKLab perceptual space with optional Bayer/Floyd dithering."""
    if dither not in ("none", "bayer2", "bayer4", "floyd"):
        raise ValueError(f"Unsupported dither mode: {dither!r}")
    rgba = image.convert("RGBA")
    arr = np.asarray(rgba, dtype=np.uint8)
    h, w, _ = arr.shape
    mask = arr[..., 3] > 0
    if not np.any(mask):
        return Image.new("RGBA", (w, h)), ["#00000000"]

    fixed_palette: np.ndarray | None = None
    if palette is not None:
        raw_list = get_palette(palette) if isinstance(palette, str) else list(palette)
        opaque_rgbas = [_parse_hex_rgba(c)[:3] for c in raw_list if _parse_hex_rgba(c)[3] > 0]
        if not opaque_rgbas:
            raise ValueError("Palette must contain at least one opaque color")
        fixed_palette = np.array(opaque_rgbas, dtype=np.uint8)
        palette_lab = srgb_to_oklab(fixed_palette)
    else:
        visible_rgb = arr[mask, :3]
        unique_rgb = np.unique(visible_rgb, axis=0)
        if len(unique_rgb) <= colors:
            fixed_palette = unique_rgb
            palette_lab = srgb_to_oklab(fixed_palette)
        else:
            visible_lab = srgb_to_oklab(visible_rgb)
            centroids_lab = _kmeans_oklab(visible_lab, int(colors))
            # Snap centroids to exact sRGB uint8 and deduplicate
            cent_rgb = np.unique(oklab_to_srgb(centroids_lab), axis=0)
            fixed_palette = cent_rgb
            palette_lab = srgb_to_oklab(fixed_palette)

    out = np.zeros_like(arr)
    if dither in ("none", "bayer2", "bayer4"):
        img_lab = srgb_to_oklab(arr[..., :3])
        if dither in ("bayer2", "bayer4"):
            mat = BAYER2 if dither == "bayer2" else BAYER4
            mh, mw = mat.shape
            tiled = np.tile(mat, (math.ceil(h / mh), math.ceil(w / mw)))[:h, :w]
            # Scale dither strength in OKLab lightness proportional to palette step
            spread = max(0.05, min(0.18, 0.75 / max(len(fixed_palette), 2) ** 0.5))
            img_lab[..., 0] = np.clip(img_lab[..., 0] + tiled * spread, 0.0, 1.0)
        flat_lab = img_lab[mask]
        # Assign nearest OKLab color in batches
        assigned = np.empty(len(flat_lab), dtype=np.int32)
        chunk = 8192
        for start in range(0, len(flat_lab), chunk):
            end = start + chunk
            d2 = np.sum((flat_lab[start:end, None, :] - palette_lab[None, :, :]) ** 2, axis=2)
            assigned[start:end] = np.argmin(d2, axis=1)
        out[mask, :3] = fixed_palette[assigned]
        out[mask, 3] = 255
    else:
        # Floyd-Steinberg error diffusion in sRGB/OKLab-matched space, strictly inside opaque mask
        work = arr[..., :3].astype(np.float32)
        pal_f = fixed_palette.astype(np.float32)
        for y in range(h):
            for x in range(w):
                if not mask[y, x]:
                    continue
                old_rgb = np.clip(work[y, x], 0.0, 255.0)
                # Fast perceptual weighted RGB distance matching OKLab feel inside tight inner loop
                diff = pal_f - old_rgb
                dist = 2.0 * diff[:, 0] ** 2 + 4.0 * diff[:, 1] ** 2 + 3.0 * diff[:, 2] ** 2
                idx = int(np.argmin(dist))
                new_rgb = pal_f[idx]
                out[y, x, :3] = fixed_palette[idx]
                out[y, x, 3] = 255
                err = old_rgb - new_rgb
                if x + 1 < w and mask[y, x + 1]:
                    work[y, x + 1] += err * (7.0 / 16.0)
                if y + 1 < h:
                    if x - 1 >= 0 and mask[y + 1, x - 1]:
                        work[y + 1, x - 1] += err * (3.0 / 16.0)
                    if mask[y + 1, x]:
                        work[y + 1, x] += err * (5.0 / 16.0)
                    if x + 1 < w and mask[y + 1, x + 1]:
                        work[y + 1, x + 1] += err * (1.0 / 16.0)

    out_img = Image.fromarray(out, "RGBA")
    used_colors = sorted({_hex((int(c[0]), int(c[1]), int(c[2]), 255)) for c in out[mask, :3]})
    return out_img, ["#00000000", *used_colors]


def pixelize_image(
    image: Image.Image,
    width: int,
    height: int,
    *,
    colors: int = 16,
    fit: str = "contain",
    method: str = "auto",
    dither: str = "none",
    palette: list[str] | str | None = None,
    alpha_threshold: int = 128,
    edge_sharpen: float = 0.0,
    cleanup: bool = False,
    auto_cutout: bool = False,
    cutout_tolerance: int = 24,
) -> tuple[Image.Image, list[str], dict]:
    """High-quality local image-to-pixel pipeline: cutout -> grid/area resample -> OKLab quantize."""
    if method not in ("auto", "area", "nearest", "lanczos"):
        raise ValueError(f"Unknown pixelize method: {method!r}")
    if fit not in ("contain", "cover"):
        raise ValueError(f"Unknown fit mode: {fit!r}")
    src = image.convert("RGBA")
    if auto_cutout:
        from .cutout import cutout_image
        src = cutout_image(src, {"tolerance": int(cutout_tolerance), "connected": True})

    detected_grid = None
    effective_method = method
    if method == "auto":
        detected_grid = detect_pixel_grid(src)
        if detected_grid and (src.width // detected_grid) >= max(8, width // 2):
            # Snap to native pixel grid first via nearest center sampling
            gw = max(1, round(src.width / detected_grid))
            gh = max(1, round(src.height / detected_grid))
            src = src.resize((gw, gh), Image.Resampling.NEAREST)
            effective_method = "nearest" if (gw, gh) == (width, height) else "area"
        else:
            effective_method = "area"

    placed_src, (ox, oy, rw, rh) = _place_fit(src, (width, height), fit)
    resized = _resize_rgba_clean(placed_src, (rw, rh), effective_method, alpha_threshold)

    if edge_sharpen > 0.0:
        arr = np.asarray(resized, dtype=np.uint8)
        alpha_ch = resized.getchannel("A")
        rgb_sharp = resized.convert("RGB").filter(
            ImageFilter.UnsharpMask(radius=1.0, percent=min(200, int(edge_sharpen * 100)), threshold=2)
        )
        resized = rgb_sharp.convert("RGBA")
        resized.putalpha(alpha_ch)
        arr2 = np.asarray(resized, dtype=np.uint8).copy()
        arr2[arr[..., 3] == 0] = 0
        resized = Image.fromarray(arr2, "RGBA")

    canvas = Image.new("RGBA", (width, height))
    canvas.paste(resized, (ox, oy))
    quantized, used_palette = quantize_oklab(canvas, colors=colors, palette=palette, dither=dither)

    if cleanup:
        quantized = cleanup_pixels(quantized, despeckle=True, dejag=False)
        arr_q = np.asarray(quantized, dtype=np.uint8)
        mask_q = arr_q[..., 3] > 0
        used_palette = ["#00000000", *sorted({_hex((int(c[0]), int(c[1]), int(c[2]), 255)) for c in arr_q[mask_q, :3]})]

    meta = {
        "method_requested": method,
        "method_used": effective_method,
        "detected_grid": detected_grid,
        "dither": dither,
        "palette_colors": len(used_palette) - 1,
        "auto_cutout": auto_cutout,
        "cleanup": cleanup,
    }
    return quantized, used_palette, meta


def blend_layers(base_rgba: Image.Image, top_rgba: Image.Image, opacity: int = 255, blend_mode: str = "normal") -> Image.Image:
    """Composite top_rgba over base_rgba with opacity and pixel blend mode."""
    if blend_mode == "normal" and opacity == 255:
        return Image.alpha_composite(base_rgba, top_rgba)
    if blend_mode == "normal":
        top = top_rgba.copy()
        top.putalpha(top.getchannel("A").point(lambda a: a * opacity // 255))
        return Image.alpha_composite(base_rgba, top)

    base = np.asarray(base_rgba, dtype=np.float32)
    top = np.asarray(top_rgba, dtype=np.float32)
    ab = base[..., 3:4] / 255.0
    at = (top[..., 3:4] / 255.0) * (opacity / 255.0)
    a_out = at + ab * (1.0 - at)
    cb = base[..., :3] / 255.0
    ct = top[..., :3] / 255.0

    if blend_mode == "multiply":
        blended = cb * ct
    elif blend_mode == "screen":
        blended = 1.0 - (1.0 - cb) * (1.0 - ct)
    elif blend_mode == "add":
        blended = np.minimum(1.0, cb + ct)
    elif blend_mode == "overlay":
        blended = np.where(cb <= 0.5, 2.0 * cb * ct, 1.0 - 2.0 * (1.0 - cb) * (1.0 - ct))
    else:
        raise ValueError(f"Unsupported blend_mode: {blend_mode!r}")

    numer = (1.0 - at) * ab * cb + (1.0 - ab) * at * ct + ab * at * blended
    safe_a = np.maximum(a_out, 1e-6)
    rgb_out = np.where(a_out > 0.0, numer / safe_a, 0.0)
    out = np.empty_like(base, dtype=np.uint8)
    out[..., :3] = np.clip(np.rint(rgb_out * 255.0), 0, 255).astype(np.uint8)
    out[..., 3] = np.clip(np.rint(a_out[..., 0] * 255.0), 0, 255).astype(np.uint8)
    out[out[..., 3] == 0] = 0
    return Image.fromarray(out, "RGBA")


def draw_gradient(
    image: Image.Image,
    rect: tuple[int, int, int, int],
    colors_rgba: list[tuple[int, int, int, int]],
    direction: str = "vertical",
    dither: str = "bayer4",
    center: tuple[float, float] | None = None,
    radius: float | None = None,
) -> None:
    """Render a crisp pixel-art gradient (smooth, stepped, or Bayer ordered dither) onto image inside rect."""
    x, y, w, h = rect
    if w < 1 or h < 1 or len(colors_rgba) < 2:
        return
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    if direction == "vertical":
        t = yy / max(h - 1, 1)
    elif direction == "horizontal":
        t = xx / max(w - 1, 1)
    elif direction == "diagonal":
        t = (xx / max(w - 1, 1) + yy / max(h - 1, 1)) * 0.5
    elif direction == "radial":
        cx = (center[0] - x) if center is not None else (w - 1) * 0.5
        cy = (center[1] - y) if center is not None else (h - 1) * 0.5
        max_r = float(radius) if (radius is not None and radius > 0) else max(math.hypot(cx, cy), 1.0)
        t = np.clip(np.hypot(xx - cx, yy - cy) / max_r, 0.0, 1.0)
    else:
        raise ValueError(f"Unsupported gradient direction: {direction!r}")

    stops = np.array(colors_rgba, dtype=np.float32)
    n = len(stops) - 1
    pos = np.clip(t, 0.0, 1.0) * n
    idx0 = np.minimum(np.floor(pos).astype(np.int32), n - 1)
    frac = pos - idx0

    if dither in ("bayer2", "bayer4"):
        mat = BAYER2 if dither == "bayer2" else BAYER4
        threshold = np.tile(mat, (math.ceil(h / mat.shape[0]), math.ceil(w / mat.shape[1])))[:h, :w] + 0.5
        choose_next = frac > threshold
        chosen_idx = np.where(choose_next, idx0 + 1, idx0)
        patch = np.clip(np.rint(stops[chosen_idx]), 0, 255).astype(np.uint8)
    elif dither == "step":
        # Quantized hard color bands using exact palette stops (cleanest for small pixel art)
        band_idx = np.minimum(np.rint(np.clip(t, 0.0, 1.0) * n).astype(np.int32), n)
        patch = np.clip(np.rint(stops[band_idx]), 0, 255).astype(np.uint8)
    elif dither == "none":
        c0 = stops[idx0]
        c1 = stops[idx0 + 1]
        patch = np.clip(np.rint(c0 * (1.0 - frac[..., None]) + c1 * frac[..., None]), 0, 255).astype(np.uint8)
    else:
        raise ValueError(f"Unsupported gradient dither: {dither!r}")

    patch_img = Image.fromarray(patch, "RGBA")
    current = image.crop((x, y, x + w, y + h))
    image.paste(Image.alpha_composite(current, patch_img), (x, y))


def _shift_mask(mask: np.ndarray, dx: int, dy: int) -> np.ndarray:
    """Shift boolean 2D mask without wrap-around (out-of-bounds is False)."""
    h, w = mask.shape
    out = np.zeros_like(mask, dtype=bool)
    sx0, sx1 = max(0, -dx), min(w, w - dx)
    sy0, sy1 = max(0, -dy), min(h, h - dy)
    tx0, tx1 = max(0, dx), min(w, w + dx)
    ty0, ty1 = max(0, dy), min(h, h + dy)
    if sx1 > sx0 and sy1 > sy0:
        out[ty0:ty1, tx0:tx1] = mask[sy0:sy1, sx0:sx1]
    return out


def _shade_color_hsv(rgb: np.ndarray, lighter: bool, strength: float) -> np.ndarray:
    """Hue-shift shade an array of uint8 RGB pixels (N, 3)."""
    out = np.empty_like(rgb)
    for i in range(len(rgb)):
        r, g, b = int(rgb[i, 0]), int(rgb[i, 1]), int(rgb[i, 2])
        h, s, v = colorsys.rgb_to_hsv(r / 255.0, g / 255.0, b / 255.0)
        if lighter:
            nh = _shift_hue_towards(h, 0.14, 0.18 * strength) if s > 0.05 else h
            ns = max(0.0, s * (1.0 - 0.35 * strength))
            nv = min(1.0, v + (1.0 - v) * (0.65 * strength))
        else:
            nh = _shift_hue_towards(h, 0.67, 0.22 * strength) if s > 0.05 else h
            ns = min(1.0, s * (1.0 + 0.25 * strength))
            nv = max(0.05, v * (1.0 - 0.55 * strength))
        nr, ng, nb = colorsys.hsv_to_rgb(nh, ns, nv)
        out[i] = (round(nr * 255), round(ng * 255), round(nb * 255))
    return out


def apply_auto_shade(
    image: Image.Image,
    light: str = "top_left",
    highlight: tuple[int, int, int, int] | None = None,
    shadow: tuple[int, int, int, int] | None = None,
    strength: float = 0.35,
    thickness: int = 1,
    reference_mask: Image.Image | None = None,
) -> None:
    """Automatically add directional cel-shaded highlight & shadow rims onto existing opaque pixels."""
    vectors = {
        "top_left": (-1, -1),
        "top": (0, -1),
        "top_right": (1, -1),
        "left": (-1, 0),
        "right": (1, 0),
    }
    if light not in vectors:
        raise ValueError(f"Unsupported light direction: {light!r}")
    lx, ly = vectors[light]
    arr = np.asarray(image, dtype=np.uint8).copy()
    alpha = arr[..., 3] > 0
    sil = (np.asarray(reference_mask, dtype=np.uint8) > 0) if reference_mask is not None else alpha
    if not np.any(alpha):
        return

    # Lit rim: pixels whose neighbor toward the light is outside the silhouette
    # Shaded rim: pixels whose neighbor away from the light is outside the silhouette
    lit = np.zeros_like(alpha)
    shaded = np.zeros_like(alpha)
    for step in range(1, max(1, int(thickness)) + 1):
        # Shifting sil by (-lx*step, -ly*step) checks sil[y + ly*step, x + lx*step]
        toward_light_inside = _shift_mask(sil, -lx * step, -ly * step)
        away_light_inside = _shift_mask(sil, lx * step, ly * step)
        lit |= alpha & (~toward_light_inside)
        shaded |= alpha & (~away_light_inside)
    # If both trigger on 1px-thin lines, favor lit rim on light side
    shaded &= ~lit

    if np.any(lit):
        if highlight is not None:
            arr[lit] = highlight
        else:
            arr[lit, :3] = _shade_color_hsv(arr[lit, :3], lighter=True, strength=strength)
    if np.any(shaded):
        if shadow is not None:
            arr[shaded] = shadow
        else:
            arr[shaded, :3] = _shade_color_hsv(arr[shaded, :3], lighter=False, strength=strength)
    image.paste(Image.fromarray(arr, "RGBA"))


def apply_outline(
    image: Image.Image,
    color_rgba: tuple[int, int, int, int] | None,
    mode: str = "outer",
    diagonal: bool = False,
    darken: float = 0.45,
) -> None:
    """Add outer, inner, or selective (material-tinted) 1px pixel outline."""
    if mode not in ("outer", "inner", "selective"):
        raise ValueError(f"Unsupported outline mode: {mode!r}")
    arr = np.asarray(image, dtype=np.uint8).copy()
    h, w, _ = arr.shape
    alpha = arr[..., 3] > 0
    if not np.any(alpha):
        return
    offsets = [(1, 0), (-1, 0), (0, 1), (0, -1)]
    if diagonal:
        offsets += [(1, 1), (-1, 1), (1, -1), (-1, -1)]

    if mode == "inner":
        if color_rgba is None:
            raise ValueError("Inner outline requires a color")
        border = np.zeros_like(alpha)
        for dx, dy in offsets:
            border |= alpha & (~_shift_mask(alpha, dx, dy))
        arr[border] = color_rgba
    elif mode == "outer":
        if color_rgba is None:
            raise ValueError("Outer outline requires a color")
        ring = np.zeros_like(alpha)
        for dx, dy in offsets:
            ring |= (~alpha) & _shift_mask(alpha, dx, dy)
        arr[ring] = color_rgba
    else:
        # selective: tint outline per adjacent pixel color (darkened & hue-shifted)
        ring = np.zeros_like(alpha)
        for dx, dy in offsets:
            ring |= (~alpha) & _shift_mask(alpha, dx, dy)
        ys, xs = np.where(ring)
        for y, x in zip(ys.tolist(), xs.tolist()):
            samples = []
            for dx, dy in offsets:
                nx, ny = x + dx, y + dy
                if 0 <= nx < w and 0 <= ny < h and alpha[ny, nx]:
                    samples.append(arr[ny, nx, :3])
            if samples:
                mean_rgb = np.mean(samples, axis=0).astype(np.uint8)[None, :]
                tinted = _shade_color_hsv(mean_rgb, lighter=False, strength=float(darken))[0]
                arr[y, x] = (int(tinted[0]), int(tinted[1]), int(tinted[2]), 255)
    image.paste(Image.fromarray(arr, "RGBA"))


def cleanup_pixels(image: Image.Image, despeckle: bool = True, dejag: bool = False) -> Image.Image:
    """Remove isolated single-pixel orphans and optionally trim 1px L-shaped jaggies."""
    arr = np.asarray(image.convert("RGBA"), dtype=np.uint8).copy()
    h, w, _ = arr.shape
    if despeckle and w >= 3 and h >= 3:
        original = arr.copy()
        for y in range(h):
            for x in range(w):
                if original[y, x, 3] == 0:
                    continue
                n4 = []
                for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                    nx, ny = x + dx, y + dy
                    if 0 <= nx < w and 0 <= ny < h:
                        n4.append(tuple(int(v) for v in original[ny, nx]))
                    else:
                        n4.append((0, 0, 0, 0))
                # If all 4-neighbors differ from center AND all 4 share one value, replace orphan
                center = tuple(int(v) for v in original[y, x])
                if all(nb != center for nb in n4):
                    if all(nb[3] == 0 for nb in n4):
                        # Only remove if 8-neighbors are also empty (true isolated stray dot)
                        has_diag = any(
                            0 <= x + dx < w and 0 <= y + dy < h and original[y + dy, x + dx, 3] > 0
                            for dx, dy in ((1, 1), (-1, 1), (1, -1), (-1, -1))
                        )
                        if not has_diag:
                            arr[y, x] = (0, 0, 0, 0)
                    elif len(set(n4)) == 1:
                        arr[y, x] = n4[0]

    if dejag and w >= 3 and h >= 3:
        # Remove classic L-shaped staircase double pixels on 1px transparent-adjacent edges
        alpha = arr[..., 3] > 0
        to_clear = []
        for y in range(1, h - 1):
            for x in range(1, w - 1):
                if not alpha[y, x]:
                    continue
                up, down = alpha[y - 1, x], alpha[y + 1, x]
                left, right = alpha[y, x - 1], alpha[y, x + 1]
                # L-corner: exactly two orthogonal neighbors active, and the diagonal between them is empty,
                # and the opposite diagonal is active (a 2-step staircase corner)
                pairs = [
                    (up and left and not down and not right and not alpha[y - 1, x - 1] and not alpha[y + 1, x + 1]),
                    (up and right and not down and not left and not alpha[y - 1, x + 1] and not alpha[y + 1, x - 1]),
                    (down and left and not up and not right and not alpha[y + 1, x - 1] and not alpha[y - 1, x + 1]),
                    (down and right and not up and not left and not alpha[y + 1, x + 1] and not alpha[y - 1, x - 1]),
                ]
                if any(pairs):
                    to_clear.append((x, y))
        for x, y in to_clear:
            arr[y, x] = (0, 0, 0, 0)
    return Image.fromarray(arr, "RGBA")


def rotsprite_rotate(patch: Image.Image, angle_deg: float) -> Image.Image:
    """Crisp pixel-art rotation: exact transpose at 90deg multiples, 3x RotSprite style otherwise."""
    angle = float(angle_deg) % 360.0
    if abs(angle) < 1e-4:
        return patch.copy()
    if abs(angle - 90.0) < 1e-4:
        return patch.transpose(Image.Transpose.ROTATE_270)
    if abs(angle - 180.0) < 1e-4:
        return patch.transpose(Image.Transpose.ROTATE_180)
    if abs(angle - 270.0) < 1e-4:
        return patch.transpose(Image.Transpose.ROTATE_90)
    # 3x upscale -> nearest rotate (PIL rotates counter-clockwise for positive angle) -> 3x majority/center downsample
    w, h = patch.size
    up = patch.resize((w * 3, h * 3), Image.Resampling.NEAREST)
    rotated = up.rotate(-angle, resample=Image.Resampling.NEAREST, expand=True)
    rw, rh = rotated.size
    out_w = max(1, math.ceil(rw / 3))
    out_h = max(1, math.ceil(rh / 3))
    # Pad to multiple of 3 and sample center pixel of each 3x3 block for crisp original colors
    padded = Image.new("RGBA", (out_w * 3, out_h * 3))
    padded.paste(rotated, ((out_w * 3 - rw) // 2, (out_h * 3 - rh) // 2))
    arr = np.asarray(padded, dtype=np.uint8)
    sampled = arr[1::3, 1::3]
    return Image.fromarray(sampled, "RGBA")


def render_comparison(before: Image.Image, after: Image.Image, scale: int | None = None) -> Image.Image:
    """Create a side-by-side Before / After / Diff comparison image for dry-run validation."""
    w, h = after.size
    if before.size != after.size:
        canvas = Image.new("RGBA", (max(before.width, w), max(before.height, h)))
        canvas.paste(before, (0, 0))
        before_cmp = canvas
        canvas2 = Image.new("RGBA", canvas.size)
        canvas2.paste(after, (0, 0))
        after_cmp = canvas2
    else:
        before_cmp, after_cmp = before, after
    cw, ch = after_cmp.size
    if scale is None:
        scale = max(1, min(8, 256 // max(cw, ch)))
    diff_raw = ImageChops.difference(before_cmp, after_cmp)
    diff_arr = np.asarray(diff_raw, dtype=np.uint8)
    changed = np.any(diff_arr > 0, axis=2)
    diff_vis = np.asarray(after_cmp, dtype=np.uint8).copy()
    diff_vis[~changed, 3] = (diff_vis[~changed, 3] // 3)
    diff_vis[changed] = (255, 132, 48, 255)
    diff_img = Image.fromarray(diff_vis, "RGBA")

    def checker_tile(img: Image.Image) -> Image.Image:
        bg = Image.new("RGBA", img.size, "#262a35")
        d = ImageDraw.Draw(bg)
        for py in range(0, img.height, 4):
            for px in range(0, img.width, 4):
                if (px // 4 + py // 4) % 2:
                    d.rectangle((px, py, px + 3, py + 3), fill="#303542")
        comp = Image.alpha_composite(bg, img)
        return comp.resize((img.width * scale, img.height * scale), Image.Resampling.NEAREST)

    panels = [checker_tile(before_cmp), checker_tile(after_cmp), checker_tile(diff_img)]
    pw, ph = panels[0].size
    pad = 8
    header = 20
    board = Image.new("RGBA", (pw * 3 + pad * 4, ph + header + pad * 2), "#181e28")
    draw = ImageDraw.Draw(board)
    for i, (title, panel) in enumerate(zip(("Before", "After", "Diff"), panels)):
        ox = pad + i * (pw + pad)
        draw.text((ox, 4), title, fill="#e6ebf3")
        board.paste(panel, (ox, header + pad))
    return board


_RIM_DIRECTION_OFFSETS: dict[str, list[tuple[int, int]]] = {
    "all": [(1, 0), (-1, 0), (0, 1), (0, -1)],
    "left": [(-1, 0)],
    "right": [(1, 0)],
    "top": [(0, -1)],
    "bottom": [(0, 1)],
    "top_left": [(-1, 0), (0, -1)],
    "top_right": [(1, 0), (0, -1)],
    "bottom_left": [(-1, 0), (0, 1)],
    "bottom_right": [(1, 0), (0, 1)],
}


def apply_rim_light(
    image: Image.Image,
    color_rgba: tuple[int, int, int, int],
    *,
    mode: str = "inner_edge",
    direction: str = "all",
    thickness: int = 1,
    source_image: Image.Image | None = None,
    against_image: Image.Image | None = None,
    secondary_rgba: tuple[int, int, int, int] | None = None,
    center: tuple[float, float] | None = None,
    falloff_radius: float | None = None,
) -> None:
    """Paint a crisp pixel-art rim light along inner, outer, or cavity boundaries."""
    if mode not in ("inner_edge", "outer_edge", "cavity_rim"):
        raise ValueError(f"Unsupported rim_light mode: {mode!r}")
    if direction not in _RIM_DIRECTION_OFFSETS:
        raise ValueError(f"Unsupported rim_light direction: {direction!r}")
    thickness = max(1, min(4, int(thickness)))
    src = source_image if source_image is not None else image
    src_alpha = np.asarray(src.convert("RGBA"), dtype=np.uint8)[..., 3] > 0
    if not np.any(src_alpha):
        return
    h, w = src_alpha.shape
    offsets = _RIM_DIRECTION_OFFSETS[direction]

    rim_mask = np.zeros_like(src_alpha, dtype=bool)
    if mode == "cavity_rim":
        if against_image is not None:
            cavity = np.asarray(against_image.convert("RGBA"), dtype=np.uint8)[..., 3] > 0
            eligible = src_alpha & (~cavity)
        else:
            cavity = ~src_alpha
            eligible = src_alpha
        # Walk inward up to `thickness` steps from the cavity boundary inside non-overlapping source pixels
        frontier = cavity.copy()
        for _ in range(thickness):
            step_mask = np.zeros_like(src_alpha, dtype=bool)
            for dx, dy in offsets:
                # Neighbor at (x + dx, y + dy) is inside frontier/cavity
                step_mask |= eligible & _shift_mask(frontier, -dx, -dy)
            rim_mask |= step_mask
            frontier = frontier | step_mask
    elif mode == "inner_edge":
        outside = ~src_alpha
        frontier = outside.copy()
        for _ in range(thickness):
            step_mask = np.zeros_like(src_alpha, dtype=bool)
            for dx, dy in offsets:
                step_mask |= src_alpha & _shift_mask(frontier, -dx, -dy)
            rim_mask |= step_mask
            frontier = frontier | step_mask
    else:
        # outer_edge: transparent pixels outside src_alpha touching src_alpha toward opposite of direction
        frontier = src_alpha.copy()
        for _ in range(thickness):
            step_mask = np.zeros_like(src_alpha, dtype=bool)
            for dx, dy in offsets:
                step_mask |= (~src_alpha) & _shift_mask(frontier, dx, dy)
            rim_mask |= step_mask
            frontier = frontier | step_mask

    if not np.any(rim_mask):
        return

    overlay = np.zeros((h, w, 4), dtype=np.uint8)
    if secondary_rgba is not None and center is not None and falloff_radius is not None and falloff_radius > 0:
        yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
        dist = np.hypot(xx - float(center[0]), yy - float(center[1])) / float(falloff_radius)
        t = np.clip(dist, 0.0, 1.0)
        mid = tuple(round((a + b) * 0.5) for a, b in zip(color_rgba, secondary_rgba))
        near = rim_mask & (t < 0.45)
        between = rim_mask & (t >= 0.45) & (t < 0.78)
        far = rim_mask & (t >= 0.78)
        overlay[near] = color_rgba
        overlay[between] = mid
        overlay[far] = secondary_rgba
    else:
        overlay[rim_mask] = color_rgba

    composed = Image.alpha_composite(image.convert("RGBA"), Image.fromarray(overlay, "RGBA"))
    image.paste(composed)


def _shift_image_int(image: Image.Image, dx: int, dy: int) -> Image.Image:
    """Shift an RGBA image by integer pixels without wrapping."""
    if dx == 0 and dy == 0:
        return image.copy()
    out = Image.new("RGBA", image.size, (0, 0, 0, 0))
    out.paste(image, (dx, dy))
    return out


def apply_animate_fx_to_cels(
    cels_by_layer: dict[str, list[Image.Image]],
    target_layer_ids: list[str],
    *,
    effect: str,
    start_frame: int = 0,
    frames: int = 8,
    amplitude: float = 1.0,
    angle: float = 0.0,
    color_rgba: tuple[int, int, int, int] | None = None,
    secondary_rgba: tuple[int, int, int, int] | None = None,
    count: int = 4,
    rect: tuple[int, int, int, int] | None = None,
    direction: str = "up",
    phase: float = 0.0,
    seed: int = 42,
    pivot: tuple[float, float] | None = None,
    expand: bool = False,
    sparkle: bool = False,
) -> None:
    """Generate clean composable cyclic pixel-art animation across frames for target layers."""
    valid_effects = ("bob", "shake", "swing", "pulse_glow", "flicker", "particles", "squash_stretch")
    if effect not in valid_effects:
        raise ValueError(f"Unsupported animate_fx effect: {effect!r}")
    if frames < 2:
        raise ValueError("animate_fx requires frames >= 2")

    # Shared rest-pose union bounding box at start_frame keeps multi-layer rigs aligned
    bboxes = [
        b for lid in target_layer_ids
        if (b := cels_by_layer[lid][start_frame].getbbox()) is not None
    ]
    shared_bbox = (
        (
            min(b[0] for b in bboxes),
            min(b[1] for b in bboxes),
            max(b[2] for b in bboxes),
            max(b[3] for b in bboxes),
        )
        if bboxes
        else None
    )

    for lid in target_layer_ids:
        # Read each frame's current cel so sequential animate_fx ops compose cleanly
        frame_sources = [cels_by_layer[lid][start_frame + step].copy() for step in range(frames)]
        w, h = frame_sources[0].size

        for step in range(frames):
            f_idx = start_frame + step
            base = frame_sources[step]
            bbox = base.getbbox()
            arr_base = np.asarray(base, dtype=np.uint8)
            t = step / float(frames)
            theta = 2.0 * math.pi * (t + phase)

            if effect == "bob":
                dy = round(math.sin(theta) * float(amplitude))
                cels_by_layer[lid][f_idx] = _shift_image_int(base, 0, dy)

            elif effect == "shake":
                dx = round(math.sin(theta) * float(amplitude))
                ref_box = shared_bbox or bbox
                if abs(angle) > 1e-4 and bbox is not None and ref_box is not None:
                    deg = round(math.sin(theta) * float(angle))
                    if abs(deg) > 0:
                        bx0, by0, bx1, by1 = bbox
                        patch = base.crop(bbox)
                        rot = rotsprite_rotate(patch, deg)
                        frame_img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
                        cx = (bx0 + bx1) // 2 + dx
                        cy = (by0 + by1) // 2
                        frame_img.paste(rot, (cx - rot.width // 2, cy - rot.height // 2))
                        cels_by_layer[lid][f_idx] = frame_img
                        continue
                cels_by_layer[lid][f_idx] = _shift_image_int(base, dx, 0)

            elif effect == "swing":
                if bbox is None:
                    cels_by_layer[lid][f_idx] = base.copy()
                    continue
                ref_box = shared_bbox or bbox
                px_piv = float(pivot[0]) if pivot is not None else (ref_box[0] + ref_box[2]) * 0.5
                py_piv = float(pivot[1]) if pivot is not None else float(ref_box[1])
                if abs(angle) > 1e-4:
                    deg = round(math.sin(theta) * float(angle))
                    if abs(deg) > 0:
                        patch = base.crop(bbox)
                        rot = rotsprite_rotate(patch, deg)
                        frame_img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
                        rad = math.radians(deg)
                        ocx = (bbox[0] + bbox[2]) * 0.5 - px_piv
                        ocy = (bbox[1] + bbox[3]) * 0.5 - py_piv
                        ncx = px_piv + ocx * math.cos(rad) - ocy * math.sin(rad)
                        ncy = py_piv + ocx * math.sin(rad) + ocy * math.cos(rad)
                        frame_img.paste(rot, (round(ncx - rot.width * 0.5), round(ncy - rot.height * 0.5)))
                        cels_by_layer[lid][f_idx] = frame_img
                        continue
                # Crisp top-pivoted pendulum shear: keeps 1px outlines & rings cleanly aligned
                bx0, by0, bx1, by1 = bbox
                span_y = max(1.0, float((ref_box[3] - 1) - py_piv))
                max_dx = math.sin(theta) * float(amplitude)
                out = np.zeros_like(arr_base)
                for y in range(by0, by1):
                    frac = max(0.0, min(1.2, (y - py_piv) / span_y))
                    dx_row = round(max_dx * frac)
                    row_pixels = arr_base[y, bx0:bx1]
                    for lx in range(bx1 - bx0):
                        tx = bx0 + lx + dx_row
                        if 0 <= tx < w and row_pixels[lx, 3] > 0:
                            out[y, tx] = row_pixels[lx]
                cels_by_layer[lid][f_idx] = Image.fromarray(out, "RGBA")

            elif effect == "pulse_glow":
                pulse = 0.5 + 0.5 * math.cos(theta)
                a_scale = max(0.15, min(1.0, 1.0 - float(amplitude) * 0.55 * (1.0 - pulse)))
                out = arr_base.copy().astype(np.float32)
                mask = out[..., 3] > 0
                if expand and np.any(mask):
                    if pulse > 0.62:
                        # Morphologically breathe halo outward by 1px on peak glow frames
                        ring = np.zeros_like(mask)
                        for dx_n, dy_n in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                            ring |= (~mask) & _shift_mask(mask, dx_n, dy_n)
                        ys_r, xs_r = np.where(ring)
                        for ry_i, rx_i in zip(ys_r.tolist(), xs_r.tolist()):
                            nbs = [
                                out[ry_i + dy_n, rx_i + dx_n]
                                for dx_n, dy_n in ((1, 0), (-1, 0), (0, 1), (0, -1))
                                if 0 <= rx_i + dx_n < w and 0 <= ry_i + dy_n < h and mask[ry_i + dy_n, rx_i + dx_n]
                            ]
                            if nbs:
                                mean_nb = np.mean(nbs, axis=0)
                                out[ry_i, rx_i, :3] = mean_nb[:3]
                                out[ry_i, rx_i, 3] = max(12.0, mean_nb[3] * 0.45)
                        mask = out[..., 3] > 0
                    elif pulse < 0.28 and int(np.count_nonzero(mask)) > 9:
                        # Gently contract outer 1px rim inward on trough frames
                        eroded = mask.copy()
                        for dx_n, dy_n in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                            eroded &= _shift_mask(mask, dx_n, dy_n)
                        if np.any(eroded):
                            rim = mask & (~eroded)
                            out[rim] = 0
                            mask = eroded
                out[mask, 3] = np.clip(np.rint(out[mask, 3] * a_scale), 1, 255)
                if pulse > 0.62:
                    boost = 1.0 + 0.16 * float(amplitude) * ((pulse - 0.62) / 0.38)
                    out[mask, :3] = np.clip(np.rint(out[mask, :3] * boost), 0, 255)
                cels_by_layer[lid][f_idx] = Image.fromarray(out.astype(np.uint8), "RGBA")

            elif effect == "flicker":
                if bbox is None:
                    cels_by_layer[lid][f_idx] = base.copy()
                    continue
                bx0, by0, bx1, by1 = bbox
                pw, ph = bx1 - bx0, by1 - by0
                # Bottom-anchored vertical breathing + dual-harmonic organic tongue curl
                breath = math.sin(theta - 0.5)
                new_h = max(2, round(ph * (1.0 + 0.14 * min(2.0, float(amplitude)) * breath)))
                if new_h != ph:
                    stretched = base.crop(bbox).resize((pw, new_h), Image.Resampling.NEAREST)
                    work_img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
                    work_img.paste(stretched, (bx0, by1 - new_h))
                    work_arr = np.asarray(work_img, dtype=np.uint8)
                    wy0, wy1 = max(0, by1 - new_h), by1
                else:
                    work_arr = arr_base
                    wy0, wy1 = by0, by1
                span_y = max(1, wy1 - wy0 - 1)
                out = np.zeros_like(work_arr)
                for y in range(wy0, wy1):
                    row_frac = (wy1 - 1 - y) / float(span_y)
                    curl = math.sin(theta + row_frac * 1.8) + 0.45 * math.sin(2.0 * theta + row_frac * 3.1)
                    dx_row = round(curl * float(amplitude) * (row_frac ** 1.15))
                    row_pixels = work_arr[y, bx0:bx1]
                    for lx in range(bx1 - bx0):
                        tx = bx0 + lx + dx_row
                        if 0 <= tx < w and row_pixels[lx, 3] > 0:
                            out[y, tx] = row_pixels[lx]
                if breath > 0.35:
                    f_out = out.astype(np.float32)
                    f_mask = f_out[..., 3] > 0
                    f_out[f_mask, :3] = np.clip(np.rint(f_out[f_mask, :3] * 1.08), 0, 255)
                    out = f_out.astype(np.uint8)
                cels_by_layer[lid][f_idx] = Image.fromarray(out, "RGBA")

            elif effect == "squash_stretch":
                if bbox is None:
                    cels_by_layer[lid][f_idx] = base.copy()
                    continue
                bx0, by0, bx1, by1 = bbox
                pw, ph = bx1 - bx0, by1 - by0
                s = math.sin(theta) * min(0.45, max(0.05, float(amplitude) * 0.14))
                nh = max(2, round(ph * (1.0 + s)))
                nw = max(2, round(pw * (1.0 - s * 0.75)))
                patch = base.crop(bbox).resize((nw, nh), Image.Resampling.NEAREST)
                frame_img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
                cx = (bx0 + bx1) // 2
                frame_img.paste(patch, (cx - nw // 2, by1 - nh))
                cels_by_layer[lid][f_idx] = frame_img

            elif effect == "particles":
                work = base.copy()
                if rect is not None:
                    rx, ry, rw, rh = rect
                elif bbox is not None:
                    rx, ry, bx1, by1 = bbox
                    rw, rh = max(4, bx1 - rx), max(4, by1 - ry)
                else:
                    rx, ry, rw, rh = 0, 0, w, h
                c_hi = color_rgba or (174, 248, 252, 255)
                c_lo = secondary_rgba or (46, 164, 194, 180)
                c_dim_spawn = (c_lo[0], c_lo[1], c_lo[2], max(28, round(c_lo[3] * 0.45)))
                c_fade_out = (c_lo[0], c_lo[1], c_lo[2], max(24, round(c_lo[3] * 0.40)))
                c_glint = (c_lo[0], c_lo[1], c_lo[2], max(32, round(c_lo[3] * 0.55)))
                rng = np.random.default_rng(int(seed) + hash(lid) % 10007)
                n_particles = max(1, min(64, int(count)))
                starts_x = rng.integers(rx, rx + max(1, rw), size=n_particles)
                starts_y = rng.integers(ry, ry + max(1, rh), size=n_particles)
                offsets = rng.uniform(0.0, 1.0, size=n_particles)
                travel = max(2.0, float(amplitude) * max(3.0, min(rw, rh) * 0.55))
                for p in range(n_particles):
                    life = (t + float(offsets[p])) % 1.0
                    sx0, sy0 = int(starts_x[p]), int(starts_y[p])
                    drift = math.sin(life * 2.0 * math.pi) * 1.0
                    if direction == "up":
                        px = round(sx0 + drift)
                        py = round(sy0 - life * travel)
                    elif direction == "down":
                        px = round(sx0 + drift)
                        py = round(sy0 + life * travel)
                    elif direction == "left":
                        px = round(sx0 - life * travel)
                        py = round(sy0 + drift)
                    elif direction == "right":
                        px = round(sx0 + life * travel)
                        py = round(sy0 + drift)
                    else:
                        ang = float(offsets[p]) * 2.0 * math.pi
                        px = round(sx0 + math.cos(ang) * life * travel)
                        py = round(sy0 + math.sin(ang) * life * travel)
                    px = rx + ((px - rx) % max(1, rw))
                    py = ry + ((py - ry) % max(1, rh))
                    if 0 <= px < w and 0 <= py < h:
                        if life < 0.15:
                            pcol = c_dim_spawn
                        elif life < 0.55:
                            pcol = c_hi
                        elif life < 0.82:
                            pcol = c_lo
                        else:
                            pcol = c_fade_out
                        work.putpixel((px, py), pcol)
                        if sparkle and 0.25 <= life < 0.40:
                            for gx, gy in ((px - 1, py), (px + 1, py), (px, py - 1), (px, py + 1)):
                                if 0 <= gx < w and 0 <= gy < h and work.getpixel((gx, gy))[3] < c_glint[3]:
                                    work.putpixel((gx, gy), c_glint)
                cels_by_layer[lid][f_idx] = work


def split_image_layers(
    image: Image.Image,
    *,
    mode: str = "by_luminance",
    max_layers: int = 4,
) -> list[tuple[str, Image.Image]]:
    """Split an RGBA sprite/illustration into clean non-overlapping editable layers."""
    if mode not in ("by_luminance", "by_color", "by_components"):
        raise ValueError(f"Unsupported split_layers mode: {mode!r}")
    max_layers = max(2, min(8, int(max_layers)))
    rgba = image.convert("RGBA")
    arr = np.asarray(rgba, dtype=np.uint8)
    h, w, _ = arr.shape
    mask = arr[..., 3] > 0
    if not np.any(mask):
        return [("empty", rgba.copy())]

    ys, xs = np.where(mask)
    if mode == "by_luminance":
        lab = srgb_to_oklab(arr[mask, :3])
        L = lab[..., 0]
        qs = np.linspace(0.0, 1.0, max_layers + 1)
        edges = np.unique(np.quantile(L, qs))
        if len(edges) <= 2:
            return [("base", rgba.copy())]
        buckets = np.clip(np.searchsorted(edges[1:-1], L, side="right"), 0, len(edges) - 2)
        names_map = {
            2: ["shadow_tone", "light_tone"],
            3: ["shadow_tone", "mid_tone", "highlight"],
            4: ["deep_shadow", "mid_dark", "mid_light", "highlight"],
        }
        k = int(buckets.max()) + 1
        names = names_map.get(k, [f"tone_{i + 1}" for i in range(k)])
        layers: list[tuple[str, Image.Image]] = []
        for idx in range(k):
            sel = buckets == idx
            if not np.any(sel):
                continue
            out = np.zeros_like(arr)
            out[ys[sel], xs[sel]] = arr[ys[sel], xs[sel]]
            layers.append((names[idx], Image.fromarray(out, "RGBA")))
        return layers or [("base", rgba.copy())]

    if mode == "by_color":
        rgb = arr[mask, :3]
        uniq = np.unique(rgb, axis=0)
        k = min(max_layers, len(uniq))
        if k <= 1:
            return [("color_1", rgba.copy())]
        lab_pts = srgb_to_oklab(rgb)
        centroids = _kmeans_oklab(lab_pts, k)
        order = np.argsort(centroids[:, 0])
        centroids = centroids[order]
        dists = np.sum((lab_pts[:, None, :] - centroids[None, :, :]) ** 2, axis=2)
        labels = np.argmin(dists, axis=1)
        layers = []
        for idx in range(k):
            sel = labels == idx
            if not np.any(sel):
                continue
            out = np.zeros_like(arr)
            out[ys[sel], xs[sel]] = arr[ys[sel], xs[sel]]
            layers.append((f"color_{idx + 1}", Image.fromarray(out, "RGBA")))
        return layers or [("color_1", rgba.copy())]

    # by_components: 8-connected components BFS
    visited = np.zeros((h, w), dtype=bool)
    comps: list[list[tuple[int, int]]] = []
    for sy, sx in zip(ys.tolist(), xs.tolist()):
        if visited[sy, sx]:
            continue
        stack = [(sy, sx)]
        visited[sy, sx] = True
        pts: list[tuple[int, int]] = []
        while stack:
            cy, cx = stack.pop()
            pts.append((cy, cx))
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    if dy == 0 and dx == 0:
                        continue
                    ny, nx = cy + dy, cx + dx
                    if 0 <= ny < h and 0 <= nx < w and mask[ny, nx] and not visited[ny, nx]:
                        visited[ny, nx] = True
                        stack.append((ny, nx))
        comps.append(pts)
    comps.sort(key=len, reverse=True)
    if len(comps) > max_layers:
        kept = comps[:max_layers]
        kept_centers = [
            (sum(x for _, x in c) / len(c), sum(y for y, _ in c) / len(c))
            for c in kept
        ]
        for extra in comps[max_layers:]:
            ex = sum(x for _, x in extra) / len(extra)
            ey = sum(y for y, _ in extra) / len(extra)
            best_i = min(range(len(kept)), key=lambda i: (kept_centers[i][0] - ex) ** 2 + (kept_centers[i][1] - ey) ** 2)
            kept[best_i].extend(extra)
        comps = kept
    layers = []
    for idx, pts in enumerate(comps):
        out = np.zeros_like(arr)
        for py, px in pts:
            out[py, px] = arr[py, px]
        layers.append((f"part_{idx + 1}", Image.fromarray(out, "RGBA")))
    return layers


_FX_NAME_TOKENS = (
    "shadow", "glow", "spark", "particle", "fx", "light",
    "halo", "glint", "glass_front", "reflection", "aura", "mist",
)


def _is_fx_layer(layer) -> bool:
    if layer.blend_mode in ("add", "screen", "overlay", "multiply"):
        return True
    lower = layer.name.lower()
    return any(token in lower for token in _FX_NAME_TOKENS)


def apply_ramp_swap(
    image: Image.Image,
    source_rgbas: list[tuple[int, int, int, int]],
    target_rgbas: list[tuple[int, int, int, int]],
    tolerance: float = 0.06,
) -> Image.Image:
    """Remap colors matching source_rgbas (in OKLab distance or exact RGB) onto target_rgbas, preserving alpha."""
    if not source_rgbas or not target_rgbas:
        return image.copy()
    arr = np.asarray(image.convert("RGBA"), dtype=np.uint8).copy()
    mask = arr[..., 3] > 0
    if not np.any(mask):
        return Image.fromarray(arr, "RGBA")

    src_rgb = np.array([c[:3] for c in source_rgbas], dtype=np.uint8)
    tgt_rgba = np.array(target_rgbas, dtype=np.uint8)
    ys, xs = np.where(mask)
    px_rgb = arr[ys, xs, :3]

    if tolerance <= 0.0:
        d2 = np.sum((px_rgb[:, None, :].astype(np.int32) - src_rgb[None, :, :].astype(np.int32)) ** 2, axis=2)
        best_idx = np.argmin(d2, axis=1)
        matched = d2[np.arange(len(best_idx)), best_idx] == 0
    else:
        px_lab = srgb_to_oklab(px_rgb)
        src_lab = srgb_to_oklab(src_rgb)
        dists = np.sqrt(np.sum((px_lab[:, None, :] - src_lab[None, :, :]) ** 2, axis=2))
        best_idx = np.argmin(dists, axis=1)
        matched = dists[np.arange(len(best_idx)), best_idx] <= float(tolerance)

    if not np.any(matched):
        return Image.fromarray(arr, "RGBA")

    n_src, n_tgt = len(source_rgbas), len(target_rgbas)
    for k in np.where(matched)[0].tolist():
        s_i = int(best_idx[k])
        t_i = s_i if n_src == n_tgt else min(n_tgt - 1, round(s_i / max(1, n_src - 1) * (n_tgt - 1)))
        py, px = int(ys[k]), int(xs[k])
        if tgt_rgba[t_i, 3] == 0:
            arr[py, px] = (0, 0, 0, 0)
        else:
            arr[py, px, :3] = tgt_rgba[t_i, :3]
    return Image.fromarray(arr, "RGBA")


def audit_pixel_art(doc, frame: int | None = None) -> dict:
    """Inspect a Document and return objective pixel-art quality metrics, warnings, and repair hints."""
    f = doc.active_frame if frame is None else max(0, min(len(doc.durations) - 1, int(frame)))
    comp = doc.composite(f)
    arr = np.asarray(comp, dtype=np.uint8)
    h, w, _ = arr.shape
    total_px = max(1, w * h)
    alpha = arr[..., 3]
    opaque_mask = alpha > 0
    opaque_count = int(np.count_nonzero(opaque_mask))

    unique_colors = len({(int(c[0]), int(c[1]), int(c[2])) for c in arr[opaque_mask, :3]}) if opaque_count else 0

    visible_layers = [l for l in doc.layers if l.visible]
    fx_layers = [l.id for l in visible_layers if _is_fx_layer(l)]
    subject_layers = [l.id for l in visible_layers if not _is_fx_layer(l)]
    if not subject_layers:
        subject_layers = [l.id for l in visible_layers]

    semi_raw = int(np.count_nonzero((alpha > 0) & (alpha < 255)))
    if subject_layers:
        subject_img = doc.composite(f, layers=subject_layers)
        subj_arr = np.asarray(subject_img, dtype=np.uint8)
        subj_a = subj_arr[..., 3]
        subj_opaque = subj_a > 0
        semi_non_glow = int(np.count_nonzero((subj_a > 0) & (subj_a < 255)))
    else:
        subj_a = np.zeros((h, w), dtype=np.uint8)
        subj_opaque = np.zeros((h, w), dtype=bool)
        semi_non_glow = 0

    # Isolated 1px orphan count & samples on subject layers (keeps intentional glow particles/stars clean)
    orphans: list[list[int]] = []
    if w >= 3 and h >= 3:
        for py in range(h):
            for px in range(w):
                if subj_a[py, px] == 0:
                    continue
                has_nb = any(
                    0 <= px + dx < w and 0 <= py + dy < h and subj_a[py + dy, px + dx] > 0
                    for dy in (-1, 0, 1) for dx in (-1, 0, 1)
                    if not (dx == 0 and dy == 0)
                )
                if not has_nb:
                    orphans.append([px, py])

    # L-shaped jaggy corners on subject silhouette boundary
    jaggy_count = 0
    if w >= 3 and h >= 3:
        for py in range(1, h - 1):
            for px in range(1, w - 1):
                if not subj_opaque[py, px]:
                    continue
                up, down = subj_opaque[py - 1, px], subj_opaque[py + 1, px]
                left, right = subj_opaque[py, px - 1], subj_opaque[py, px + 1]
                if (
                    (up and left and not down and not right and not subj_opaque[py - 1, px - 1] and not subj_opaque[py + 1, px + 1])
                    or (up and right and not down and not left and not subj_opaque[py - 1, px + 1] and not subj_opaque[py + 1, px - 1])
                    or (down and left and not up and not right and not subj_opaque[py + 1, px - 1] and not subj_opaque[py - 1, px + 1])
                    or (down and right and not up and not left and not subj_opaque[py + 1, px + 1] and not subj_opaque[py - 1, px - 1])
                ):
                    jaggy_count += 1

    border_touching = []
    if np.any(opaque_mask[0, :]):
        border_touching.append("top")
    if np.any(opaque_mask[-1, :]):
        border_touching.append("bottom")
    if np.any(opaque_mask[:, 0]):
        border_touching.append("left")
    if np.any(opaque_mask[:, -1]):
        border_touching.append("right")

    # Multi-frame continuity audit
    empty_frames: list[int] = []
    max_centroid_jump = 0.0
    if len(doc.durations) > 1:
        centroids = []
        for idx in range(len(doc.durations)):
            fa = np.asarray(doc.composite(idx), dtype=np.uint8)[..., 3] > 0
            fys, fxs = np.where(fa)
            if len(fxs) == 0:
                empty_frames.append(idx)
                centroids.append(None)
            else:
                centroids.append((float(fxs.mean()), float(fys.mean())))
        prev = None
        for c in centroids:
            if c is not None and prev is not None:
                jump = math.hypot(c[0] - prev[0], c[1] - prev[1])
                max_centroid_jump = max(max_centroid_jump, jump)
            if c is not None:
                prev = c

    warnings: list[str] = []
    suggestions: list[str] = []
    score = 100

    if opaque_count == 0:
        score = 0
        warnings.append("Canvas frame is completely empty.")
    else:
        coverage = opaque_count / float(total_px)
        if coverage < 0.05:
            score -= 10
            warnings.append(f"Very low canvas coverage ({coverage:.1%}); subject may be too tiny.")
        if unique_colors > 48:
            score -= 15
            warnings.append(f"High color count ({unique_colors} unique colors); pixel art reads cleaner with <= 32–48 colors.")
            suggestions.append("Run palette_preset(name='endesga32', remap=True) or pixelize with lower colors.")
        if len(orphans) > 0:
            score -= min(15, 3 * len(orphans))
            warnings.append(f"Detected {len(orphans)} isolated 1px orphan pixel(s) on subject layers.")
            suggestions.append("Run cleanup(despeckle=True) on noisy subject layers.")
        if semi_non_glow > max(8, int(opaque_count * 0.08)):
            score -= 10
            warnings.append(f"Detected {semi_non_glow} semi-transparent pixels on subject layers (possible soft/blurry edges).")
        if empty_frames:
            score -= 20
            warnings.append(f"Empty animation frames detected: {empty_frames}.")
        if len(doc.durations) > 1 and max_centroid_jump > max(w, h) * 0.25:
            score -= 10
            warnings.append(f"Large frame-to-frame centroid jump ({max_centroid_jump:.1f}px) may flicker.")

    return {
        "frame": f,
        "width": w,
        "height": h,
        "frame_count": len(doc.durations),
        "layer_count": len(doc.layers),
        "fx_layers": len(fx_layers),
        "opaque_pixels": opaque_count,
        "coverage_ratio": round(opaque_count / float(total_px), 4),
        "unique_colors": unique_colors,
        "semi_transparent_pixels": semi_raw,
        "semi_transparent_non_glow": semi_non_glow,
        "orphan_pixels": len(orphans),
        "orphan_samples": orphans[:8],
        "jaggy_corners": jaggy_count,
        "border_touching": border_touching,
        "empty_frames": empty_frames,
        "max_centroid_jump_px": round(max_centroid_jump, 2),
        "score": max(0, score),
        "warnings": warnings,
        "suggestions": suggestions,
    }
