#!/usr/bin/env python3
"""VALORANT minimap player icon synthetic dataset generator."""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import math
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Final, Sequence

import numpy as np
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, UnidentifiedImageError

PATCH_SIZE: Final[int] = 32
MIN_DIAMETER: Final[int] = 10  # real minimap icon D = 10.93..12.99 px (320x304 broadcast), with margin
MAX_DIAMETER: Final[int] = 15
RING_WIDTH_MIN: Final[float] = 1.0  # real ring thickness ~1.0..1.8 px
RING_WIDTH_MAX: Final[float] = 1.8
DEFAULT_YELLOW_RING_PROB: Final[float] = 0.05  # real spectated-player ring rate 3.9% (30/773), slightly oversampled
YELLOW_RING_RGB: Final[tuple[int, int, int]] = (245, 225, 55)
OVERLAP_CENTER_MARGIN: Final[int] = 2  # other-icon center must stay inside [2, PATCH_SIZE-2]
OVERLAP_MAX_REDRAWS: Final[int] = 16
MIN_VISIBLE_RATIO_FOR_TRAINING: Final[float] = 0.25
# Background file-name tokens that must never reach training (test_sealed maps ascent/summit, match 754742).
DEFAULT_FORBIDDEN_BG_TOKENS: Final[tuple[str, ...]] = ("ascent", "summit", "754742")
JITTER_RANGE: Final[int] = 3
SUPERSAMPLE: Final[int] = 4

PROB_OVERLAP: Final[float] = 0.25
PROB_DEATH_MARKER: Final[float] = 0.10
PROB_DIRECTION_WEDGE: Final[float] = 0.85
PROB_ALPHA_OVERLAY: Final[float] = 0.15
PROB_JPEG: Final[float] = 0.65
PROB_BLUR: Final[float] = 0.25

WEDGE_LEN_MIN_RATIO: Final[float] = 0.28
WEDGE_LEN_MAX_RATIO: Final[float] = 0.45

DEFAULT_RING_COLORS: Final[str] = "green:62,212,148;red:235,75,75"
DEATH_MARKER_COLORS: Final[dict[str, tuple[int, int, int]]] = {
    "red": (225, 65, 65),
    "blue": (55, 175, 235),
}
ABILITY_COLORS: Final[tuple[tuple[int, int, int], ...]] = (
    (128, 70, 210),   # purple smoke
    (60, 195, 130),   # toxic green
    (70, 165, 235),   # cyan/blue
    (230, 85, 65),    # incendiary red
    (235, 195, 65),   # flash/yellow
    (175, 185, 195),  # gray smoke
)
CSV_COLUMNS: Final[list[str]] = [
    "filename",
    "agent",
    "background",
    "ring_color",
    "ring_width_px",
    "diameter_px",
    "jitter_x",
    "jitter_y",
    "overlap_ratio",
    "overlap_order",
    "other_cx",
    "other_cy",
    "overlap_redraws",
    "main_visible_ratio",
    "death_marker",
    "death_marker_color",
    "direction_wedge",
    "wedge_angle_deg",
    "alpha_overlay",
    "jpeg_quality",
    "seed",
]


class DatasetGenerationError(RuntimeError):
    """Raised when input assets or parameters are invalid."""


@dataclass(frozen=True)
class IconAsset:
    agent: str
    image: Image.Image  # RGBA


@dataclass(frozen=True)
class BackgroundAsset:
    name: str
    image: Image.Image  # RGB
    width: int
    height: int


def parse_ring_colors(spec: str) -> list[tuple[str, tuple[int, int, int]]]:
    """Parse 'name:R,G,B;name:R,G,B' into a list of (name, (r, g, b))."""
    colors: list[tuple[str, tuple[int, int, int]]] = []
    for entry in spec.split(";"):
        entry = entry.strip()
        if not entry:
            continue
        if ":" not in entry:
            raise DatasetGenerationError(
                f"Invalid --ring-colors entry '{entry}'. Expected 'name:R,G,B'."
            )
        name, rgb_str = entry.split(":", 1)
        name = name.strip()
        parts = [p.strip() for p in rgb_str.split(",")]
        if not name or len(parts) != 3:
            raise DatasetGenerationError(
                f"Invalid --ring-colors entry '{entry}'. Expected 'name:R,G,B'."
            )
        try:
            rgb = tuple(int(p) for p in parts)
        except ValueError as exc:
            raise DatasetGenerationError(
                f"RGB values must be integers in '{entry}'."
            ) from exc
        if any(not (0 <= c <= 255) for c in rgb):
            raise DatasetGenerationError(
                f"RGB values must be in 0..255 in '{entry}'."
            )
        colors.append((name, (rgb[0], rgb[1], rgb[2])))

    if len(colors) != 2:
        raise DatasetGenerationError(
            f"--ring-colors must specify exactly 2 colors, got {len(colors)}."
        )
    return colors


def load_icons(icons_dir: Path) -> list[IconAsset]:
    """Load transparent PNG agent icons from icons_dir."""
    if not icons_dir.is_dir():
        raise DatasetGenerationError(f"Icons directory not found: {icons_dir}")

    png_paths = sorted(
        p for p in icons_dir.iterdir() if p.is_file() and p.suffix.lower() == ".png"
    )
    if len(png_paths) < 2:
        raise DatasetGenerationError(
            f"At least 2 PNG icons are required in {icons_dir} (found {len(png_paths)})."
        )

    icons: list[IconAsset] = []
    for path in png_paths:
        try:
            with Image.open(path) as img:
                has_alpha = img.mode in ("RGBA", "LA") or "transparency" in img.info
                if not has_alpha:
                    raise DatasetGenerationError(
                        f"Icon must be a transparent PNG (alpha channel missing): {path}"
                    )
                rgba = img.convert("RGBA")
        except (UnidentifiedImageError, OSError) as exc:
            raise DatasetGenerationError(f"Failed to read icon image: {path}") from exc

        if rgba.width < 8 or rgba.height < 8:
            raise DatasetGenerationError(
                f"Icon image too small ({rgba.width}x{rgba.height}): {path}"
            )
        icons.append(IconAsset(agent=path.stem, image=rgba))

    return icons


