"""Offline unit tests for Stage 2 ONNX detector integration (default OFF)."""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np
import pytest
import yaml

from tools import agents_eval as AE
from tools import build_detections as BD
from vreplay import agents as AG
from vreplay import tactics as TT
from vreplay import yolo_onnx as YO

ROOT = Path(__file__).resolve().parents[1]


def _make_textured_icon(seed: int, size: int = 64) -> np.ndarray:
    rng = np.random.default_rng(seed)
    base = rng.integers(30, 225, size=(size, size, 3), dtype=np.uint8)
    # 明確な構造差を入れて CCOEFF_NORMED が 1 位と 2 位をはっきり分けられるようにする
    if seed % 3 == 0:
        cv2.circle(base, (size // 2, size // 2), size // 4, (240, 220, 40), -1)
        cv2.line(base, (8, 8), (size - 8, size - 8), (20, 40, 230), 4)
    elif seed % 3 == 1:
        cv2.rectangle(base, (12, 12), (size - 12, size - 12), (40, 230, 60), -1)
        cv2.circle(base, (size // 2, size // 2), size // 6, (20, 20, 20), -1)
    else:
        pts = np.array([[size // 2, 10], [size - 10, size - 12], [10, size - 12]], dtype=np.int32)
        cv2.fillPoly(base, [pts], (220, 50, 210))
        cv2.line(base, (10, size // 2), (size - 10, size // 2), (245, 245, 245), 3)
    return base


def _draw_minimap_icon(
    canvas: np.ndarray,
    cx: int,
    cy: int,
    D: float,
    icon_bgr: np.ndarray,
    rim_bgr: tuple[int, int, int],
) -> None:
    d = max(8, int(round(D)))
    resized = cv2.resize(icon_bgr, (d, d), interpolation=cv2.INTER_AREA)
    H, W = canvas.shape[:2]
    r_outer = int(round(0.58 * D))
    r_inner = int(round(0.40 * D))
    cv2.circle(canvas, (cx, cy), r_outer, rim_bgr, -1)
    x0, y0 = cx - d // 2, cy - d // 2
    yy, xx = np.mgrid[:d, :d]
    inside = ((xx - (d - 1) / 2.0) ** 2 + (yy - (d - 1) / 2.0) ** 2) <= r_inner * r_inner
    for dy in range(d):
        py = y0 + dy
        if not (0 <= py < H):
            continue
        for dx in range(d):
            px = x0 + dx
            if not (0 <= px < W):
                continue
            if inside[dy, dx]:
                canvas[py, px] = resized[dy, dx]
    # 縁を再描画してくっきりさせる
    cv2.circle(canvas, (cx, cy), int(round(0.50 * D)), rim_bgr, max(2, int(round(0.10 * D))))


def _fake_yolo_session(img_shape: tuple[int, int], boxes_px: list[tuple[float, float, float, float, float]], imgsz: int = 320):
    H, W = img_shape[:2]
    _, ratio, (px, py) = YO.letterbox(np.zeros((H, W, 3), dtype=np.uint8), new_shape=imgsz)
    rows = []
    for cx, cy, bw, bh, conf in boxes_px:
        rows.append([cx * ratio + px, cy * ratio + py, bw * ratio, bh * ratio, conf, 0.01, 0.01])
    raw = np.array([rows], dtype=np.float32) if rows else np.zeros((1, 0, 7), dtype=np.float32)
    out = np.transpose(raw, (0, 2, 1))
    return SimpleNamespace(
        get_inputs=lambda: [SimpleNamespace(name="images", shape=[1, 3, imgsz, imgsz])],
        run=lambda _out, _feed: [out],
    )


def test_default_yaml_yolo_enabled():
    cfg = yaml.safe_load((ROOT / "config" / "default.yaml").read_text("utf-8"))
    am = TT._agent_match_params(cfg)
    assert am["yolo_enabled"] is True  # 2026-12-07 test_sealed判定合格で有効化
    assert am["yolo_mode"] == "yolo_only"
    assert am["yolo_conf"] == 0.25
    assert am["yolo_iou"] == 0.45
    assert am["yolo_merge_dist"] == 0.45
    assert am["yolo_model_path"] is None
    assert am["yolo_face_search"] is True
    assert am["yolo_trust_cand"] is False
    for k in (
        "yolo_enabled", "yolo_mode", "yolo_conf", "yolo_iou",
        "yolo_merge_dist", "yolo_model_path", "yolo_face_search", "yolo_trust_cand",
    ):
        assert k in AE.PARAM_KEYS


def test_yolo_rim_color_warm_cool_yellow_and_low_sat():
    H, W, D = 240, 240, 20.0
    img = np.full((H, W, 3), 50, dtype=np.uint8)
    # warm (BGR red), cool (BGR cyan), yellow (BGR yellow), low-sat warm (muted orange)
    _draw_minimap_icon(img, 50, 60, D, _make_textured_icon(0), (20, 30, 235))
    _draw_minimap_icon(img, 150, 60, D, _make_textured_icon(1), (220, 210, 30))
    _draw_minimap_icon(img, 50, 160, D, _make_textured_icon(2), (20, 235, 235))
    # low-saturation warm ring (S ≈ 38 in HSV, < WARM S=50, >= FACE_RING S=25)
    _draw_minimap_icon(img, 150, 160, D, _make_textured_icon(3), (120, 128, 142))

    assert AG._yolo_rim_color(img, 50, 60, D)[0] == "warm"
    assert AG._yolo_rim_color(img, 150, 60, D)[0] == "cool"
    assert AG._yolo_rim_color(img, 50, 160, D)[0] == "yellow"
    assert AG._yolo_rim_color(img, 150, 160, D)[0] == "warm"


def test_yolo_rim_color_fallback_when_no_ring_pixels():
    img = np.full((120, 120, 3), 120, dtype=np.uint8)
    assert AG._yolo_rim_color(img, 60, 60, 20.0, fallback_color="cool") == ("cool", 0.0)
    assert AG._yolo_rim_color(img, 60, 60, 20.0, fallback_color="warm") == ("warm", 0.0)
    assert AG._yolo_rim_color(img, 60, 60, 20.0, fallback_color="invalid") == ("warm", 0.0)


def test_yolo_mode_invalid_raises_value_error():
    H, W = 120, 120
    img = np.full((H, W, 3), 45, dtype=np.uint8)
    icons = {"Jett": _make_textured_icon(0)}
    teams = {1: ["Jett"], 2: []}
    ct = {"warm": 1, "cool": 2}
    for bad_mode in ("unoin", "yolo-only", " yolo_only "):
        with pytest.raises(ValueError, match="Unsupported yolo_mode"):
            AG.match(
                img, icons, teams, ct, icon_frac=0.1,
                yolo_enabled=True, yolo_mode=bad_mode,
            )


def test_merge_candidates_yolo_first_preserves_overlap_and_dedups_clear():
    D = 20.0
    yolo_cands = [
        {"color": "warm", "x": 0.48, "y": 0.50, "ring": 0.88, "px": (96, 100), "cand_source": "yolo"},
        {"color": "warm", "x": 0.54, "y": 0.50, "ring": 0.85, "px": (108, 100), "cand_source": "yolo"},
        {"color": "cool", "x": 0.20, "y": 0.20, "ring": 0.91, "px": (40, 40), "cand_source": "yolo"},
    ]
    tmpl_cands = [
        # 中間点 (102, 100): 両 YOLO 候補から 6px <= 0.45*20=9px → 除外されるべき
        {"color": "warm", "x": 0.51, "y": 0.50, "ring": 0.50, "px": (102, 100)},
        # clear 重複 (41, 40): 1px <= 9px → 除外（偽 crowded 防止）
        {"color": "cool", "x": 0.205, "y": 0.20, "ring": 0.60, "px": (41, 40)},
        # YOLO が取りこぼした孤立候補 (170, 170): > 9px → 保持されるべき
        {"color": "cool", "x": 0.85, "y": 0.85, "ring": 0.45, "px": (170, 170)},
    ]
    merged = AG._merge_candidates(tmpl_cands, yolo_cands, D, merge_dist=0.45)
    pxs = [c["px"] for c in merged]
    assert pxs == [(96, 100), (108, 100), (40, 40), (170, 170)]


def test_match_yolo_only_and_union_with_fake_session():
    H, W = 320, 320
    icon_frac = 0.0625  # D = 20px
    D = icon_frac * H
    img = np.full((H, W, 3), 45, dtype=np.uint8)
    icons = {
        "Jett": _make_textured_icon(0),
        "Sova": _make_textured_icon(1),
        "Omen": _make_textured_icon(2),
    }
    teams = {1: ["Jett"], 2: ["Sova", "Omen"]}
    ct = {"warm": 1, "cool": 2}

    # (90, 90) Jett (warm), (180, 120) Sova (cool), (230, 230) Omen (yellow spectated rim on team 2)
    _draw_minimap_icon(img, 90, 90, D, icons["Jett"], (20, 30, 235))
    _draw_minimap_icon(img, 180, 120, D, icons["Sova"], (220, 210, 30))
    _draw_minimap_icon(img, 230, 230, D, icons["Omen"], (20, 235, 235))

    # 1) yolo_only + face_search=False: Omen も yellow 縁判定経由で正しく Team 2 に割り当たる
    sess = _fake_yolo_session((H, W), [
        (90, 90, D, D, 0.90),
        (180, 120, D, D, 0.85),
        (230, 230, D, D, 0.80),
    ])
    res_only = AG.match(
        img, icons, teams, ct, icon_frac=icon_frac,
        thr=0.55, margin=0.05, face_search=True,
        yolo_enabled=True, yolo_mode="yolo_only", yolo_conf=0.25,
        yolo_face_search=False, yolo_session=sess,
    )
    got_only = {(r["team"], r["agent"]) for r in res_only}
    assert got_only == {(1, "Jett"), (2, "Sova"), (2, "Omen")}
    omen_det = [r for r in res_only if r["agent"] == "Omen"][0]
    assert omen_det["rim"] == "yellow"
    assert omen_det["color"] == "cool"

    # 2) union モード: YOLO が 1 体だけ返しても、テンプレートが見つけた Sova/Omen を拾える
    sess_partial = _fake_yolo_session((H, W), [(90, 90, D, D, 0.90)])
    res_union = AG.match(
        img, icons, teams, ct, icon_frac=icon_frac,
        thr=0.55, margin=0.05, face_search=False,
        yolo_enabled=True, yolo_mode="union", yolo_conf=0.25,
        yolo_merge_dist=0.45, yolo_session=sess_partial,
    )
    got_union = {(r["team"], r["agent"]) for r in res_union}
    assert (1, "Jett") in got_union and (2, "Sova") in got_union

    # 3) yolo_trust_cand=True: min_face_std が高い厳格設定でも flat 落ちしない
    res_drop_flat = AG.match(
        img, icons, teams, ct, icon_frac=icon_frac,
        thr=0.55, margin=0.05, min_face_std=999.0, face_search=False,
        yolo_enabled=True, yolo_mode="yolo_only", yolo_face_search=False,
        yolo_trust_cand=False, yolo_session=sess_partial,
    )
    assert res_drop_flat == []
    res_trust = AG.match(
        img, icons, teams, ct, icon_frac=icon_frac,
        thr=0.55, margin=0.05, min_face_std=999.0, face_search=False,
        yolo_enabled=True, yolo_mode="yolo_only", yolo_face_search=False,
        yolo_trust_cand=True, yolo_session=sess_partial,
    )
    assert {(r["team"], r["agent"]) for r in res_trust} == {(1, "Jett")}


def test_match_yolo_graceful_fallback_when_model_missing():
    H, W = 240, 240
    icon_frac = 0.08
    D = icon_frac * H
    img = np.full((H, W, 3), 45, dtype=np.uint8)
    icons = {"Jett": _make_textured_icon(0), "Sova": _make_textured_icon(1)}
    _draw_minimap_icon(img, 80, 80, D, icons["Jett"], (20, 30, 235))
    _draw_minimap_icon(img, 160, 160, D, icons["Sova"], (220, 210, 30))

    teams = {1: ["Jett"], 2: ["Sova"]}
    ct = {"warm": 1, "cool": 2}
    base = AG.match(img, icons, teams, ct, icon_frac=icon_frac, thr=0.55, yolo_enabled=False)
    with pytest.warns(RuntimeWarning, match="フォールバック"):
        fb = AG.match(
            img, icons, teams, ct, icon_frac=icon_frac, thr=0.55,
            yolo_enabled=True, yolo_model_path="/nonexistent/minimap_yolo_missing.onnx",
        )
    assert fb == base and len(fb) == 2


def test_build_detections_wires_yolo_config(monkeypatch):
    H, W = 240, 240
    icon_frac = 0.08
    D = icon_frac * H
    img = np.full((H, W, 3), 45, dtype=np.uint8)
    icons = {"Jett": _make_textured_icon(0), "Sova": _make_textured_icon(1)}
    _draw_minimap_icon(img, 80, 80, D, icons["Jett"], (20, 30, 235))
    _draw_minimap_icon(img, 160, 160, D, icons["Sova"], (220, 210, 30))

    sess = _fake_yolo_session((H, W), [(80, 80, D, D, 0.92), (160, 160, D, D, 0.89)])
    monkeypatch.setattr(YO, "load_session", lambda _p=None: sess)

    cfg = {
        "tactics": {
            "agent_match": {
                "thr": 0.55,
                "margin": 0.05,
                "face_search": False,
                "yolo_enabled": True,
                "yolo_mode": "yolo_only",
                "yolo_conf": 0.25,
                "yolo_face_search": False,
            },
            "track": {"death_grace": 1.0},
        }
    }
    res = BD.generate_detections(
        {1: [(0.0, img)]},
        {1: ["Jett"], 2: ["Sova"]},
        {"warm": 1, "cool": 2},
        icons,
        cfg,
        icon_frac=icon_frac,
    )
    assert len(res["frames"]) == 1
    found = res["frames"][0]["found"]
    assert {(f["team"], f["agent"]) for f in found} == {(1, "Jett"), (2, "Sova")}


def test_detect_smokes_nonempty_image():
    img = np.full((120, 120, 3), 80, dtype=np.uint8)
    mask = np.ones((120, 120), dtype=bool)
    res = AG.detect_smokes(img, icon_frac=0.06, mask=mask)
    assert isinstance(res, list)
