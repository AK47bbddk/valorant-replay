"""Offline unit tests for Stage 3b-3 icon classifier fusion integration (default OFF)."""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np
import pytest
import yaml

from tests.test_accuracy_stage2 import _draw_minimap_icon, _make_textured_icon
from tests.test_accuracy_stage2b import _fake_yolo_session_multi
from tools import agents_eval as AE
from vreplay import agents as AG
from vreplay import icon_cls_onnx as IC
from vreplay import tactics as TT
from vreplay import track as TR

ROOT = Path(__file__).resolve().parents[1]


def _fake_cls_session(logits_fn):
    """Build a mock ONNX session returning logits_fn(batch) -> np.ndarray (N, 30)."""
    def _run(_out, feed):
        batch = next(iter(feed.values()))
        return [np.asarray(logits_fn(batch), dtype=np.float32)]

    return SimpleNamespace(
        get_inputs=lambda: [SimpleNamespace(name="input", shape=["batch", 3, 32, 32])],
        get_outputs=lambda: [SimpleNamespace(name="logits", shape=["batch", 30])],
        get_modelmeta=lambda: SimpleNamespace(custom_metadata_map={}),
        run=_run,
    )


def _meta_with_defaults() -> dict:
    classes = list(IC.DEFAULT_CLASSES)
    return {
        "classes": classes,
        "class_to_idx": {c: i for i, c in enumerate(classes)},
        "input_size": 32,
        "target_diam_px": 12.5,
        "temperature": 1.0,
        "normalization_in_model": True,
        "mean": list(IC.DEFAULT_MEAN),
        "std": list(IC.DEFAULT_STD),
    }


def test_default_yaml_stage3b_wiring_and_disabled():
    cfg = yaml.safe_load((ROOT / "config" / "default.yaml").read_text("utf-8"))
    am = TT._agent_match_params(cfg)
    assert am["icon_cls_enabled"] is True
    assert am["yolo_enabled"] is True
    assert am["keep_unidentified"] is True
    assert am["spike_guard"] is True
    expected_keys = (
        "icon_cls_enabled",
        "icon_cls_mode",
        "icon_cls_model_path",
        "icon_cls_weight",
        "icon_cls_temperature",
        "icon_cls_yolo_only",
        "icon_cls_min_yolo_conf",
        "icon_cls_min_tmpl",
        "icon_cls_min_prob",
    )
    for k in expected_keys:
        assert k in am
        assert k in AE.PARAM_KEYS


def test_icon_cls_fallback_equivalence_when_missing_or_disabled(tmp_path):
    H, W = 200, 200
    icon_frac = 0.08
    D = icon_frac * H
    img = np.full((H, W, 3), 45, dtype=np.uint8)
    icons = {"Jett": _make_textured_icon(0), "Sova": _make_textured_icon(1)}
    teams = {1: ["Jett"], 2: ["Sova"]}
    ct = {"warm": 1, "cool": 2}
    _draw_minimap_icon(img, 60, 60, D, icons["Jett"], (20, 30, 235))
    _draw_minimap_icon(img, 140, 140, D, icons["Sova"], (235, 200, 30))
    yolo_sess = _fake_yolo_session_multi((H, W), [(60, 60, D, D, 0.90), (140, 140, D, D, 0.90)])

    res_off = AG.match(
        img, icons, teams, ct, icon_frac=icon_frac, thr=0.58, margin=0.06,
        face_search=False, yolo_enabled=True, yolo_mode="yolo_only", yolo_conf=0.15,
        yolo_session=yolo_sess, icon_cls_enabled=False,
    )
    missing_onnx = tmp_path / "does_not_exist.onnx"
    with pytest.warns(RuntimeWarning):
        res_missing = AG.match(
            img, icons, teams, ct, icon_frac=icon_frac, thr=0.58, margin=0.06,
            face_search=False, yolo_enabled=True, yolo_mode="yolo_only", yolo_conf=0.15,
            yolo_session=yolo_sess, icon_cls_enabled=True, icon_cls_model_path=missing_onnx,
        )
    assert res_missing == res_off
    assert all("tmpl_score" not in e and "cls_prob" not in e for e in res_missing)


