"""Offline unit tests for tools/gen_icon_dataset.py and tools/stage3b_fetch_icons.py."""
from __future__ import annotations

import csv
import math
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "tools"))

import gen_icon_dataset as GEN  # noqa: E402
import stage3b_fetch_icons as FETCH  # noqa: E402


def _make_dummy_assets(tmp_path: Path) -> tuple[Path, Path]:
    icons_dir = tmp_path / "icons"
    bg_dir = tmp_path / "backgrounds"
    icons_dir.mkdir(exist_ok=True)
    bg_dir.mkdir(exist_ok=True)

    for name, rgba in (
        ("Jett", (120, 200, 255, 255)),
        ("Omen", (90, 70, 160, 255)),
        ("Sova", (60, 130, 210, 255)),
    ):
        im = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
        ImageDraw.Draw(im).ellipse((4, 4, 60, 60), fill=rgba)
        im.save(icons_dir / f"{name}.png", format="PNG")

    for idx, rgb in enumerate(((45, 55, 65), (80, 90, 85))):
        Image.new("RGB", (128, 128), rgb).save(bg_dir / f"bg_{idx}.png", format="PNG")

    return icons_dir, bg_dir


def test_self_test_cli_passes() -> None:
    assert GEN.main(["--self-test"]) == 0


