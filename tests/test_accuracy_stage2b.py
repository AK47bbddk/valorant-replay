"""Offline unit tests for Stage 2b blind-check improvements (default yolo_enabled=False)."""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np
import pytest
import yaml

from tests.test_accuracy_stage2 import _draw_minimap_icon, _make_textured_icon
from tools import agents_eval as AE
from vreplay import agents as AG
from vreplay import tactics as TT
from vreplay import track as TR
from vreplay import yolo_onnx as YO

ROOT = Path(__file__).resolve().parents[1]


def _fake_yolo_session_multi(
    img_shape: tuple[int, int],
    agents_px: list[tuple[float, float, float, float, float]],
    abilities_px: list[tuple[float, float, float, float, float]] | None = None,
    imgsz: int = 320,
):
    H, W = img_shape[:2]
    _, ratio, (px, py) = YO.letterbox(np.zeros((H, W, 3), dtype=np.uint8), new_shape=imgsz)
    rows = []
    for cx, cy, bw, bh, conf in agents_px:
        rows.append([cx * ratio + px, cy * ratio + py, bw * ratio, bh * ratio, conf, 0.01, 0.01])
    for cx, cy, bw, bh, conf in (abilities_px or []):
        rows.append([cx * ratio + px, cy * ratio + py, bw * ratio, bh * ratio, 0.01, 0.01, conf])
    raw = np.array([rows], dtype=np.float32) if rows else np.zeros((1, 0, 7), dtype=np.float32)
    out = np.transpose(raw, (0, 2, 1))
    return SimpleNamespace(
        get_inputs=lambda: [SimpleNamespace(name="images", shape=[1, 3, imgsz, imgsz])],
        run=lambda _out, _feed: [out],
    )


def test_default_yaml_stage2b_wiring_and_yolo_enabled():
    cfg = yaml.safe_load((ROOT / "config" / "default.yaml").read_text("utf-8"))
    am = TT._agent_match_params(cfg)
    assert am["yolo_enabled"] is True  # 2026-12-07 test_sealed判定合格で有効化
    expected = {
        "yolo_ability_conf": 0.50,
        "yolo_ability_dist": 0.85,
        "yolo_ability_max_score": 0.75,
        "spike_guard": False,
        "yolo_crowded_only": True,
        "yolo_rescue_conf": 0.55,
        "yolo_rescue_thr": 0.50,
        "yolo_rescue_margin": 0.06,
        "yolo_rescue_std": 12.0,
        "yolo_hi_margin_conf": 0.70,
        "yolo_hi_margin": 0.02,
        "yolo_hi_score": 0.68,
    }
    for k, val in expected.items():
        assert am[k] == val
        assert k in AE.PARAM_KEYS


def test_track_death_boundary_no_hold_at_exact_death_time():
    # B31 型: death=29.0, 最後の検出=28.0 -> t=29.0 に interp:hold を出さない
    # 加えて、t=29.0 ちょうどにしか検出が無い選手 (2, "Sova") でも unknown_reasons に 29.0 が入らないことを確認（L938）
    frames = [
        (100.0 + t, [{"agent": "Neon", "team": 1, "x": 0.20, "y": 0.40, "score": 0.80}])
        for t in range(25, 29)
    ]
    frames.append((129.0, [
        {"agent": "Neon", "team": 1, "x": 0.166, "y": 0.408, "score": 0.70},
        {"agent": "Sova", "team": 2, "x": 0.500, "y": 0.500, "score": 0.70},
    ]))
    unk = {}
    out = TR.build(
        frames, 100.0, 131.0, scale=0.8, every=1.0,
        deaths={(1, "Neon"): 129.0, (2, "Sova"): 129.0}, max_hold=2.0, unknown_reasons=unk,
    )
    ts = [p[0] for p in out[(1, "Neon")]]
    assert max(ts) == 28.0
    assert 29.0 not in ts
    assert (2, "Sova") not in out
    assert unk[(2, "Sova")][28.0] == "no_valid_chain"
    assert 29.0 not in unk[(2, "Sova")]