def test_extract_crops_rgb_range_scale_and_edge_padding():
    img = np.zeros((100, 120, 3), dtype=np.uint8)
    img[:, :, 2] = 200  # pure red in BGR -> channel 0 in RGB
    batch_native = IC.extract_crops(img, [(0, 0), (119, 99)], D=12.5, normalization_in_model=True)
    assert batch_native.shape == (2, 3, 32, 32)
    assert batch_native.dtype == np.float32
    assert np.isclose(batch_native[0, 0].mean(), 200.0 / 255.0, atol=1e-4)
    assert np.isclose(batch_native[0, 2].mean(), 0.0, atol=1e-4)

    batch_scaled = IC.extract_crops(img, [(60, 50)], D=25.0, normalization_in_model=False)
    assert batch_scaled.shape == (1, 3, 32, 32)
    # normalized channel 0 = ((200/255) - 0.45) / 0.20
    expected_c0 = ((200.0 / 255.0) - IC.DEFAULT_MEAN[0]) / IC.DEFAULT_STD[0]
    assert np.isclose(batch_scaled[0, 0].mean(), expected_c0, atol=1e-3)


def test_masked_softmax_norm_and_unknown_agent_fallback():
    meta = _meta_with_defaults()
    c2i = meta["class_to_idx"]
    logits = np.zeros(30, dtype=np.float32)
    logits[c2i["kayo"]] = 4.0
    logits[c2i["jett"]] = 1.0

    probs = IC.masked_softmax(logits, c2i, ["KAY/O", "Jett"], temperature=1.0)
    assert probs is not None
    assert set(probs.keys()) == {"KAY/O", "Jett"}
    assert probs["KAY/O"] > 0.90
    assert np.isclose(sum(probs.values()), 1.0)

    # Unknown 31st agent triggers None so caller falls back safely to CCOEFF
    assert IC.masked_softmax(logits, c2i, ["Jett", "FutureAgent31"], temperature=1.0) is None


def test_fusion_corrects_ccoeff_inverted_swap():
    H, W = 200, 200
    icon_frac = 0.08  # D = 16px
    D = icon_frac * H
    img = np.full((H, W, 3), 45, dtype=np.uint8)
    icons = {
        "Fade": _make_textured_icon(0),
        "Neon": _make_textured_icon(1),
        "Omen": _make_textured_icon(2),
    }
    teams = {1: ["Fade", "Neon"], 2: ["Omen"]}
    ct = {"warm": 1, "cool": 2}
    # Draw Neon's face at (70, 70) so CCOEFF prefers Neon, while true GT is Fade
    _draw_minimap_icon(img, 70, 70, D, icons["Neon"], (20, 30, 235))
    yolo_sess = _fake_yolo_session_multi((H, W), [(70, 70, D, D, 0.85)])

    res_off = AG.match(
        img, icons, teams, ct, icon_frac=icon_frac, thr=0.50, margin=0.06,
        face_search=False, yolo_enabled=True, yolo_mode="yolo_only", yolo_conf=0.15,
        yolo_session=yolo_sess, icon_cls_enabled=False,
    )
    assert len(res_off) == 1
    assert res_off[0]["agent"] == "Neon"

    meta = _meta_with_defaults()
    c2i = meta["class_to_idx"]

    def _logits_prefer_fade(batch):
        out = np.full((len(batch), 30), -4.0, dtype=np.float32)
        out[:, c2i["fade"]] = 6.0
        out[:, c2i["neon"]] = -4.0
        return out

    cls_sess = _fake_cls_session(_logits_prefer_fade)
    res_on = AG.match(
        img, icons, teams, ct, icon_frac=icon_frac, thr=0.50, margin=0.06,
        face_search=False, yolo_enabled=True, yolo_mode="yolo_only", yolo_conf=0.15,
        yolo_session=yolo_sess, icon_cls_enabled=True, icon_cls_mode="fusion",
        icon_cls_session=(cls_sess, meta), icon_cls_weight=0.60,
        icon_cls_min_tmpl=0.0,
    )
    assert len(res_on) == 1
    assert res_on[0]["agent"] == "Fade"
    assert res_on[0]["cls_prob"] > 0.99
    assert "tmpl_score" in res_on[0]