def find_forbidden_backgrounds(
    names: Sequence[str], forbidden_tokens: Sequence[str]
) -> list[str]:
    """Return background file names containing any forbidden (test_sealed) token."""
    tokens = [t.lower() for t in forbidden_tokens if t]
    return [n for n in names if any(t in n.lower() for t in tokens)]


def load_backgrounds(
    bg_dir: Path, forbidden_tokens: Sequence[str] = DEFAULT_FORBIDDEN_BG_TOKENS
) -> list[BackgroundAsset]:
    """Load minimap background images (png/jpg) from bg_dir.

    Raises if any file name contains a forbidden token (default: ascent/summit/754742),
    so test_sealed map backgrounds can never leak into training.
    """
    if not bg_dir.is_dir():
        raise DatasetGenerationError(f"Backgrounds directory not found: {bg_dir}")

    valid_exts = {".png", ".jpg", ".jpeg"}
    bg_paths = sorted(
        p for p in bg_dir.iterdir() if p.is_file() and p.suffix.lower() in valid_exts
    )
    banned = find_forbidden_backgrounds([p.name for p in bg_paths], forbidden_tokens)
    if banned:
        raise DatasetGenerationError(
            f"Forbidden (test_sealed) backgrounds present in {bg_dir}: {banned}. "
            f"Remove them or pass a clean directory (tokens: {list(forbidden_tokens)})."
        )
    if not bg_paths:
        raise DatasetGenerationError(
            f"No PNG/JPG background images found in {bg_dir}."
        )

    backgrounds: list[BackgroundAsset] = []
    for path in bg_paths:
        try:
            with Image.open(path) as img:
                rgb = img.convert("RGB")
        except (UnidentifiedImageError, OSError) as exc:
            raise DatasetGenerationError(
                f"Failed to read background image: {path}"
            ) from exc

        if rgb.width < PATCH_SIZE or rgb.height < PATCH_SIZE:
            raise DatasetGenerationError(
                f"Background image smaller than {PATCH_SIZE}x{PATCH_SIZE} "
                f"({rgb.width}x{rgb.height}): {path}"
            )
        backgrounds.append(
            BackgroundAsset(
                name=path.name, image=rgb, width=rgb.width, height=rgb.height
            )
        )

    return backgrounds


class BackgroundCropSampler:
    """Samples 32x32 background crops while avoiding exact coordinate duplicates."""

    def __init__(
        self, backgrounds: list[BackgroundAsset], rng: np.random.Generator
    ) -> None:
        self._backgrounds = backgrounds
        self._rng = rng
        self._used: set[tuple[int, int, int]] = set()
        self._weights = np.array(
            [
                (bg.width - PATCH_SIZE + 1) * (bg.height - PATCH_SIZE + 1)
                for bg in backgrounds
            ],
            dtype=np.float64,
        )
        self._total_unique = int(self._weights.sum())
        self._probs = self._weights / self._weights.sum()

    def sample(self) -> Image.Image:
        return self.sample_with_name()[0]

    def sample_with_name(self) -> tuple[Image.Image, str]:
        """Return (32x32 crop, source background file name)."""
        if len(self._used) >= self._total_unique:
            # All unique positions exhausted; reset cycle to minimize repetition.
            self._used.clear()

        for _ in range(100):
            bg_idx = int(self._rng.choice(len(self._backgrounds), p=self._probs))
            bg = self._backgrounds[bg_idx]
            x = int(self._rng.integers(0, bg.width - PATCH_SIZE + 1))
            y = int(self._rng.integers(0, bg.height - PATCH_SIZE + 1))
            key = (bg_idx, x, y)
            if key not in self._used:
                self._used.add(key)
                return bg.image.crop((x, y, x + PATCH_SIZE, y + PATCH_SIZE)), bg.name

        # Deterministic fallback scan when density is very high.
        start_bg = int(self._rng.integers(0, len(self._backgrounds)))
        for offset in range(len(self._backgrounds)):
            bg_idx = (start_bg + offset) % len(self._backgrounds)
            bg = self._backgrounds[bg_idx]
            for y in range(bg.height - PATCH_SIZE + 1):
                for x in range(bg.width - PATCH_SIZE + 1):
                    key = (bg_idx, x, y)
                    if key not in self._used:
                        self._used.add(key)
                        return (
                            bg.image.crop((x, y, x + PATCH_SIZE, y + PATCH_SIZE)),
                            bg.name,
                        )

        self._used.clear()
        return self.sample_with_name()