def test_yolo_ability_guard_drops_trap_and_protects_yolo_agent_and_high_score():
    H, W = 320, 320
    icon_frac = 0.0625  # D = 20px
    D = icon_frac * H
    img = np.full((H, W, 3), 45, dtype=np.uint8)
    icons = {
        "Chamber": _make_textured_icon(0),
        "Sova": _make_textured_icon(1),
        "Jett": _make_textured_icon(2),
    }
    teams = {1: ["Chamber", "Jett"], 2: ["Sova"]}
    ct = {"warm": 1, "cool": 2}

    # 1) (80, 80) Chamber: 少し混ぜてスコア 0.50〜0.74 に抑えたテンプレート由来アイコン、近くに ability_other のみ
    dim_chamber = cv2.addWeighted(icons["Chamber"], 0.65, np.full_like(icons["Chamber"], 100), 0.35, 0)
    cv2.line(dim_chamber, (12, 32), (52, 32), (40, 220, 220), 4)
    _draw_minimap_icon(img, 80, 80, D, dim_chamber, (20, 30, 235))
    # 2) (180, 120) Jett: 鮮明な本物アイコン（score >= 0.75）、近くに ability_other あり -> 高スコアで保護
    _draw_minimap_icon(img, 180, 120, D, icons["Jett"], (20, 30, 235))
    # 3) (240, 240) Sova: YOLO agent 検出あり＋近くに ability_other あり -> YOLO agent 近接で保護
    _draw_minimap_icon(img, 240, 240, D, icons["Sova"], (220, 210, 30))

    sess = _fake_yolo_session_multi(
        (H, W),
        agents_px=[(240, 240, D, D, 0.90)],  # Chamber と Jett には YOLO agent なし
        abilities_px=[
            (84, 82, D, D, 0.77),    # Chamber 近傍のトラップ
            (184, 120, D, D, 0.72),  # Jett 近傍の能力アイコン
            (244, 240, D, D, 0.75),  # Sova 近傍の能力アイコン
        ],
    )
    # まずガードなしでは 3 人とも検出され、Chamber のスコアが 0.75 未満であることを確認
    res_off = AG.match(
        img, icons, teams, ct, icon_frac=icon_frac, thr=0.50, margin=0.05,
        face_search=False, yolo_enabled=True, yolo_mode="union", yolo_conf=0.15,
        yolo_session=sess, yolo_ability_conf=None,
    )
    by_ag = {r["agent"]: r for r in res_off}
    assert set(by_ag) == {"Chamber", "Jett", "Sova"}
    assert by_ag["Chamber"]["score"] < 0.75

    # ガード有効時: Chamber（トラップ相当）だけが除外され、Jett・Sova は残る
    dbg: list = []
    res_on = AG.match(
        img, icons, teams, ct, icon_frac=icon_frac, thr=0.50, margin=0.05,
        face_search=False, yolo_enabled=True, yolo_mode="union", yolo_conf=0.15,
        yolo_session=sess, yolo_ability_conf=0.50, yolo_ability_dist=0.85,
        yolo_ability_max_score=0.75, debug=dbg,
    )
    assert {(r["team"], r["agent"]) for r in res_on} == {(1, "Jett"), (2, "Sova")}
    assert any(d["reason"] == "yolo_ability" and d["agent"] == "Chamber" for d in dbg)


def test_spike_guard_excludes_gold_spike_and_preserves_team_icons():
    H, W = 240, 240
    icon_frac = 0.08  # D = 19.2px
    D = icon_frac * H
    img = np.full((H, W, 3), 45, dtype=np.uint8)
    icons = {"Fade": _make_textured_icon(0), "Sova": _make_textured_icon(1)}
    _draw_minimap_icon(img, 70, 70, D, icons["Fade"], (20, 30, 235))
    # (170, 170) に金色（スパイク色）かつ Sova の顔構造を持つ疑似パッチ（チーム色リングなし）を描く
    sova_gold = np.clip(icons["Sova"].astype(np.float32) * 0.4, 0, 255).astype(np.uint8)
    sova_gold[:, :, 0] = np.clip(sova_gold[:, :, 0], 0, 35)
    sova_gold[:, :, 1] = np.clip(sova_gold[:, :, 1] + 150, 160, 235)
    sova_gold[:, :, 2] = np.clip(sova_gold[:, :, 2] + 160, 180, 250)
    _draw_minimap_icon(img, 170, 170, D, sova_gold, (45, 45, 45))

    assert AG._is_spike_icon(img, 170, 170, D) is True
    assert AG._is_spike_icon(img, 70, 70, D) is False

    sess = _fake_yolo_session_multi(
        (H, W),
        agents_px=[(70, 70, D, D, 0.90), (170, 170, D, D, 0.60)],
    )
    # spike_guard=False では (170, 170) の Sova も含め 2 件とも検出される
    res_off = AG.match(
        img, icons, {1: ["Fade", "Sova"], 2: []}, {"warm": 1, "cool": 2},
        icon_frac=icon_frac, thr=0.50, margin=0.0,
        face_search=False, yolo_enabled=True, yolo_mode="yolo_only",
        yolo_face_search=False, yolo_session=sess, spike_guard=False,
    )
    assert {(r["team"], r["agent"]) for r in res_off} == {(1, "Fade"), (1, "Sova")}

    # spike_guard=True ではスパイク相当の (170, 170) だけが落ち、Fade は残る
    dbg: list = []
    res_on = AG.match(
        img, icons, {1: ["Fade", "Sova"], 2: []}, {"warm": 1, "cool": 2},
        icon_frac=icon_frac, thr=0.50, margin=0.0,
        face_search=False, yolo_enabled=True, yolo_mode="yolo_only",
        yolo_face_search=False, yolo_session=sess, spike_guard=True, debug=dbg,
    )
    assert [(r["team"], r["agent"]) for r in res_on] == [(1, "Fade")]
    assert any(d["reason"] == "spike" and d["agent"] == "Sova" for d in dbg)