def test_lower_bound_gates_min_tmpl_and_min_prob():
    H, W = 200, 200
    icon_frac = 0.08
    D = icon_frac * H
    img = np.full((H, W, 3), 45, dtype=np.uint8)
    icons = {"Fade": _make_textured_icon(0), "Omen": _make_textured_icon(2)}
    teams = {1: ["Fade"], 2: ["Omen"]}
    ct = {"warm": 1, "cool": 2}
    # Draw low-similarity grey-ish face with a red rim so S_tmpl is ~0.05..0.12 (not filled)
    noise_face = cv2.addWeighted(_make_textured_icon(1), 0.25, np.full((64, 64, 3), 90, dtype=np.uint8), 0.75, 0)
    _draw_minimap_icon(img, 80, 80, D, noise_face, (20, 30, 235))
    yolo_sess = _fake_yolo_session_multi((H, W), [(80, 80, D, D, 0.85)])

    meta = _meta_with_defaults()
    c2i = meta["class_to_idx"]

    def _logits_fade(batch):
        out = np.full((len(batch), 30), -5.0, dtype=np.float32)
        out[:, c2i["fade"]] = 6.0
        return out

    cls_sess = _fake_cls_session(_logits_fade)
    # Without min_tmpl gate (None), high softmax w=0.70 promotes it above thr=0.55
    res_nogate = AG.match(
        img, icons, teams, ct, icon_frac=icon_frac, thr=0.55, margin=0.06,
        min_face_std=1.0, face_search=False, yolo_enabled=True, yolo_mode="yolo_only",
        yolo_conf=0.15, yolo_session=yolo_sess,
        icon_cls_enabled=True, icon_cls_session=(cls_sess, meta), icon_cls_weight=0.70,
        icon_cls_min_tmpl=None,
    )
    assert len(res_nogate) == 1
    tmpl_sc = res_nogate[0]["tmpl_score"]
    assert tmpl_sc < 0.55

    # With min_tmpl > tmpl_sc, S_tmpl prevents promotion above thr=0.55
    res_gated_tmpl = AG.match(
        img, icons, teams, ct, icon_frac=icon_frac, thr=0.55, margin=0.06,
        min_face_std=1.0, face_search=False, yolo_enabled=True, yolo_mode="yolo_only",
        yolo_conf=0.15, yolo_session=yolo_sess,
        icon_cls_enabled=True, icon_cls_session=(cls_sess, meta), icon_cls_weight=0.70,
        icon_cls_min_tmpl=tmpl_sc + 0.05,
    )
    assert res_gated_tmpl == []

    # Now draw a medium-template icon (blended Fade + Sova) so S_tmpl < 0.55 and test icon_cls_min_prob gate
    img2 = np.full((H, W, 3), 45, dtype=np.uint8)
    sova_icon = _make_textured_icon(1)
    blend_fade = cv2.addWeighted(icons["Fade"], 0.45, sova_icon, 0.55, 0)
    _draw_minimap_icon(img2, 80, 80, D, blend_fade, (20, 30, 235))
    teams2 = {1: ["Fade", "Omen"], 2: ["Sova"]}
    icons2 = {"Fade": icons["Fade"], "Omen": icons["Omen"], "Sova": sova_icon}
    yolo_sess2 = _fake_yolo_session_multi((H, W), [(80, 80, D, D, 0.85)])

    def _logits_uncertain(batch):
        out = np.full((len(batch), 30), -5.0, dtype=np.float32)
        out[:, c2i["fade"]] = 0.8
        out[:, c2i["omen"]] = 0.0  # Fade prob ~0.69 (< 0.80)
        return out

    cls_unc = _fake_cls_session(_logits_uncertain)
    res_unblocked_prob = AG.match(
        img2, icons2, teams2, ct, icon_frac=icon_frac, thr=0.62, margin=0.0,
        min_face_std=1.0, face_search=False, yolo_enabled=True, yolo_mode="yolo_only",
        yolo_conf=0.15, yolo_session=yolo_sess2,
        icon_cls_enabled=True, icon_cls_session=(cls_unc, meta), icon_cls_weight=0.70,
        icon_cls_min_tmpl=0.0, icon_cls_min_prob=None,
    )
    assert len(res_unblocked_prob) == 1
    assert res_unblocked_prob[0]["agent"] == "Fade"
    assert res_unblocked_prob[0]["tmpl_score"] < 0.62
    assert 0.65 < res_unblocked_prob[0]["cls_prob"] < 0.75
    assert res_unblocked_prob[0]["score"] >= 0.62

    res_gated_prob = AG.match(
        img2, icons2, teams2, ct, icon_frac=icon_frac, thr=0.62, margin=0.0,
        min_face_std=1.0, face_search=False, yolo_enabled=True, yolo_mode="yolo_only",
        yolo_conf=0.15, yolo_session=yolo_sess2,
        icon_cls_enabled=True, icon_cls_session=(cls_unc, meta), icon_cls_weight=0.70,
        icon_cls_min_tmpl=0.0, icon_cls_min_prob=0.80,
    )
    assert res_gated_prob == []