def render_ringed_icon(
    icon_rgba: Image.Image,
    diameter_px: float,
    ring_rgb: tuple[int, int, int],
    ring_width_px: float,
    wedge_angle_rad: float | None = None,
    wedge_len_ratio: float = 0.36,
    face_only: bool = False,
) -> Image.Image:
    """Render a circular-clipped agent icon with an anti-aliased team-color ring and optional direction wedge.

    ring_width_px may be fractional (real rings are ~1.0-1.8 px). With face_only=True only the
    clipped face disc is drawn on an identically sized canvas (used to measure visible ratio).
    """
    hi_diam = max(2, int(round(diameter_px * SUPERSAMPLE)))
    hi_ring = max(1, int(round(ring_width_px * SUPERSAMPLE)))
    hi_total = hi_diam + 2 * hi_ring
    total_px = hi_total / SUPERSAMPLE

    if wedge_angle_rad is not None:
        wedge_len_px = max(2.0, diameter_px * wedge_len_ratio)
        # Symmetric padding keeps the circular face centered for paste_centered().
        pad_px = int(math.ceil(wedge_len_px)) + 1
    else:
        wedge_len_px = 0.0
        pad_px = 0

    canvas_px = int(math.ceil(total_px)) + 2 * pad_px
    hi_canvas = canvas_px * SUPERSAMPLE
    off = (hi_canvas - hi_total) // 2  # top-left of the ring's outer bounding box
    hcx = off + hi_total / 2.0
    hcy = hcx

    canvas = Image.new("RGBA", (hi_canvas, hi_canvas), (0, 0, 0, 0))

    # Draw direction wedge underneath the face and ring so facial features stay unobstructed.
    if wedge_angle_rad is not None and not face_only:
        r_hi = hi_total / 2.0
        tip_hi = r_hi + wedge_len_px * SUPERSAMPLE
        delta = max(0.45, min(0.85, math.acos(min(0.99, r_hi / tip_hi))))
        tip = (
            hcx + tip_hi * math.cos(wedge_angle_rad),
            hcy + tip_hi * math.sin(wedge_angle_rad),
        )
        b1 = (
            hcx + r_hi * math.cos(wedge_angle_rad + delta),
            hcy + r_hi * math.sin(wedge_angle_rad + delta),
        )
        b2 = (
            hcx + r_hi * math.cos(wedge_angle_rad - delta),
            hcy + r_hi * math.sin(wedge_angle_rad - delta),
        )
        wedge_layer = Image.new("RGBA", (hi_canvas, hi_canvas), (0, 0, 0, 0))
        wedge_draw = ImageDraw.Draw(wedge_layer)
        wedge_draw.polygon([tip, b1, (hcx, hcy), b2], fill=(*ring_rgb, 255))
        # Clear inside the mid-ring radius so transparent face areas never show wedge fill.
        inset = max(1, hi_ring // 2)
        wedge_draw.ellipse(
            (off + inset, off + inset, off + hi_total - 1 - inset, off + hi_total - 1 - inset),
            fill=(0, 0, 0, 0),
        )
        canvas = Image.alpha_composite(canvas, wedge_layer)

    # Resize icon and clip to inner circle.
    icon_resized = icon_rgba.resize((hi_diam, hi_diam), Image.Resampling.LANCZOS)
    circle_mask = Image.new("L", (hi_diam, hi_diam), 0)
    mask_draw = ImageDraw.Draw(circle_mask)
    mask_draw.ellipse((0, 0, hi_diam - 1, hi_diam - 1), fill=255)

    r_ch, g_ch, b_ch, a_ch = icon_resized.split()
    clipped_alpha = Image.fromarray(
        np.minimum(np.asarray(a_ch), np.asarray(circle_mask)), mode="L"
    )
    icon_clipped = Image.merge("RGBA", (r_ch, g_ch, b_ch, clipped_alpha))
    icon_layer = Image.new("RGBA", (hi_canvas, hi_canvas), (0, 0, 0, 0))
    icon_layer.paste(icon_clipped, (off + hi_ring, off + hi_ring))
    canvas = Image.alpha_composite(canvas, icon_layer)

    # Draw ring around the icon.
    if not face_only:
        ring_layer = Image.new("RGBA", (hi_canvas, hi_canvas), (0, 0, 0, 0))
        ring_draw = ImageDraw.Draw(ring_layer)
        ring_draw.ellipse(
            (off, off, off + hi_total - 1, off + hi_total - 1),
            outline=(*ring_rgb, 255),
            width=hi_ring,
        )
        canvas = Image.alpha_composite(canvas, ring_layer)

    return canvas.resize((canvas_px, canvas_px), Image.Resampling.LANCZOS)


def paste_centered(
    base_rgba: Image.Image, sprite_rgba: Image.Image, cx: float, cy: float
) -> Image.Image:
    """Composite sprite_rgba onto base_rgba centered at (cx, cy)."""
    layer = Image.new("RGBA", base_rgba.size, (0, 0, 0, 0))
    left = int(round(cx - sprite_rgba.width / 2.0))
    top = int(round(cy - sprite_rgba.height / 2.0))
    layer.paste(sprite_rgba, (left, top), sprite_rgba)
    return Image.alpha_composite(base_rgba, layer)


def compose_overlap(
    base_rgba: Image.Image,
    main_sprite: Image.Image,
    cx: float,
    cy: float,
    other_sprite: Image.Image,
    ocx: float,
    ocy: float,
    overlap_order: str,
) -> Image.Image:
    """Composite main and overlapping agent sprites in the specified front/back order."""
    if overlap_order == "other_front":
        composed = paste_centered(base_rgba, main_sprite, cx, cy)
        return paste_centered(composed, other_sprite, ocx, ocy)
    if overlap_order == "main_front":
        composed = paste_centered(base_rgba, other_sprite, ocx, ocy)
        return paste_centered(composed, main_sprite, cx, cy)
    raise DatasetGenerationError(f"Unknown overlap_order: {overlap_order}")


def draw_death_marker(
    base_rgba: Image.Image,
    cx: float,
    cy: float,
    diameter_px: int,
    color_rgb: tuple[int, int, int] = DEATH_MARKER_COLORS["red"],
) -> Image.Image:
    """Overlay an 'X' death marker centered on the player icon in the given RGB color."""
    hi_size = PATCH_SIZE * SUPERSAMPLE
    layer = Image.new("RGBA", (hi_size, hi_size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)

    half = max(4.0, diameter_px * 0.42) * SUPERSAMPLE
    hcx = cx * SUPERSAMPLE
    hcy = cy * SUPERSAMPLE

    p1 = (hcx - half, hcy - half)
    p2 = (hcx + half, hcy + half)
    p3 = (hcx + half, hcy - half)
    p4 = (hcx - half, hcy + half)

    # Dark outline + red/blue cross matching broadcast minimap death markers.
    outline_w = int(round(2.6 * SUPERSAMPLE))
    inner_w = int(round(1.4 * SUPERSAMPLE))
    draw.line([p1, p2], fill=(20, 20, 20, 230), width=outline_w)
    draw.line([p3, p4], fill=(20, 20, 20, 230), width=outline_w)
    draw.line([p1, p2], fill=(*color_rgb, 240), width=inner_w)
    draw.line([p3, p4], fill=(*color_rgb, 240), width=inner_w)

    down = layer.resize((PATCH_SIZE, PATCH_SIZE), Image.Resampling.LANCZOS)
    return Image.alpha_composite(base_rgba, down)


def apply_ability_overlay(
    base_rgba: Image.Image, alpha: float, rng: np.random.Generator
) -> Image.Image:
    """Overlay a semi-transparent colored region simulating minimap abilities."""
    color = ABILITY_COLORS[int(rng.integers(0, len(ABILITY_COLORS)))]
    alpha_byte = int(round(alpha * 255))
    overlay = Image.new("RGBA", (PATCH_SIZE, PATCH_SIZE), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)

    if rng.random() < 0.5:
        # Full patch tint (inside smoke / large AoE).
        draw.rectangle(
            (0, 0, PATCH_SIZE - 1, PATCH_SIZE - 1),
            fill=(*color, alpha_byte),
        )
    else:
        # Partial circular AoE / smoke edge.
        ox = float(rng.uniform(-6.0, PATCH_SIZE + 6.0))
        oy = float(rng.uniform(-6.0, PATCH_SIZE + 6.0))
        rad = float(rng.uniform(14.0, 28.0))
        draw.ellipse(
            (ox - rad, oy - rad, ox + rad, oy + rad),
            fill=(*color, alpha_byte),
        )

    return Image.alpha_composite(base_rgba, overlay)


def apply_jpeg_compression(img_rgb: Image.Image, quality: int) -> Image.Image:
    """Round-trip an RGB image through JPEG compression in memory."""
    buf = io.BytesIO()
    img_rgb.save(buf, format="JPEG", quality=quality, subsampling="4:2:0")
    buf.seek(0)
    with Image.open(buf) as decoded:
        return decoded.convert("RGB")


def _alpha_mask_on_patch(sprite_rgba: Image.Image, cx: float, cy: float) -> np.ndarray:
    """Boolean PATCH_SIZE^2 mask of sprite pixels with alpha >= 128, placed like paste_centered()."""
    layer = Image.new("L", (PATCH_SIZE, PATCH_SIZE), 0)
    left = int(round(cx - sprite_rgba.width / 2.0))
    top = int(round(cy - sprite_rgba.height / 2.0))
    layer.paste(sprite_rgba.getchannel("A"), (left, top))
    return np.asarray(layer) >= 128


def compute_main_visible_ratio(
    main_face_sprite: Image.Image,
    cx: float,
    cy: float,
    other_sprite: Image.Image | None,
    ocx: float,
    ocy: float,
    overlap_order: str,
) -> float:
    """Fraction of the main face disc (alpha>=128) not covered by the other sprite, in [0, 1].

    Returns 1.0 when there is no overlap or the main icon is drawn in front.
    """
    if other_sprite is None or overlap_order != "other_front":
        return 1.0
    face = _alpha_mask_on_patch(main_face_sprite, cx, cy)
    n_face = int(face.sum())
    if n_face == 0:
        return 1.0
    covered = _alpha_mask_on_patch(other_sprite, ocx, ocy)
    return round(float((face & ~covered).sum()) / n_face, 3)


def place_overlap_center(
    rng: np.random.Generator, cx: float, cy: float, dist: float
) -> tuple[float, float, int]:
    """Pick the other icon center at distance dist from (cx, cy), keeping it inside the patch.

    Re-draws the angle up to OVERLAP_MAX_REDRAWS times until the center lies in
    [OVERLAP_CENTER_MARGIN, PATCH_SIZE - OVERLAP_CENTER_MARGIN]; if every draw fails the last
    one is clamped into that range. Returns (ocx, ocy, redraws) where redraws == OVERLAP_MAX_REDRAWS
    marks the clamped fallback.
    """
    lo = float(OVERLAP_CENTER_MARGIN)
    hi = float(PATCH_SIZE - OVERLAP_CENTER_MARGIN)
    ocx = ocy = 0.0
    for attempt in range(OVERLAP_MAX_REDRAWS):
        angle = float(rng.uniform(0.0, 2.0 * math.pi))
        ocx = cx + dist * math.cos(angle)
        ocy = cy + dist * math.sin(angle)
        if lo <= ocx <= hi and lo <= ocy <= hi:
            return ocx, ocy, attempt
    return min(max(ocx, lo), hi), min(max(ocy, lo), hi), OVERLAP_MAX_REDRAWS


def _roll_wedge_params(
    rng: np.random.Generator, enable_direction_wedge: bool
) -> tuple[float | None, float, int]:
    """Sample optional direction wedge parameters (angle_rad, len_ratio, angle_deg)."""
    if enable_direction_wedge and rng.random() < PROB_DIRECTION_WEDGE:
        theta = float(rng.uniform(0.0, 2.0 * math.pi))
        ratio = float(rng.uniform(WEDGE_LEN_MIN_RATIO, WEDGE_LEN_MAX_RATIO))
        deg = int(round(math.degrees(theta))) % 360
        return theta, ratio, deg
    return None, 0.36, -1


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _pick_ring(
    rng: np.random.Generator,
    ring_colors: list[tuple[str, tuple[int, int, int]]],
    yellow_ring_prob: float,
) -> tuple[str, tuple[int, int, int]]:
    """Pick a ring color: yellow (spectated player) with yellow_ring_prob, else a team color."""
    if rng.random() < yellow_ring_prob:
        return "yellow", YELLOW_RING_RGB
    return ring_colors[int(rng.integers(0, len(ring_colors)))]


def _build_overlap(
    rng: np.random.Generator,
    icons: list[IconAsset],
    other_indices: list[int],
    ring_colors: list[tuple[str, tuple[int, int, int]]],
    diam_range: tuple[int, int],
    wedge_on: bool,
    main_diam: int,
    cx: float,
    cy: float,
) -> dict[str, object]:
    """Roll the overlapping-neighbour parameters and render its sprite."""
    ratio = round(float(rng.uniform(0.10, 0.60)), 3)
    order = "other_front" if rng.random() < 0.5 else "main_front"
    other_icon = icons[other_indices[int(rng.integers(0, len(other_indices)))]]
    other_diam = int(rng.integers(diam_range[0], diam_range[1] + 1))
    other_ring_w = round(float(rng.uniform(RING_WIDTH_MIN, RING_WIDTH_MAX)), 2)
    _, other_rgb = ring_colors[int(rng.integers(0, len(ring_colors)))]
    o_wedge_rad, o_wedge_ratio, _ = _roll_wedge_params(rng, wedge_on)
    sprite = render_ringed_icon(
        other_icon.image, other_diam, other_rgb, other_ring_w,
        wedge_angle_rad=o_wedge_rad, wedge_len_ratio=o_wedge_ratio,
    )
    dist = max(1.0, main_diam / 2.0 + other_diam / 2.0 - ratio * main_diam)
    ocx, ocy, redraws = place_overlap_center(rng, cx, cy, dist)
    return {
        "ratio": ratio, "order": order, "sprite": sprite,
        "ocx": ocx, "ocy": ocy, "redraws": redraws,
    }


def _degrade(
    rng: np.random.Generator, composed: Image.Image, stats: dict[str, int]
) -> tuple[Image.Image, float, int]:
    """Ability overlay, brightness/contrast jitter, JPEG/blur. Returns (rgb, alpha_overlay, jpeg_quality)."""
    alpha_overlay = 0.0
    if rng.random() < PROB_ALPHA_OVERLAY:
        alpha_overlay = round(float(rng.uniform(0.10, 0.30)), 3)
        composed = apply_ability_overlay(composed, alpha_overlay, rng)
        stats["alpha_overlay"] += 1

    img_rgb = composed.convert("RGB")
    img_rgb = ImageEnhance.Brightness(img_rgb).enhance(float(rng.uniform(0.90, 1.10)))
    img_rgb = ImageEnhance.Contrast(img_rgb).enhance(float(rng.uniform(0.90, 1.10)))

    jpeg_quality = 0
    deg_roll = float(rng.random())
    if deg_roll < PROB_JPEG:
        jpeg_quality = int(rng.integers(40, 91))
        img_rgb = apply_jpeg_compression(img_rgb, jpeg_quality)
        stats["jpeg"] += 1
    elif deg_roll < PROB_JPEG + PROB_BLUR:
        img_rgb = img_rgb.filter(
            ImageFilter.GaussianBlur(radius=float(rng.uniform(0.4, 0.9)))
        )
        stats["blur"] += 1
    return img_rgb, alpha_overlay, jpeg_quality


def write_manifest(
    out_dir: Path,
    backgrounds_dir: Path,
    backgrounds: list[BackgroundAsset],
    bg_usage: dict[str, int],
    forbidden_tokens: Sequence[str],
    params: dict[str, object],
) -> Path:
    """Write manifest.json proving which backgrounds were available/used and that none were forbidden."""
    entries = []
    for bg in backgrounds:
        entries.append(
            {
                "name": bg.name,
                "size": [bg.width, bg.height],
                "sha256": _sha256(backgrounds_dir / bg.name),
                "samples": int(bg_usage.get(bg.name, 0)),
            }
        )
    names = [e["name"] for e in entries]
    manifest = {
        "forbidden_tokens": list(forbidden_tokens),
        "forbidden_found": find_forbidden_backgrounds(names, forbidden_tokens),
        "backgrounds": entries,
        "params": params,
    }
    path = out_dir / "manifest.json"
    path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    return path


def generate_dataset(
    icons_dir: Path,
    backgrounds_dir: Path,
    out_dir: Path,
    per_class: int,
    seed: int,
    ring_colors: list[tuple[str, tuple[int, int, int]]],
    enable_direction_wedge: bool = True,
    min_diameter: int | None = None,
    max_diameter: int | None = None,
    yellow_ring_prob: float = DEFAULT_YELLOW_RING_PROB,
    forbidden_bg_tokens: Sequence[str] = DEFAULT_FORBIDDEN_BG_TOKENS,
) -> dict[str, object]:
    """Generate the synthetic dataset and write images + metadata.csv + manifest.json.

    min/max_diameter default to the module MIN_DIAMETER/MAX_DIAMETER (10..15 px, matching the
    real 10.93..12.99 px minimap icons). Overlap-neighbour centers are re-drawn (max 16 times)
    to stay inside the patch; main_visible_ratio records the uncovered face fraction.
    """
    lo_d = MIN_DIAMETER if min_diameter is None else min_diameter
    hi_d = MAX_DIAMETER if max_diameter is None else max_diameter
    if per_class <= 0:
        raise DatasetGenerationError(f"--per-class must be positive, got {per_class}.")
    if not (2 <= lo_d <= hi_d):
        raise DatasetGenerationError(f"Invalid diameter range: {lo_d}..{hi_d}.")
    if not (0.0 <= yellow_ring_prob <= 1.0):
        raise DatasetGenerationError(f"--yellow-ring-prob must be in [0,1], got {yellow_ring_prob}.")

    icons = load_icons(icons_dir)
    backgrounds = load_backgrounds(backgrounds_dir, forbidden_bg_tokens)

    images_dir = out_dir / "images"
    images_dir.mkdir(parents=True, exist_ok=True)
    for stale_png in images_dir.glob("*.png"):
        stale_png.unlink()
    csv_path = out_dir / "metadata.csv"

    rng = np.random.default_rng(seed)
    crop_sampler = BackgroundCropSampler(backgrounds, rng)
    idx_width = max(4, len(str(per_class - 1)))

    class_counts: dict[str, int] = {}
    bg_usage: dict[str, int] = {}
    stats = {
        "total": 0, "overlap": 0, "overlap_other_front": 0, "overlap_main_front": 0,
        "overlap_redrawn": 0, "overlap_clamped": 0, "low_visibility": 0,
        "death_marker": 0, "death_marker_red": 0, "death_marker_blue": 0,
        "ring_yellow": 0, "direction_wedge": 0, "alpha_overlay": 0, "jpeg": 0, "blur": 0,
    }

    with csv_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=CSV_COLUMNS)
        writer.writeheader()

        for icon_idx, icon in enumerate(icons):
            other_indices = [i for i in range(len(icons)) if i != icon_idx]
            class_counts[icon.agent] = 0

            for sample_i in range(per_class):
                bg_crop, bg_name = crop_sampler.sample_with_name()
                bg_patch = bg_crop.convert("RGBA")
                bg_usage[bg_name] = bg_usage.get(bg_name, 0) + 1

                diameter_px = int(rng.integers(lo_d, hi_d + 1))
                jitter_x = int(rng.integers(-JITTER_RANGE, JITTER_RANGE + 1))
                jitter_y = int(rng.integers(-JITTER_RANGE, JITTER_RANGE + 1))
                ring_width = round(float(rng.uniform(RING_WIDTH_MIN, RING_WIDTH_MAX)), 2)
                ring_name, ring_rgb = _pick_ring(rng, ring_colors, yellow_ring_prob)
                if ring_name == "yellow":
                    stats["ring_yellow"] += 1

                cx = PATCH_SIZE / 2.0 + jitter_x
                cy = PATCH_SIZE / 2.0 + jitter_y

                wedge_rad, wedge_ratio, wedge_deg = _roll_wedge_params(
                    rng, enable_direction_wedge
                )
                direction_wedge = 1 if wedge_rad is not None else 0
                stats["direction_wedge"] += direction_wedge

                main_sprite = render_ringed_icon(
                    icon.image, diameter_px, ring_rgb, ring_width,
                    wedge_angle_rad=wedge_rad, wedge_len_ratio=wedge_ratio,
                )

                # 1. Partial overlap with another agent icon (randomized draw order).
                ov = {"ratio": 0.0, "order": "none", "ocx": -1.0, "ocy": -1.0, "redraws": 0}
                visible_ratio = 1.0
                if rng.random() < PROB_OVERLAP:
                    ov = _build_overlap(
                        rng, icons, other_indices, ring_colors, (lo_d, hi_d),
                        enable_direction_wedge, diameter_px, cx, cy,
                    )
                    composed = compose_overlap(
                        bg_patch, main_sprite, cx, cy,
                        ov["sprite"], ov["ocx"], ov["ocy"], ov["order"],
                    )
                    face_sprite = render_ringed_icon(
                        icon.image, diameter_px, ring_rgb, ring_width,
                        wedge_angle_rad=wedge_rad, wedge_len_ratio=wedge_ratio,
                        face_only=True,
                    )
                    visible_ratio = compute_main_visible_ratio(
                        face_sprite, cx, cy, ov["sprite"], ov["ocx"], ov["ocy"], ov["order"]
                    )
                    stats["overlap"] += 1
                    stats[f"overlap_{ov['order']}"] += 1
                    stats["overlap_redrawn"] += int(0 < ov["redraws"] < OVERLAP_MAX_REDRAWS)
                    stats["overlap_clamped"] += int(ov["redraws"] >= OVERLAP_MAX_REDRAWS)
                    stats["low_visibility"] += int(visible_ratio < MIN_VISIBLE_RATIO_FOR_TRAINING)
                else:
                    composed = paste_centered(bg_patch, main_sprite, cx, cy)

                # 2. Death marker (X) in red or blue.
                death_marker = 0
                death_marker_color = "none"
                if rng.random() < PROB_DEATH_MARKER:
                    death_marker = 1
                    death_marker_color = "red" if rng.random() < 0.5 else "blue"
                    composed = draw_death_marker(
                        composed, cx, cy, diameter_px,
                        color_rgb=DEATH_MARKER_COLORS[death_marker_color],
                    )
                    stats["death_marker"] += 1
                    stats[f"death_marker_{death_marker_color}"] += 1

                # 3-5. Ability overlay, brightness/contrast jitter, JPEG or blur.
                img_rgb, alpha_overlay, jpeg_quality = _degrade(rng, composed, stats)

                filename = f"{icon.agent}_{sample_i:0{idx_width}d}.png"
                img_rgb.save(images_dir / filename, format="PNG")

                writer.writerow(
                    {
                        "filename": filename,
                        "agent": icon.agent,
                        "background": bg_name,
                        "ring_color": ring_name,
                        "ring_width_px": ring_width,
                        "diameter_px": diameter_px,
                        "jitter_x": jitter_x,
                        "jitter_y": jitter_y,
                        "overlap_ratio": ov["ratio"],
                        "overlap_order": ov["order"],
                        "other_cx": round(float(ov["ocx"]), 2),
                        "other_cy": round(float(ov["ocy"]), 2),
                        "overlap_redraws": ov["redraws"],
                        "main_visible_ratio": f"{visible_ratio:.3f}",
                        "death_marker": death_marker,
                        "death_marker_color": death_marker_color,
                        "direction_wedge": direction_wedge,
                        "wedge_angle_deg": wedge_deg,
                        "alpha_overlay": alpha_overlay,
                        "jpeg_quality": jpeg_quality,
                        "seed": seed,
                    }
                )
                class_counts[icon.agent] += 1
                stats["total"] += 1

    manifest_path = write_manifest(
        out_dir, backgrounds_dir, backgrounds, bg_usage, forbidden_bg_tokens,
        {
            "seed": seed, "per_class": per_class, "min_diameter": lo_d, "max_diameter": hi_d,
            "ring_width_range": [RING_WIDTH_MIN, RING_WIDTH_MAX],
            "yellow_ring_prob": yellow_ring_prob, "yellow_ring_rgb": list(YELLOW_RING_RGB),
            "overlap_center_margin": OVERLAP_CENTER_MARGIN,
            "overlap_max_redraws": OVERLAP_MAX_REDRAWS,
            "min_visible_ratio_for_training": MIN_VISIBLE_RATIO_FOR_TRAINING,
            "direction_wedge": enable_direction_wedge,
            "icons": [i.agent for i in icons],
        },
    )
    return {
        "class_counts": class_counts, "stats": stats, "csv_path": csv_path,
        "manifest_path": manifest_path, "bg_usage": bg_usage,
    }


def print_summary(result: dict[str, object]) -> None:
    """Print class counts and degradation rates to stdout."""
    class_counts: dict[str, int] = result["class_counts"]  # type: ignore[assignment]
    stats: dict[str, int] = result["stats"]  # type: ignore[assignment]
    total = stats["total"]

    print("=== Generation Summary ===")
    print(f"Total images: {total} ({len(class_counts)} classes)")
    print("Per-class counts:")
    for agent, count in class_counts.items():
        print(f"  {agent}: {count}")

    def pct(n: int) -> str:
        return f"{(100.0 * n / total):.2f}%" if total else "0.00%"

    print("Degradation rates:")
    print(
        f"  overlap:         {stats['overlap']} ({pct(stats['overlap'])}) "
        f"[other_front={stats['overlap_other_front']}, main_front={stats['overlap_main_front']}, "
        f"redrawn={stats['overlap_redrawn']}, clamped={stats['overlap_clamped']}, "
        f"low_visibility<{MIN_VISIBLE_RATIO_FOR_TRAINING}={stats['low_visibility']}]"
    )
    print(f"  ring_yellow:     {stats['ring_yellow']} ({pct(stats['ring_yellow'])})")
    print(
        f"  death_marker:    {stats['death_marker']} ({pct(stats['death_marker'])}) "
        f"[red={stats['death_marker_red']}, blue={stats['death_marker_blue']}]"
    )
    print(f"  direction_wedge: {stats['direction_wedge']} ({pct(stats['direction_wedge'])})")
    print(f"  alpha_overlay:   {stats['alpha_overlay']} ({pct(stats['alpha_overlay'])})")
    print(f"  jpeg:            {stats['jpeg']} ({pct(stats['jpeg'])})")
    print(f"  gaussian_blur:   {stats['blur']} ({pct(stats['blur'])})")


def _check_new_columns(
    rows: list[dict[str, str]],
    manifest_path: Path,
    min_diameter: int | None,
    max_diameter: int | None,
) -> None:
    """Self-test assertions for the 3b-2 columns (diameter range, yellow ring, redraw, visibility)."""
    lo = MIN_DIAMETER if min_diameter is None else min_diameter
    hi = MAX_DIAMETER if max_diameter is None else max_diameter
    diams = {int(r["diameter_px"]) for r in rows}
    assert diams and min(diams) >= lo and max(diams) <= hi, f"diameter out of {lo}..{hi}: {diams}"
    ring_names = {r["ring_color"] for r in rows}
    assert "yellow" in ring_names, f"expected yellow rings in self-test, got {ring_names}"
    for r in rows:
        assert RING_WIDTH_MIN <= float(r["ring_width_px"]) <= RING_WIDTH_MAX
        vis = float(r["main_visible_ratio"])
        assert 0.0 <= vis <= 1.0, f"main_visible_ratio out of range: {vis}"
        if r["overlap_order"] != "other_front":
            assert vis == 1.0, f"visible ratio must be 1.0 unless other_front: {r}"
        if r["overlap_order"] != "none":
            ocx, ocy = float(r["other_cx"]), float(r["other_cy"])
            assert OVERLAP_CENTER_MARGIN <= ocx <= PATCH_SIZE - OVERLAP_CENTER_MARGIN, ocx
            assert OVERLAP_CENTER_MARGIN <= ocy <= PATCH_SIZE - OVERLAP_CENTER_MARGIN, ocy
    assert any(
        r["overlap_order"] == "other_front" and float(r["main_visible_ratio"]) < 1.0 for r in rows
    ), "expected at least one partially covered main icon"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert manifest["forbidden_found"] == [], manifest["forbidden_found"]
    assert manifest["backgrounds"], "manifest lists no backgrounds"


def run_self_test(
    seed: int,
    ring_colors: list[tuple[str, tuple[int, int, int]]],
    enable_direction_wedge: bool = True,
    min_diameter: int | None = None,
    max_diameter: int | None = None,
    yellow_ring_prob: float = 0.15,
) -> None:
    """Run an end-to-end self-test with generated solid-color dummy assets."""
    dummy_agents = [
        ("Jett", (120, 200, 255, 255)),
        ("Omen", (90, 70, 160, 255)),
        ("Sova", (60, 130, 210, 255)),
    ]
    per_class = 80

    with tempfile.TemporaryDirectory(prefix="val_icon_selftest_") as tmp:
        tmp_path = Path(tmp)
        icons_dir = tmp_path / "icons"
        bg_dir = tmp_path / "backgrounds"
        out_dir_a = tmp_path / "out_a"
        out_dir_b = tmp_path / "out_b"
        icons_dir.mkdir()
        bg_dir.mkdir()

        # Create dummy transparent PNG icons.
        for name, rgba in dummy_agents:
            img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
            draw = ImageDraw.Draw(img)
            draw.ellipse((4, 4, 60, 60), fill=rgba)
            img.save(icons_dir / f"{name}.png", format="PNG")

        # Create dummy solid-color backgrounds.
        for idx, rgb in enumerate([(40, 50, 60), (70, 80, 75)]):
            bg = Image.new("RGB", (128, 128), rgb)
            bg.save(bg_dir / f"map_{idx}.png", format="PNG")

        result_a = generate_dataset(
            icons_dir=icons_dir,
            backgrounds_dir=bg_dir,
            out_dir=out_dir_a,
            per_class=per_class,
            seed=seed,
            ring_colors=ring_colors,
            enable_direction_wedge=enable_direction_wedge,
            min_diameter=min_diameter,
            max_diameter=max_diameter,
            yellow_ring_prob=yellow_ring_prob,
        )
        print_summary(result_a)

        # Verify generated image count and size.
        expected_total = len(dummy_agents) * per_class
        generated_pngs = sorted((out_dir_a / "images").glob("*.png"))
        assert len(generated_pngs) == expected_total, (
            f"Expected {expected_total} images, got {len(generated_pngs)}"
        )
        for img_path in generated_pngs:
            with Image.open(img_path) as im:
                assert im.size == (PATCH_SIZE, PATCH_SIZE), (
                    f"Unexpected size {im.size} for {img_path}"
                )

        # Verify CSV header, row count, class balance, and 3-fix columns.
        csv_path = out_dir_a / "metadata.csv"
        assert csv_path.is_file(), "metadata.csv not created"
        with csv_path.open("r", encoding="utf-8", newline="") as f:
            reader = csv.DictReader(f)
            assert reader.fieldnames == CSV_COLUMNS, (
                f"CSV columns mismatch: {reader.fieldnames} != {CSV_COLUMNS}"
            )
            rows = list(reader)
        assert len(rows) == expected_total, (
            f"Expected {expected_total} CSV rows, got {len(rows)}"
        )
        for name, _ in dummy_agents:
            cnt = sum(1 for r in rows if r["agent"] == name)
            assert cnt == per_class, f"Class {name} count mismatch: {cnt} != {per_class}"

        overlap_orders = {r["overlap_order"] for r in rows}
        assert {"none", "other_front", "main_front"}.issubset(overlap_orders), (
            f"Expected both overlap orders in self-test, got {overlap_orders}"
        )
        death_colors = {r["death_marker_color"] for r in rows}
        assert {"none", "red", "blue"}.issubset(death_colors), (
            f"Expected both red and blue death markers in self-test, got {death_colors}"
        )
        if enable_direction_wedge:
            wedge_flags = {r["direction_wedge"] for r in rows}
            assert wedge_flags == {"0", "1"}, (
                f"Expected both 0 and 1 direction_wedge values, got {wedge_flags}"
            )
            for r in rows:
                deg = int(r["wedge_angle_deg"])
                if r["direction_wedge"] == "1":
                    assert 0 <= deg < 360, f"Invalid wedge_angle_deg={deg}"
                else:
                    assert deg == -1, f"Expected wedge_angle_deg=-1 when off, got {deg}"

        _check_new_columns(rows, out_dir_a / "manifest.json", min_diameter, max_diameter)

        # Verify determinism with the same seed.
        generate_dataset(
            icons_dir=icons_dir,
            backgrounds_dir=bg_dir,
            out_dir=out_dir_b,
            per_class=per_class,
            seed=seed,
            ring_colors=ring_colors,
            enable_direction_wedge=enable_direction_wedge,
            min_diameter=min_diameter,
            max_diameter=max_diameter,
            yellow_ring_prob=yellow_ring_prob,
        )
        assert (out_dir_a / "metadata.csv").read_text(encoding="utf-8") == (
            out_dir_b / "metadata.csv"
        ).read_text(encoding="utf-8"), "Non-deterministic CSV output for identical seed"
        sample_name = generated_pngs[0].name
        assert (out_dir_a / "images" / sample_name).read_bytes() == (
            out_dir_b / "images" / sample_name
        ).read_bytes(), "Non-deterministic image output for identical seed"

    print("Self-test PASSED.")


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Generate synthetic 32x32 VALORANT minimap player icon dataset."
    )
    parser.add_argument("--icons-dir", type=Path, help="Directory of transparent agent PNGs.")
    parser.add_argument(
        "--backgrounds-dir", type=Path, help="Directory of minimap background images (png/jpg)."
    )
    parser.add_argument("--out-dir", type=Path, help="Output directory.")
    parser.add_argument(
        "--per-class", type=int, default=2000, help="Images to generate per class (default: 2000)."
    )
    parser.add_argument(
        "--seed", type=int, default=42, help="Random seed for reproducibility (default: 42)."
    )
    parser.add_argument(
        "--ring-colors",
        type=str,
        default=DEFAULT_RING_COLORS,
        help=f"Two ring colors as 'name:R,G,B;name:R,G,B' (default: '{DEFAULT_RING_COLORS}').",
    )
    parser.add_argument(
        "--min-diameter", type=int, default=MIN_DIAMETER,
        help=f"Minimum icon diameter in px (default: {MIN_DIAMETER}; real icons are 10.93-12.99 px).",
    )
    parser.add_argument(
        "--max-diameter", type=int, default=MAX_DIAMETER,
        help=f"Maximum icon diameter in px (default: {MAX_DIAMETER}).",
    )
    parser.add_argument(
        "--yellow-ring-prob", type=float, default=DEFAULT_YELLOW_RING_PROB,
        help=(
            f"Probability of a yellow (spectated) ring, RGB {YELLOW_RING_RGB} "
            f"(default: {DEFAULT_YELLOW_RING_PROB}; real rate 3.9%%)."
        ),
    )
    parser.add_argument(
        "--forbid-bg-tokens", type=str, default=",".join(DEFAULT_FORBIDDEN_BG_TOKENS),
        help="Comma-separated background file-name tokens that abort generation "
        "(default keeps test_sealed maps ascent/summit and match 754742 out).",
    )
    parser.add_argument(
        "--no-direction-wedge",
        action="store_true",
        help="Disable rendering the player facing direction wedge.",
    )
    parser.add_argument(
        "--self-test",
        action="store_true",
        help="Run built-in verification using temporary dummy assets.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)
    enable_direction_wedge = not args.no_direction_wedge

    try:
        ring_colors = parse_ring_colors(args.ring_colors)
        if args.self_test:
            run_self_test(
                seed=args.seed,
                ring_colors=ring_colors,
                enable_direction_wedge=enable_direction_wedge,
                min_diameter=args.min_diameter,
                max_diameter=args.max_diameter,
                yellow_ring_prob=max(args.yellow_ring_prob, 0.15),
            )
            return 0

        missing = [
            flag
            for flag, val in (
                ("--icons-dir", args.icons_dir),
                ("--backgrounds-dir", args.backgrounds_dir),
                ("--out-dir", args.out_dir),
            )
            if val is None
        ]
        if missing:
            raise DatasetGenerationError(
                f"Missing required arguments: {', '.join(missing)}"
            )

        result = generate_dataset(
            icons_dir=args.icons_dir,
            backgrounds_dir=args.backgrounds_dir,
            out_dir=args.out_dir,
            per_class=args.per_class,
            seed=args.seed,
            ring_colors=ring_colors,
            enable_direction_wedge=enable_direction_wedge,
            min_diameter=args.min_diameter,
            max_diameter=args.max_diameter,
            yellow_ring_prob=args.yellow_ring_prob,
            forbidden_bg_tokens=[t.strip() for t in args.forbid_bg_tokens.split(",") if t.strip()],
        )
        print_summary(result)
        return 0
    except DatasetGenerationError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