def test_yolo_crowded_only_avoids_false_crowded_from_weak_template_noise():
    H, W = 320, 320
    icon_frac = 0.0625  # D = 20px
    D = icon_frac * H
    img = np.full((H, W, 3), 45, dtype=np.uint8)
    base_ic = _make_textured_icon(0)
    # 僅差（score 差 ~ 0.04）の 2 人を作る
    similar_ic = np.clip(base_ic.astype(np.float32) * 0.92 + 10.0, 0, 255).astype(np.uint8)
    cv2.line(similar_ic, (8, 56), (56, 8), (220, 40, 40), 4)
    icons = {"Chamber": base_ic, "Sova": similar_ic}
    teams = {1: ["Chamber", "Sova"], 2: []}
    ct = {"warm": 1, "cool": 2}

    # (100, 100) に僅差の Chamber アイコンを置き、0.8D 隣 (116, 100) に弱い暖色雑音（ring ~ 0.22 < 0.45）を描く
    mixed = cv2.addWeighted(base_ic, 0.72, similar_ic, 0.28, 0)
    _draw_minimap_icon(img, 100, 100, D, mixed, (20, 30, 235))
    cv2.circle(img, (116, 100), int(round(0.42 * D)), (40, 50, 160), 1)

    sess = _fake_yolo_session_multi((H, W), agents_px=[(100, 100, D, D, 0.85)])
    # union の通常 crowded 判定 (False) では近傍弱雑音で crowded=True になり crowded_margin=0.15 で落ちる
    dbg_strict: list = []
    res_strict = AG.match(
        img, icons, teams, ct, icon_frac=icon_frac, thr=0.55,
        margin=0.03, crowded_margin=0.15, face_search=False,
        yolo_enabled=True, yolo_mode="union", yolo_conf=0.15,
        yolo_merge_dist=0.45, yolo_session=sess, yolo_crowded_only=False, debug=dbg_strict,
    )
    assert res_strict == []
    assert any(d["reason"] == "margin" and d["agent"] == "Chamber" for d in dbg_strict)

    # yolo_crowded_only=True では弱いテンプレート雑音を無視して非 crowded 扱いになり救済される
    res_only = AG.match(
        img, icons, teams, ct, icon_frac=icon_frac, thr=0.55,
        margin=0.03, crowded_margin=0.15, face_search=False,
        yolo_enabled=True, yolo_mode="union", yolo_conf=0.15,
        yolo_merge_dist=0.45, yolo_session=sess, yolo_crowded_only=True,
    )
    assert len(res_only) == 1 and res_only[0]["agent"] == "Chamber"
    assert res_only[0]["overlap"] is False

    # 一方、別の YOLO 候補が 1.0D 以内にある場合は yolo_crowded_only=True でも crowded_margin が効いて落ちる
    _draw_minimap_icon(img, 114, 100, D, similar_ic, (20, 30, 235))
    sess2 = _fake_yolo_session_multi((H, W), agents_px=[(100, 100, D, D, 0.85), (114, 100, D, D, 0.82)])
    res_two_drop = AG.match(
        img, icons, teams, ct, icon_frac=icon_frac, thr=0.55,
        margin=0.03, crowded_margin=0.15, face_search=False,
        yolo_enabled=True, yolo_mode="union", yolo_conf=0.15,
        yolo_merge_dist=0.45, yolo_session=sess2, yolo_crowded_only=True,
    )
    assert not any(r["agent"] == "Chamber" for r in res_two_drop)
    res_two_keep = AG.match(
        img, icons, teams, ct, icon_frac=icon_frac, thr=0.55,
        margin=0.03, crowded_margin=0.03, face_search=False,
        yolo_enabled=True, yolo_mode="union", yolo_conf=0.15,
        yolo_merge_dist=0.45, yolo_session=sess2, yolo_crowded_only=True,
    )
    assert len(res_two_keep) >= 1 and all(r["overlap"] is True for r in res_two_keep)