def test_guards_reference_tmpl_score_not_fused_score():
    H, W = 200, 200
    icon_frac = 0.08
    D = icon_frac * H
    icons = {"Fade": _make_textured_icon(0), "Omen": _make_textured_icon(2)}
    teams = {1: ["Fade"], 2: ["Omen"]}
    ct = {"warm": 1, "cool": 2}
    meta = _meta_with_defaults()
    c2i = meta["class_to_idx"]

    def _logits_fade(batch):
        out = np.full((len(batch), 30), -5.0, dtype=np.float32)
        out[:, c2i["fade"]] = 8.0
        return out

    cls_sess = _fake_cls_session(_logits_fade)

    # 1) filter_static / filter_neg / yolo_abilities must read tmpl_score (0.40), not fused score (0.85)
    det_high_cls = [{"agent": "Fade", "team": 1, "x": 0.4, "y": 0.4, "score": 0.85, "tmpl_score": 0.40, "cls_prob": 0.99}]
    bg = np.full((H, W, 3), 45, dtype=np.uint8)
    _draw_minimap_icon(bg, 80, 80, D, icons["Fade"], (20, 30, 235))
    img_static = bg.copy()
    kept_st, lost_st = AG.filter_static(
        img_static, bg, det_high_cls, icons, D, static_diff=0.05, static_max_score=0.66,
    )
    assert len(kept_st) == 0 and len(lost_st) == 1

    neg_icons = {"trap": icons["Fade"]}
    kept_neg, lost_neg = AG.filter_neg(img_static, det_high_cls, neg_icons, D, neg_diff=0.10)
    assert len(kept_neg) == 0 and len(lost_neg) == 1

    # 2) yolo_abilities exclusion inside match() must read tmpl_score (< yolo_ability_max_score)
    img_ab = np.full((H, W, 3), 45, dtype=np.uint8)
    dim_fade = cv2.addWeighted(icons["Fade"], 0.40, np.full_like(icons["Fade"], 80), 0.60, 0)
    _draw_minimap_icon(img_ab, 80, 80, D, dim_fade, (20, 30, 235))
    yolo_ab = _fake_yolo_session_multi(
        (H, W),
        agents_px=[],
        abilities_px=[(80, 80, D, D, 0.90)],
    )
    res_ab = AG.match(
        img_ab, icons, teams, ct, icon_frac=icon_frac, thr=0.55, margin=0.06,
        min_face_std=1.0, face_search=False, yolo_enabled=True, yolo_mode="union",
        yolo_conf=0.15, yolo_ability_conf=0.50, yolo_ability_dist=0.85, yolo_ability_max_score=0.75,
        yolo_session=yolo_ab, icon_cls_enabled=True, icon_cls_yolo_only=False,
        icon_cls_session=(cls_sess, meta), icon_cls_weight=0.70, icon_cls_min_tmpl=0.0,
    )
    assert res_ab == []

    # 3) spike_guard excludes spike even with high cls_prob
    img_sp = np.full((H, W, 3), 45, dtype=np.uint8)
    gold = np.zeros((64, 64, 3), dtype=np.uint8)
    gold[:, :] = (10, 210, 230)
    _draw_minimap_icon(img_sp, 80, 80, D, gold, (45, 45, 45))
    yolo_sp = _fake_yolo_session_multi((H, W), agents_px=[(80, 80, D, D, 0.90)])
    res_sp = AG.match(
        img_sp, icons, teams, ct, icon_frac=icon_frac, thr=0.30, margin=0.0,
        min_face_std=1.0, face_search=False, yolo_enabled=True, yolo_mode="yolo_only",
        yolo_conf=0.15, spike_guard=True, yolo_session=yolo_sp,
        icon_cls_enabled=True, icon_cls_session=(cls_sess, meta), icon_cls_weight=0.70,
        icon_cls_min_tmpl=0.0,
    )
    assert res_sp == []


    # 4) over_cap must read S_tmpl (not fused score) so high cls_prob cannot bypass alive cap
    img_cap = np.full((H, W, 3), 45, dtype=np.uint8)
    dim_fade_cap = cv2.addWeighted(icons["Fade"], 0.35, np.full_like(icons["Fade"], 85), 0.65, 0)
    _draw_minimap_icon(img_cap, 80, 80, D, dim_fade_cap, (20, 30, 235))
    yolo_cap = _fake_yolo_session_multi((H, W), agents_px=[(80, 80, D, D, 0.90)])
    # With alive={1: 0}, cap_over=0.98 > S_tmpl -> must NOT bypass cap even when cls_prob ~1.0
    res_cap = AG.match(
        img_cap, icons, teams, ct, icon_frac=icon_frac, thr=0.50, margin=0.06,
        min_face_std=1.0, face_search=False, alive={1: 0, 2: 1}, cap_over=0.98,
        yolo_enabled=True, yolo_mode="yolo_only", yolo_conf=0.15, yolo_session=yolo_cap,
        icon_cls_enabled=True, icon_cls_session=(cls_sess, meta), icon_cls_weight=0.70,
        icon_cls_min_tmpl=0.0,
    )
    assert res_cap == []