def test_overlap_order_randomized_and_pixel_effect(tmp_path: Path, monkeypatch) -> None:
    icons_dir, bg_dir = _make_dummy_assets(tmp_path)
    out_dir = tmp_path / "out"
    colors = GEN.parse_ring_colors(GEN.DEFAULT_RING_COLORS)
    GEN.generate_dataset(
        icons_dir=icons_dir,
        backgrounds_dir=bg_dir,
        out_dir=out_dir,
        per_class=40,
        seed=42,
        ring_colors=colors,
    )
    with (out_dir / "metadata.csv").open("r", encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    orders = {r["overlap_order"] for r in rows}
    assert {"none", "other_front", "main_front"}.issubset(orders)

    # Direct compose_overlap unit check: main_front keeps main center; other_front overwrites it.
    bg = Image.new("RGBA", (32, 32), (30, 30, 30, 255))
    main_icon = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    ImageDraw.Draw(main_icon).ellipse((2, 2, 62, 62), fill=(250, 20, 20, 255))
    other_icon = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    ImageDraw.Draw(other_icon).ellipse((2, 2, 62, 62), fill=(20, 20, 250, 255))

    main_sp = GEN.render_ringed_icon(main_icon, 18, (62, 212, 148), 1)
    other_sp = GEN.render_ringed_icon(other_icon, 18, (235, 75, 75), 1)

    front_main = GEN.compose_overlap(bg, main_sp, 16.0, 16.0, other_sp, 18.0, 16.0, "main_front")
    front_other = GEN.compose_overlap(bg, main_sp, 16.0, 16.0, other_sp, 18.0, 16.0, "other_front")

    px_main = front_main.getpixel((16, 16))
    px_other = front_other.getpixel((16, 16))
    assert px_main[0] > px_main[2] + 100
    assert px_other[2] > px_other[0] + 100

    # End-to-end generate_dataset check: CSV overlap_order matches actual pixel dominance.
    c_icons = tmp_path / "c_icons"
    c_bg = tmp_path / "c_bg"
    c_out = tmp_path / "c_out"
    c_icons.mkdir()
    c_bg.mkdir()
    for name, rgba in (("A_red", (250, 20, 20, 255)), ("B_blue", (20, 20, 250, 255))):
        im = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
        ImageDraw.Draw(im).ellipse((2, 2, 62, 62), fill=rgba)
        im.save(c_icons / f"{name}.png")
    Image.new("RGB", (64, 64), (40, 40, 40)).save(c_bg / "bg.png")

    monkeypatch.setattr(GEN, "PROB_OVERLAP", 1.0)
    monkeypatch.setattr(GEN, "PROB_DEATH_MARKER", 0.0)
    monkeypatch.setattr(GEN, "PROB_ALPHA_OVERLAY", 0.0)
    monkeypatch.setattr(GEN, "PROB_JPEG", 0.0)
    monkeypatch.setattr(GEN, "PROB_BLUR", 0.0)
    monkeypatch.setattr(GEN, "JITTER_RANGE", 0)
    monkeypatch.setattr(GEN, "MIN_DIAMETER", 18)
    monkeypatch.setattr(GEN, "MAX_DIAMETER", 18)

    gray_colors = GEN.parse_ring_colors("g1:120,120,120;g2:120,120,120")
    # Yellow rings are not neutral (R>B), so disable them for this R-B dominance check.
    GEN.generate_dataset(
        c_icons, c_bg, c_out, per_class=30, seed=7, ring_colors=gray_colors, yellow_ring_prob=0.0
    )
    with (c_out / "metadata.csv").open("r", encoding="utf-8", newline="") as f:
        # Keep rows whose neighbour disc (D=18, r=9) lies fully inside the patch so the dominance
        # threshold is not diluted by pixels cropped at the border (centers may be as close as 2px).
        c_rows = [
            r for r in csv.DictReader(f)
            if float(r["overlap_ratio"]) >= 0.30
            and 9.0 <= float(r["other_cx"]) <= 23.0
            and 9.0 <= float(r["other_cy"]) <= 23.0
        ]
    seen_orders = {r["overlap_order"] for r in c_rows}
    assert {"main_front", "other_front"}.issubset(seen_orders)
    for r in c_rows:
        arr = np.asarray(Image.open(c_out / "images" / r["filename"]).convert("RGB"), dtype=np.int64)
        # Neutral bg/rings have R==B, so the front-most face dominates image-wide R-B sum.
        rb_diff = int(arr[:, :, 0].sum() - arr[:, :, 2].sum())
        is_red_front = (r["agent"] == "A_red") == (r["overlap_order"] == "main_front")
        if is_red_front:
            assert rb_diff > 5000
        else:
            assert rb_diff < -5000


def test_death_marker_red_and_blue(tmp_path: Path) -> None:
    base = Image.new("RGBA", (32, 32), (80, 80, 80, 255))
    red_img = GEN.draw_death_marker(base, 16.0, 16.0, 18, color_rgb=GEN.DEATH_MARKER_COLORS["red"])
    blue_img = GEN.draw_death_marker(base, 16.0, 16.0, 18, color_rgb=GEN.DEATH_MARKER_COLORS["blue"])

    r_arr = np.asarray(red_img, dtype=np.int16)
    b_arr = np.asarray(blue_img, dtype=np.int16)
    # On the X arms (center pixel), red has R > B while blue has B > R.
    rc = r_arr[16, 16]
    bc = b_arr[16, 16]
    assert rc[0] - rc[2] > 80
    assert bc[2] - bc[0] > 80

    icons_dir, bg_dir = _make_dummy_assets(tmp_path)
    out_dir = tmp_path / "out"
    GEN.generate_dataset(
        icons_dir=icons_dir,
        backgrounds_dir=bg_dir,
        out_dir=out_dir,
        per_class=80,
        seed=42,
        ring_colors=GEN.parse_ring_colors(GEN.DEFAULT_RING_COLORS),
    )
    with (out_dir / "metadata.csv").open("r", encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    death_colors = {r["death_marker_color"] for r in rows}
    assert {"none", "red", "blue"}.issubset(death_colors)


def test_direction_wedge_geometry_and_centering() -> None:
    icon = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    ImageDraw.Draw(icon).ellipse((2, 2, 62, 62), fill=(240, 240, 240, 255))
    ring_rgb = (62, 212, 148)

    no_wedge = GEN.render_ringed_icon(icon, 16, ring_rgb, 2, wedge_angle_rad=None)
    right_wedge = GEN.render_ringed_icon(icon, 16, ring_rgb, 2, wedge_angle_rad=0.0, wedge_len_ratio=0.40)
    down_wedge = GEN.render_ringed_icon(icon, 16, ring_rgb, 2, wedge_angle_rad=math.pi / 2.0, wedge_len_ratio=0.40)

    assert no_wedge.width == no_wedge.height
    assert right_wedge.width == right_wedge.height > no_wedge.width

    arr = np.asarray(right_wedge)
    cy = arr.shape[0] // 2
    cx = arr.shape[1] // 2
    # Face center remains white/bright and unobstructed by the green ring/wedge.
    center_px = arr[cy, cx]
    assert center_px[3] > 240 and center_px[0] > 200 and center_px[2] > 200

    # Outer ring radius is 10px (16/2 + 2). At +13px right (+x), wedge tip is opaque & green; at -13px left, transparent.
    tip_px = arr[cy, cx + 13]
    opp_px = arr[cy, cx - 13]
    assert tip_px[3] > 100 and tip_px[1] > tip_px[0]
    assert opp_px[3] < 10

    # Downward wedge puts opaque green pixel at +13px down (+y) and near-transparent at -13px up (-y).
    d_arr = np.asarray(down_wedge)
    dc = d_arr.shape[0] // 2
    assert d_arr[dc + 13, dc, 3] > 100
    assert d_arr[dc - 13, dc, 3] < 10

    # Transparent interior icon must stay transparent at center even with a direction wedge.
    ring_only_icon = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    ImageDraw.Draw(ring_only_icon).ellipse((8, 8, 56, 56), outline=(255, 255, 255, 255), width=4)
    hollow_wedge = GEN.render_ringed_icon(
        ring_only_icon, 16, ring_rgb, 2, wedge_angle_rad=0.0, wedge_len_ratio=0.40
    )
    h_arr = np.asarray(hollow_wedge)
    hc = h_arr.shape[0] // 2
    assert h_arr[hc, hc, 3] == 0
    assert h_arr[hc, hc + 13, 3] > 100


def test_determinism_same_seed(tmp_path: Path) -> None:
    icons_dir, bg_dir = _make_dummy_assets(tmp_path)
    out_a = tmp_path / "a"
    out_b = tmp_path / "b"
    colors = GEN.parse_ring_colors(GEN.DEFAULT_RING_COLORS)

    GEN.generate_dataset(icons_dir, bg_dir, out_a, per_class=10, seed=123, ring_colors=colors)
    GEN.generate_dataset(icons_dir, bg_dir, out_b, per_class=10, seed=123, ring_colors=colors)

    assert (out_a / "metadata.csv").read_text("utf-8") == (out_b / "metadata.csv").read_text("utf-8")
    pngs_a = sorted((out_a / "images").glob("*.png"))
    pngs_b = sorted((out_b / "images").glob("*.png"))
    assert len(pngs_a) == len(pngs_b) == 30
    assert pngs_a[0].read_bytes() == pngs_b[0].read_bytes()


def test_fetch_icons_norm_and_offline_verify(tmp_path: Path) -> None:
    assert FETCH.norm("KAY/O") == "kayo"
    assert FETCH.norm("Brimstone") == "brimstone"

    d = tmp_path / "icons"
    d.mkdir()
    im1 = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    ImageDraw.Draw(im1).ellipse((8, 8, 56, 56), fill=(255, 0, 0, 255))
    im1.save(d / "jett.png")

    im2 = Image.new("RGBA", (64, 64), (0, 255, 0, 255))
    im2.save(d / "omen.png")

    stats = FETCH.verify_icon_dir(d)
    assert stats["count"] == 2
    assert stats["sizes"] == {(64, 64): 2}
    assert stats["with_alpha"] == 2
    assert 0.4 < stats["opaque_min"] < 0.7
    assert stats["opaque_max"] == 1.0


def test_download_verified_png_rejects_corrupt_bytes(tmp_path: Path, monkeypatch) -> None:
    import io
    import pytest
    from PIL import UnidentifiedImageError

    class _Resp:
        def __init__(self, data: bytes) -> None:
            self._data = data
        def read(self) -> bytes:
            return self._data
        def __enter__(self):
            return self
        def __exit__(self, *args):
            return False

    bad_dest = tmp_path / "bad.png"
    monkeypatch.setattr(FETCH, "urlopen", lambda url, timeout=30: _Resp(b"not-a-png"))
    with pytest.raises(UnidentifiedImageError):
        FETCH._download_verified_png("https://example.invalid/bad.png", bad_dest)
    assert not bad_dest.exists()
    assert not bad_dest.with_suffix(".png.part").exists()

    buf = io.BytesIO()
    Image.new("RGBA", (8, 8), (1, 2, 3, 255)).save(buf, format="PNG")
    good_dest = tmp_path / "good.png"
    monkeypatch.setattr(FETCH, "urlopen", lambda url, timeout=30: _Resp(buf.getvalue()))
    FETCH._download_verified_png("https://example.invalid/good.png", good_dest)
    assert good_dest.is_file()
    assert not good_dest.with_suffix(".png.part").exists()


# ---------------------------------------------------------------------------
# accuracy-stage3b-2: 4 fixes (diameter CLI, yellow ring, overlap placement, visible ratio)
# and background-leak guard.
# ---------------------------------------------------------------------------
def _read_rows(out_dir: Path) -> list[dict[str, str]]:
    with (out_dir / "metadata.csv").open("r", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def test_default_diameter_matches_real_icons_and_is_cli_configurable(tmp_path: Path) -> None:
    assert (GEN.MIN_DIAMETER, GEN.MAX_DIAMETER) == (10, 15)
    args = GEN.build_arg_parser().parse_args([])
    assert (args.min_diameter, args.max_diameter) == (10, 15)
    assert args.yellow_ring_prob == 0.05

    icons_dir, bg_dir = _make_dummy_assets(tmp_path)
    colors = GEN.parse_ring_colors(GEN.DEFAULT_RING_COLORS)
    GEN.generate_dataset(icons_dir, bg_dir, tmp_path / "def", per_class=40, seed=1, ring_colors=colors)
    diams = {int(r["diameter_px"]) for r in _read_rows(tmp_path / "def")}
    assert min(diams) >= 10 and max(diams) <= 15 and len(diams) > 1

    GEN.generate_dataset(
        icons_dir, bg_dir, tmp_path / "fixed", per_class=20, seed=1, ring_colors=colors,
        min_diameter=12, max_diameter=12,
    )
    assert {int(r["diameter_px"]) for r in _read_rows(tmp_path / "fixed")} == {12}
    widths = [float(r["ring_width_px"]) for r in _read_rows(tmp_path / "def")]
    assert min(widths) >= GEN.RING_WIDTH_MIN and max(widths) <= GEN.RING_WIDTH_MAX


def test_main_cli_passes_diameter_and_yellow_args(tmp_path: Path) -> None:
    icons_dir, bg_dir = _make_dummy_assets(tmp_path)
    out = tmp_path / "cli"
    rc = GEN.main([
        "--icons-dir", str(icons_dir), "--backgrounds-dir", str(bg_dir), "--out-dir", str(out),
        "--per-class", "10", "--seed", "3", "--min-diameter", "11", "--max-diameter", "13",
        "--yellow-ring-prob", "1.0",
    ])
    assert rc == 0
    rows = _read_rows(out)
    assert {int(r["diameter_px"]) for r in rows} <= {11, 12, 13}
    assert {r["ring_color"] for r in rows} == {"yellow"}


def test_yellow_ring_probability_and_pixels(tmp_path: Path) -> None:
    icons_dir, bg_dir = _make_dummy_assets(tmp_path)
    colors = GEN.parse_ring_colors(GEN.DEFAULT_RING_COLORS)
    GEN.generate_dataset(icons_dir, bg_dir, tmp_path / "none", per_class=60, seed=5,
                         ring_colors=colors, yellow_ring_prob=0.0)
    assert "yellow" not in {r["ring_color"] for r in _read_rows(tmp_path / "none")}

    GEN.generate_dataset(icons_dir, bg_dir, tmp_path / "some", per_class=200, seed=5,
                         ring_colors=colors, yellow_ring_prob=0.05)
    rows = _read_rows(tmp_path / "some")
    frac = sum(r["ring_color"] == "yellow" for r in rows) / len(rows)
    assert 0.01 < frac < 0.12

    # The yellow sprite really carries RGB (245,225,55) on its ring.
    icon = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    ImageDraw.Draw(icon).ellipse((2, 2, 62, 62), fill=(40, 40, 200, 255))
    sprite = np.asarray(GEN.render_ringed_icon(icon, 14, GEN.YELLOW_RING_RGB, 1.8))
    mid = sprite.shape[0] // 2
    ring_px = sprite[mid, 1]  # leftmost column near the ring
    assert ring_px[3] > 100 and ring_px[0] > 200 and ring_px[1] > 180 and ring_px[2] < 120


def test_place_overlap_center_stays_inside_patch() -> None:
    lo, hi = GEN.OVERLAP_CENTER_MARGIN, GEN.PATCH_SIZE - GEN.OVERLAP_CENTER_MARGIN
    rng = np.random.default_rng(0)
    redraw_seen = False
    for _ in range(500):
        ocx, ocy, redraws = GEN.place_overlap_center(rng, 18.0, 18.0, 15.0)
        assert lo <= ocx <= hi and lo <= ocy <= hi
        assert 0 <= redraws <= GEN.OVERLAP_MAX_REDRAWS
        redraw_seen = redraw_seen or redraws > 0
    assert redraw_seen  # off-patch first draws do happen near the edge and get re-drawn

    # Impossible distance -> clamped fallback, flagged with the max redraw count.
    ocx, ocy, redraws = GEN.place_overlap_center(rng, 16.0, 16.0, 200.0)
    assert redraws == GEN.OVERLAP_MAX_REDRAWS
    assert lo <= ocx <= hi and lo <= ocy <= hi


def test_main_visible_ratio_values(tmp_path: Path) -> None:
    icon = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    ImageDraw.Draw(icon).ellipse((0, 0, 63, 63), fill=(200, 60, 60, 255))
    face = GEN.render_ringed_icon(icon, 12, (62, 212, 148), 1.4, face_only=True)
    other = GEN.render_ringed_icon(icon, 12, (235, 75, 75), 1.4)

    full = GEN.compute_main_visible_ratio(face, 16.0, 16.0, other, 16.0, 16.0, "other_front")
    assert full < 0.05  # fully covered
    apart = GEN.compute_main_visible_ratio(face, 16.0, 16.0, other, 30.0, 16.0, "other_front")
    assert apart == 1.0
    front = GEN.compute_main_visible_ratio(face, 16.0, 16.0, other, 16.0, 16.0, "main_front")
    assert front == 1.0
    assert GEN.compute_main_visible_ratio(face, 16.0, 16.0, None, 0.0, 0.0, "none") == 1.0
    half = GEN.compute_main_visible_ratio(face, 16.0, 16.0, other, 22.0, 16.0, "other_front")
    assert 0.2 < half < 0.9


def test_generated_csv_visible_ratio_and_overlap_center(tmp_path: Path, monkeypatch) -> None:
    icons_dir, bg_dir = _make_dummy_assets(tmp_path)
    colors = GEN.parse_ring_colors(GEN.DEFAULT_RING_COLORS)
    monkeypatch.setattr(GEN, "PROB_OVERLAP", 1.0)
    GEN.generate_dataset(icons_dir, bg_dir, tmp_path / "ov", per_class=60, seed=9, ring_colors=colors)
    rows = _read_rows(tmp_path / "ov")
    assert len(rows) == 180
    lo, hi = GEN.OVERLAP_CENTER_MARGIN, GEN.PATCH_SIZE - GEN.OVERLAP_CENTER_MARGIN
    low_vis = 0
    for r in rows:
        assert lo <= float(r["other_cx"]) <= hi and lo <= float(r["other_cy"]) <= hi
        vis = float(r["main_visible_ratio"])
        assert 0.0 <= vis <= 1.0
        if r["overlap_order"] == "main_front":
            assert vis == 1.0
        low_vis += vis < GEN.MIN_VISIBLE_RATIO_FOR_TRAINING
    assert any(float(r["main_visible_ratio"]) < 1.0 for r in rows if r["overlap_order"] == "other_front")
    manifest = __import__("json").loads((tmp_path / "ov" / "manifest.json").read_text("utf-8"))
    assert manifest["params"]["overlap_max_redraws"] == 16
    assert low_vis >= 0


def test_forbidden_backgrounds_rejected_and_manifest_proof(tmp_path: Path) -> None:
    import json
    import pytest

    icons_dir, bg_dir = _make_dummy_assets(tmp_path)
    colors = GEN.parse_ring_colors(GEN.DEFAULT_RING_COLORS)

    out = tmp_path / "clean"
    result = GEN.generate_dataset(icons_dir, bg_dir, out, per_class=10, seed=2, ring_colors=colors)
    manifest = json.loads((out / "manifest.json").read_text("utf-8"))
    assert manifest["forbidden_found"] == []
    assert set(manifest["forbidden_tokens"]) >= {"ascent", "summit"}
    assert sum(b["samples"] for b in manifest["backgrounds"]) == 30
    assert all(len(b["sha256"]) == 64 for b in manifest["backgrounds"])
    assert {r["background"] for r in _read_rows(out)} <= {b["name"] for b in manifest["backgrounds"]}
    assert result["manifest_path"] == out / "manifest.json"

    for bad in ("ascent.png", "754743_2_Summit.png", "754742_1_Lotus.png"):
        Image.new("RGB", (64, 64), (10, 10, 10)).save(bg_dir / bad)
        with pytest.raises(GEN.DatasetGenerationError, match="Forbidden"):
            GEN.generate_dataset(icons_dir, bg_dir, tmp_path / "bad", per_class=2, seed=2, ring_colors=colors)
        (bg_dir / bad).unlink()
    assert GEN.find_forbidden_backgrounds(["haven_uv.png", "Summit_uv.png"], GEN.DEFAULT_FORBIDDEN_BG_TOKENS) == ["Summit_uv.png"]