def test_yolo_rescue_and_hi_margin_precision_guards():
    H, W = 320, 320
    icon_frac = 0.0625  # D = 20px
    D = icon_frac * H
    img = np.full((H, W, 3), 45, dtype=np.uint8)
    ic0 = _make_textured_icon(0)
    ic1 = _make_textured_icon(1)
    ic2 = _make_textured_icon(2)
    icons = {"Neon": ic0, "Fade": ic1, "Omen": ic2}
    teams = {1: ["Neon", "Fade", "Omen"], 2: []}
    ct = {"warm": 1, "cool": 2}

    # (90, 90): Neon を弱コントラスト・部分劣化させ thr=0.72 未満 (0.45〜0.71) に落とす
    dim_neon = np.clip(ic0.astype(np.float32) * 0.45 + 60.0, 0, 255).astype(np.uint8)
    cv2.line(dim_neon, (10, 32), (54, 32), (180, 180, 180), 4)
    _draw_minimap_icon(img, 90, 90, D, dim_neon, (20, 30, 235))

    # (220, 220): Omen と Fade を極僅かに混ぜて高スコア (>=0.68) だが margin ~ 0.03 (< 0.06) にする
    # （実際は ic2 強め + ic1 混ぜ）
    mix_omen = cv2.addWeighted(ic2, 0.65, ic1, 0.35, 0)
    _draw_minimap_icon(img, 220, 220, D, mix_omen, (20, 30, 235))

    # 1) yolo_conf が低い場合 (0.40 < 0.55 / 0.70) は救済されない
    sess_low = _fake_yolo_session_multi((H, W), agents_px=[(90, 90, D, D, 0.40)])
    res_no = AG.match(
        img, icons, teams, ct, icon_frac=icon_frac, thr=0.72, margin=0.06,
        face_search=False, yolo_enabled=True, yolo_mode="yolo_only",
        yolo_face_search=False, yolo_session=sess_low,
        yolo_rescue_conf=0.55, yolo_rescue_thr=0.45, yolo_rescue_margin=0.06,
    )
    assert res_no == []

    # 2) yolo_conf=0.75 で救済オン: (90,90) Neon が yolo_rescue で救われる
    sess_hi = _fake_yolo_session_multi((H, W), agents_px=[(90, 90, D, D, 0.75)])
    res_rsc = AG.match(
        img, icons, teams, ct, icon_frac=icon_frac, thr=0.72, margin=0.06,
        face_search=False, yolo_enabled=True, yolo_mode="yolo_only",
        yolo_face_search=False, yolo_session=sess_hi,
        yolo_rescue_conf=0.55, yolo_rescue_thr=0.45, yolo_rescue_margin=0.05,
    )
    assert len(res_rsc) == 1 and res_rsc[0]["agent"] == "Neon" and res_rsc[0]["tier"] == "yolo_rescue"

    # 3) yolo_hi_margin: 高スコアかつ小 margin の候補が yolo_hi_margin で通る
    sess_hm = _fake_yolo_session_multi((H, W), agents_px=[(220, 220, D, D, 0.85)])
    sc_omen = AG._face_score(img, (220, 220), ic2, D, inner=0.42)
    sec_real = max(
        AG._face_score(img, (220, 220), ic0, D, inner=0.42),
        AG._face_score(img, (220, 220), ic1, D, inner=0.42),
    )
    assert sc_omen > sec_real
    gap = sc_omen - sec_real
    res_hm_off = AG.match(
        img, icons, teams, ct, icon_frac=icon_frac, thr=0.55, margin=gap + 0.03,
        face_search=False, yolo_enabled=True, yolo_mode="yolo_only",
        yolo_face_search=False, yolo_session=sess_hm,
    )
    assert res_hm_off == []
    res_hm_on = AG.match(
        img, icons, teams, ct, icon_frac=icon_frac, thr=0.55, margin=gap + 0.03,
        face_search=False, yolo_enabled=True, yolo_mode="yolo_only",
        yolo_face_search=False, yolo_session=sess_hm,
        yolo_hi_margin_conf=0.70, yolo_hi_margin=max(0.0, gap - 0.01), yolo_hi_score=sc_omen - 0.02,
    )
    assert len(res_hm_on) == 1 and res_hm_on[0]["agent"] == "Omen"

    # 4) 空画像・None でも安全に空リストを返す
    assert AG.match(np.zeros((0, 0, 3), dtype=np.uint8), icons, teams, ct, yolo_enabled=True, spike_guard=True) == []
    assert AG._is_spike_icon(np.zeros((10, 10, 3), dtype=np.uint8), 5, 5, 0.0) is False