def test_keep_unidentified_face_candidates_uses_match10_fusion_and_flows_to_roster_snap():
    H, W = 200, 200
    icon_frac = 0.08
    D = icon_frac * H
    img = np.full((H, W, 3), 45, dtype=np.uint8)
    icons = {
        "Jett": _make_textured_icon(0),
        "Omen": _make_textured_icon(2),
        "Sova": _make_textured_icon(1),
    }
    teams = {1: ["Jett", "Omen"], 2: ["Sova"]}
    ct = {"warm": 1, "cool": 2}
    # Dim Omen so it drops below thr=0.75 and becomes id=None with keep_unidentified=True
    dim_omen = cv2.addWeighted(icons["Omen"], 0.30, np.full_like(icons["Omen"], 70), 0.70, 0)
    _draw_minimap_icon(img, 100, 100, D, dim_omen, (20, 30, 235))
    yolo_sess = _fake_yolo_session_multi((H, W), [(100, 100, D, D, 0.75)])

    meta = _meta_with_defaults()
    c2i = meta["class_to_idx"]

    def _logits_omen(batch):
        out = np.full((len(batch), 30), -5.0, dtype=np.float32)
        out[:, c2i["omen"]] = 5.0
        out[:, c2i["sova"]] = -4.0
        out[:, c2i["jett"]] = -4.0
        return out

    cls_sess = _fake_cls_session(_logits_omen)
    found = AG.match(
        img, icons, teams, ct, icon_frac=icon_frac, thr=0.80, margin=0.06,
        min_face_std=1.0, face_search=False, yolo_enabled=True, yolo_mode="yolo_only",
        yolo_conf=0.15, keep_unidentified=True, yolo_unid_conf=0.25,
        yolo_session=yolo_sess, icon_cls_enabled=True, icon_cls_session=(cls_sess, meta),
        icon_cls_weight=0.50, icon_cls_min_tmpl=0.0,
    )
    assert len(found) == 1
    u = found[0]
    assert u["agent"] is None and u["tier"] == "unidentified"
    fcs = {(fc["team"], fc["agent"]): fc for fc in u["face_candidates"]}
    # Sova is in Team 2 (opposite team), so match-10 softmax keeps Sova's cls_prob tiny (not 1.0!)
    assert fcs[(1, "Omen")]["cls_prob"] > 0.99
    assert fcs[(2, "Sova")]["cls_prob"] < 0.01
    assert fcs[(1, "Omen")]["score"] > fcs[(2, "Sova")]["score"]

    # Feed into TR.build(..., roster_snap=True)
    frames = [
        (0.0, [{"agent": "Omen", "team": 1, "x": 0.48, "y": 0.48, "score": 0.85}]),
        (1.0, found),
    ]
    trk = TR.build(
        frames, 0.0, 2.0, scale=0.8, every=1.0,
        roster=teams, color_team=ct, roster_snap=True, snap_min_face=0.40,
    )
    assert (1, "Omen") in trk
    assert any(abs(p[0] - 1.0) < 1e-6 for p in trk[(1, "Omen")])


def test_face_warm_by_half_disables_icon_cls(monkeypatch):
    seen_flags = []

    def _fake_match(*args, **kwargs):
        seen_flags.append(kwargs.get("icon_cls_enabled"))
        return [{"agent": "Jett", "team": 1, "score": 0.80}]

    monkeypatch.setattr(AG, "match", _fake_match)
    cfg = yaml.safe_load((ROOT / "config" / "default.yaml").read_text("utf-8"))
    cfg["tactics"]["agent_match"]["icon_cls_enabled"] = True
    img = np.zeros((64, 64, 3), dtype=np.uint8)
    keep = {(1, "a"): [(0.0, 5.0, img)]}
    TT._face_warm_by_half(cfg, keep, {}, {1: ["Jett"], 2: ["Sova"]}, {"Jett": img, "Sova": img}, 0.058)
    assert seen_flags and all(flag is False for flag in seen_flags)


def test_agent_positions_and_tracks_propagate_icon_cls_enabled(monkeypatch):
    seen_pos = []
    seen_trk = []

    def _fake_match(*args, **kwargs):
        return [{
            "agent": "Jett", "team": 1, "x": 0.5, "y": 0.5,
            "score": 0.80, "ring": 0.8, "color": "warm", "rim": "warm",
        }]

    monkeypatch.setattr(TT, "is_valid_minimap_frame", lambda _mm, _m=None: True)
    monkeypatch.setattr(AG, "drop_dead", lambda found, *_a, **_kw: found)
    monkeypatch.setattr(TR, "build", lambda *_a, **_kw: {})

    cfg = yaml.safe_load((ROOT / "config" / "default.yaml").read_text("utf-8"))
    cfg["tactics"]["agent_match"]["icon_cls_enabled"] = True
    cfg["tactics"]["agent_match"]["icon_cls_weight"] = 0.30
    cfg["tactics"]["agent_match"]["icon_cls_min_prob"] = 0.65
    cfg["tactics"]["agent_temporal"]["enabled"] = False
    img = np.zeros((64, 64, 3), dtype=np.uint8)
    bg = np.zeros((64, 64, 3), dtype=np.uint8)
    mask = np.full((64, 64), 255, dtype=np.uint8)
    icons = {"Jett": img, "Sova": img}
    teams = {1: ["Jett"], 2: ["Sova"]}
    placed = [
        {"name": "Spawn", "super": "Attacker", "x": 0.2, "y": 0.2},
        {"name": "Spawn", "super": "Defender", "x": 0.8, "y": 0.8},
        {"name": "A", "super": "A Site", "x": 0.5, "y": 0.5},
    ]
    round_tac = {1: {"start": 0.0, "end": 10.0, "side1": "attack"}}

    def _rec_pos(*args, **kwargs):
        seen_pos.append((kwargs.get("icon_cls_enabled"), kwargs.get("icon_cls_weight"), kwargs.get("icon_cls_min_prob")))
        return _fake_match(*args, **kwargs)

    monkeypatch.setattr(AG, "match", _rec_pos)
    TT._agent_positions(
        cfg, {}, {(1, "1:20"): [(0.0, 2.0, img)]}, teams, {"warm": 1, "cool": 2},
        mask, None, placed, 1.0, 1.0, bg, None, round_tac, None, icons=icons, icon_frac=0.058,
    )
    assert seen_pos == [(True, 0.30, 0.65)]

    def _rec_trk(*args, **kwargs):
        seen_trk.append((kwargs.get("icon_cls_enabled"), kwargs.get("icon_cls_weight"), kwargs.get("icon_cls_min_prob")))
        return _fake_match(*args, **kwargs)

    monkeypatch.setattr(AG, "match", _rec_trk)
    TT._agent_tracks(
        cfg, {(1, 0): (0.0, 2.0, img)}, {}, teams, {"warm": 1, "cool": 2},
        mask, None, placed, 1.0, bg, round_tac, None, icons=icons, icon_frac=0.058, threads=1,
    )
    assert seen_trk == [(True, 0.30, 0.65)]


def test_prior_bonus_preserved_in_bg_ok_and_over_cap_when_off():
    H, W = 200, 200
    icon_frac = 0.08
    D = icon_frac * H
    icons = {"Fade": _make_textured_icon(0), "Omen": _make_textured_icon(2)}
    teams = {1: ["Fade"], 2: ["Omen"]}
    ct = {"warm": 1, "cool": 2}
    # Create an icon whose S_tmpl is just below cap_over (say ~0.50..0.60), so prior_bonus=0.25 lifts S above cap_over
    img = np.full((H, W, 3), 45, dtype=np.uint8)
    blend = cv2.addWeighted(icons["Fade"], 0.55, _make_textured_icon(1), 0.45, 0)
    _draw_minimap_icon(img, 80, 80, D, blend, (20, 30, 235))
    yolo_sess = _fake_yolo_session_multi((H, W), agents_px=[(80, 80, D, D, 0.90)])

    res_no_prior = AG.match(
        img, icons, teams, ct, icon_frac=icon_frac, thr=0.45, margin=0.0,
        min_face_std=1.0, face_search=False, alive={1: 0, 2: 1}, cap_over=0.72,
        yolo_enabled=True, yolo_mode="yolo_only", yolo_conf=0.15, yolo_session=yolo_sess,
        icon_cls_enabled=False,
    )
    assert res_no_prior == []

    prior = [{"agent": "Fade", "team": 1, "x": 0.4, "y": 0.4, "score": 0.85}]
    res_with_prior_off = AG.match(
        img, icons, teams, ct, icon_frac=icon_frac, thr=0.45, margin=0.0,
        min_face_std=1.0, face_search=False, alive={1: 0, 2: 1}, cap_over=0.72,
        prior=prior, prior_bonus=0.25, prior_move=0.10,
        yolo_enabled=True, yolo_mode="yolo_only", yolo_conf=0.15, yolo_session=yolo_sess,
        icon_cls_enabled=False,
    )
    assert len(res_with_prior_off) == 1
    assert res_with_prior_off[0]["over_cap"] is True
    assert res_with_prior_off[0]["prior"] is True

    # With bg_mode="flag" and same bg (static_diff=None to isolate bg_ok), prior_bonus=0.25 lifts S above thr+0.04 when OFF
    res_bg_no_prior = AG.match(
        img, icons, teams, ct, icon_frac=icon_frac, thr=0.70, margin=0.0,
        min_face_std=1.0, gray_face_std=1.0, face_search=False,
        bg_mode="flag", background=img, static_diff=None,
        yolo_enabled=True, yolo_mode="yolo_only", yolo_conf=0.15, yolo_session=yolo_sess,
        icon_cls_enabled=False,
    )
    assert res_bg_no_prior == []

    res_bg_with_prior_off = AG.match(
        img, icons, teams, ct, icon_frac=icon_frac, thr=0.70, margin=0.0,
        min_face_std=1.0, gray_face_std=1.0, face_search=False,
        bg_mode="flag", background=img, static_diff=None,
        prior=prior, prior_bonus=0.25, prior_move=0.10,
        yolo_enabled=True, yolo_mode="yolo_only", yolo_conf=0.15, yolo_session=yolo_sess,
        icon_cls_enabled=False,
    )
    assert len(res_bg_with_prior_off) == 1
    assert res_bg_with_prior_off[0]["prior"] is True
