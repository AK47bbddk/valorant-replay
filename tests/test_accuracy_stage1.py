"""accuracy-stage1-r1（追跡・補間・後埋め・検出救済）の単体テスト。"""
from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
import yaml

from vreplay import agents as AG
from vreplay import tactics as TT
from vreplay import track as TR
from vreplay.walls import Walls

SCALE = 0.70
ASPECT = 1.7778
SPAWNS = {"attack": (0.20, 0.80), "defense": (0.80, 0.20)}


def _e(team: int, agent: str, x: float, y: float, score: float = 0.80, **extra) -> dict:
    d = {"team": team, "agent": agent, "x": x, "y": y, "score": score}
    d.update(extra)
    return d


def test_backfill_off_records_ungrounded_start():
    # t=6 からしか検出がないとき backfill_start=False + pre_hold=1.0 なら t=0..4 は合成せず不明理由を残す
    frames = [(100.0 + t, [_e(1, "Viper", 0.40, 0.50, 0.82)] if t >= 6 else []) for t in range(10)]
    unk: dict = {}
    kinds: dict = {}
    trk = TR.build(
        frames, 100.0, 109.0, SCALE, every=1.0, aspect=ASPECT,
        spawns=SPAWNS, attack_team=1, backfill_start=False,
        max_hold=2.0, pre_hold=1.0, interp_kind=kinds, unknown_reasons=unk,
    )
    pts = trk[(1, "Viper")]
    ts = [p[0] for p in pts]
    assert 5.0 in ts and 6.0 in ts
    assert all(t >= 5.0 for t in ts)
    assert all(v != "backfill" for v in kinds.get((1, "Viper"), {}).values())
    for t_miss in (0.0, 1.0, 2.0, 3.0, 4.0):
        assert unk[(1, "Viper")][t_miss] == "ungrounded_start"


def test_drop_unfixable_interp_unreachable_and_wall_blocked():
    # 1) 走って届かないギャップ（drop_unfixable_interp=True）は直線保持せず unreachable_gap に落とす
    ch = [(0.0, 0.15, 0.50, 0.85), (6.0, 0.85, 0.50, 0.85)]
    unk_r: dict = {}
    pts_r = TR.resample(
        ch, [0.0, 2.0, 4.0, 6.0],
        reach=lambda dt: TR.run_reach(dt, SCALE, "Sova"),
        aspect=1.0, drop_unfixable=True, unknown=unk_r,
    )
    assert [p[0] for p in pts_r] == [0.0, 6.0]
    assert unk_r[2.0] == "unreachable_gap"
    assert unk_r[4.0] == "unreachable_gap"

    # 2) 壁で完全に分断された床マスクでは wall_blocked を記録する
    walk = np.ones((100, 100), dtype=bool)
    walk[:, 45:55] = False
    walls = Walls(walk, tol_px=0, cell=2)
    unk_w: dict = {}
    pts_w = TR.resample(
        [(0.0, 0.20, 0.50, 0.85), (10.0, 0.80, 0.50, 0.85)],
        [0.0, 5.0, 10.0],
        reach=lambda dt: 2.0, aspect=1.0, walls=walls,
        drop_unfixable=True, unknown=unk_w,
    )
    assert [p[0] for p in pts_w] == [0.0, 10.0]
    assert unk_w[5.0] == "wall_blocked"


def test_interp_uncertainty_gates_gap_dist_detour_turn_and_hold():
    # max_gap=4.0 -> dt=6.0 は long_gap
    unk_g: dict = {}
    pts_g = TR.resample([(0.0, 0.2, 0.5, 0.85), (6.0, 0.3, 0.5, 0.85)], [0.0, 3.0, 6.0], max_gap=4.0, unknown=unk_g)
    assert [p[0] for p in pts_g] == [0.0, 6.0]
    assert unk_g[3.0] == "long_gap"

    # interp_max_dist=0.20 -> plen=0.25*scale > 0.20*scale で high_displacement
    unk_d: dict = {}
    pts_d = TR.resample(
        [(0.0, 0.20, 0.50, 0.85), (5.0, 0.20 + 0.25 * SCALE, 0.50, 0.85)],
        [0.0, 2.0, 5.0], max_gap=8.0, interp_max_dist=0.20, scale=SCALE, unknown=unk_d,
    )
    assert [p[0] for p in pts_d] == [0.0, 5.0]
    assert unk_d[2.0] == "high_displacement"

    # interp_max_detour=1.2 -> U字迂回経路は wall_blocked
    walk = np.ones((100, 100), dtype=bool)
    walk[20:90, 48:52] = False
    walls = Walls(walk, tol_px=0, cell=2)
    unk_dt: dict = {}
    pts_dt = TR.resample(
        [(0.0, 0.30, 0.60, 0.85), (10.0, 0.70, 0.60, 0.85)],
        [0.0, 5.0, 10.0], max_gap=12.0, reach=lambda dt: 3.0, walls=walls,
        interp_max_detour=1.2, unknown=unk_dt,
    )
    assert [p[0] for p in pts_dt] == [0.0, 10.0]
    assert unk_dt[5.0] == "wall_blocked"

    # interp_max_turn_deg=90 -> 180度折り返しは sharp_turn
    unk_t: dict = {}
    pts_t = TR.resample(
        [(0.0, 0.20, 0.50, 0.85), (2.0, 0.30, 0.50, 0.85), (6.0, 0.20, 0.50, 0.85)],
        [0.0, 2.0, 4.0, 6.0], max_gap=8.0, interp_max_turn_deg=90.0, scale=SCALE, unknown=unk_t,
    )
    assert 4.0 not in [p[0] for p in pts_t]
    assert unk_t[4.0] == "sharp_turn"

    # max_hold=2.0 -> 3.0秒後の点は hold_exceeded
    unk_h: dict = {}
    pts_h = TR.resample([(0.0, 0.30, 0.50, 0.85)], [0.0, 1.0, 2.0, 3.0], hold=2.0, unknown=unk_h)
    assert [p[0] for p in pts_h] == [0.0, 1.0, 2.0]
    assert unk_h[3.0] == "hold_exceeded"


def test_drop_lone_weak_spatial_support():
    # t=2 (score 0.64) は t=8 (score 0.80) と 6 秒離れるが走って届く近傍 (d=0.05 <= 0.15*SCALE) なら残す
    # t=2 (score 0.64) でも遠いノイズ (d=0.40) は落とす
    near_dets = [(2.0, 0.25, 0.50, 0.64), (8.0, 0.30, 0.50, 0.80)]
    kept = TR.drop_lone_weak(
        near_dets, gap=4.0, min_keep=0.70, max_span=8.0,
        scale=SCALE, agent="Chamber", aspect=ASPECT, spatial_gap=10.0, spatial_dist=0.15,
    )
    assert [d[0] for d in kept] == [2.0, 8.0]

    far_dets = [(2.0, 0.70, 0.50, 0.64), (8.0, 0.30, 0.50, 0.80)]
    dropped = TR.drop_lone_weak(
        far_dets, gap=4.0, min_keep=0.70, max_span=8.0,
        scale=SCALE, agent="Chamber", aspect=ASPECT, spatial_gap=10.0, spatial_dist=0.15,
    )
    assert [d[0] for d in dropped] == [8.0]


def test_ability_jump_run_pad_and_yoru_high_score_persist1():
    # dt=3.0s での Yoru gatecrash：max_scale=0.5 だけでは届かないが ability_jump_run_pad=True なら通る
    dets = [
        (-1.0, 0.20, 0.50, 0.85), (0.0, 0.20, 0.50, 0.85),
        (3.0, 0.20 + 0.60 * SCALE, 0.50, 0.85), (4.0, 0.20 + 0.62 * SCALE, 0.50, 0.85),
    ]
    rules = TR.jump_rules({"Yoru": {"gatecrash": {"max_scale": 0.5, "cost": 0.9, "persist": 2}}})["Yoru"]
    ch_off, jp_off = TR.chain_and_jumps(dets, SCALE, agent="Yoru", aspect=1.0, rules=rules, ability_jump_run_pad=False)
    assert len(jp_off) == 0
    ch_on, jp_on = TR.chain_and_jumps(dets, SCALE, agent="Yoru", aspect=1.0, rules=rules, ability_jump_run_pad=True)
    assert len(jp_on) == 1 and jp_on[0]["kind"] == "gatecrash"

    # high_score_persist1=0.72: 後続1点でもスコア十分かつ相手同名 rival が近くになければ許可、近くにいれば不許可
    dets_p1 = [(-1.0, 0.20, 0.50, 0.85), (0.0, 0.20, 0.50, 0.85), (1.0, 0.70, 0.50, 0.78)]
    rules_p1 = TR.jump_rules({"Yoru": {"gatecrash": {"max_scale": 1.0, "cost": 0.6, "persist": 2, "high_score_persist1": 0.72}}})["Yoru"]
    _, jp_ok = TR.chain_and_jumps(dets_p1, SCALE, agent="Yoru", aspect=1.0, rules=rules_p1, rivals=[])
    assert len(jp_ok) == 1
    _, jp_rival = TR.chain_and_jumps(dets_p1, SCALE, agent="Yoru", aspect=1.0, rules=rules_p1, rivals=[(1.0, 0.71, 0.50)])
    assert len(jp_rival) == 0


def test_priors_for_overlap_margin_and_temporal_params():
    times = [0.0, 1.0, 2.0]
    results = [
        [
            {"team": 1, "agent": "Jett", "x": 0.2, "y": 0.5, "score": 0.75, "overlap": True, "margin": 0.20},
            {"team": 1, "agent": "Omen", "x": 0.3, "y": 0.5, "score": 0.75, "overlap": True, "margin": 0.08},
            {"team": 1, "agent": "Sova", "x": 0.4, "y": 0.5, "score": 0.75, "overlap": True, "margin": 1.75},
        ],
        [],
        [],
    ]
    assert AG.priors_for(times, results, 1, window=2.5, strong=0.66, overlap_margin=None) == []
    got = AG.priors_for(times, results, 1, window=2.5, strong=0.66, overlap_margin=0.15)
    assert [g["agent"] for g in got] == ["Jett"]


def _make_icon(seed: int) -> np.ndarray:
    rng = np.random.default_rng(seed)
    img = np.zeros((64, 64, 3), dtype=np.uint8)
    for _ in range(6):
        c = tuple(int(v) for v in rng.integers(30, 255, 3))
        cv2.circle(img, tuple(int(v) for v in rng.integers(10, 54, 2)), int(rng.integers(6, 16)), c, -1)
    return img


def _paste_icon(img: np.ndarray, face: np.ndarray, cx: float, cy: float, color: str, D: int) -> None:
    H, W = img.shape[:2]
    px, py = int(round(cx * W)), int(round(cy * H))
    t = cv2.resize(face, (D, D))
    m = np.zeros((D, D), np.uint8)
    cv2.circle(m, (D // 2, D // 2), max(2, D // 2 - 1), 255, -1)
    x0, y0 = px - D // 2, py - D // 2
    roi = img[y0:y0 + D, x0:x0 + D]
    roi[m > 0] = t[m > 0]
    rim = (40, 40, 230) if color == "warm" else (200, 190, 30)
    cv2.circle(img, (px, py), max(3, int(round(D * 0.52))), rim, 3)


def test_mpass2_guards_in_agent_match():
    # 1) mpass2_reject_worse: 似た X が別位置に残った後、2周目候補は X の方が高スコアなら拒否する
    H = W = 400
    frac = 0.05
    D = int(frac * H)
    neon = _make_icon(1)
    other = _make_icon(7)
    X = np.clip(0.6 * neon.astype(np.float32) + 0.4 * other.astype(np.float32), 0, 255).astype(np.uint8)
    worse_neon = np.clip(0.10 * neon.astype(np.float32) + 0.90 * X.astype(np.float32), 0, 255).astype(np.uint8)
    icons = {"Neon": neon, "X": X}
    teams = {1: ["Neon", "X"], 2: []}
    ct = {"warm": 1, "cool": 2}

    img = np.full((H, W, 3), 70, np.uint8)
    _paste_icon(img, X, 0.3, 0.3, "warm", D)
    _paste_icon(img, worse_neon, 0.75, 0.7, "warm", D)

    base = AG.match(img, icons, teams, ct, icon_frac=frac, margin_exclusive=True, face_search=False, static_diff=None)
    assert {e["agent"] for e in base} == {"Neon", "X"}
    assert next(e for e in base if e["agent"] == "Neon")["margin_pass"] == 2

    rej = AG.match(
        img, icons, teams, ct, icon_frac=frac, margin_exclusive=True, face_search=False, static_diff=None,
        mpass2_reject_worse=True,
    )
    assert {e["agent"] for e in rej} == {"X"}

    # 2) mpass2_min_score: 2周目で他候補より高スコアでも、無競合(sec<0)スコアが閾値未満なら拒否し以上なら残す
    better_neon = np.clip(0.35 * neon.astype(np.float32) + 0.65 * X.astype(np.float32), 0, 255).astype(np.uint8)
    img2 = np.full((H, W, 3), 70, np.uint8)
    _paste_icon(img2, X, 0.3, 0.3, "warm", D)
    _paste_icon(img2, better_neon, 0.75, 0.7, "warm", D)

    kept_low = AG.match(
        img2, icons, teams, ct, icon_frac=frac, margin=0.10, margin_exclusive=True, face_search=False, static_diff=None,
        mpass2_reject_worse=True, mpass2_min_score=0.50,
    )
    assert {e["agent"] for e in kept_low} == {"Neon", "X"}
    neon_det = next(e for e in kept_low if e["agent"] == "Neon")
    assert neon_det["margin_pass"] == 2

    dropped_hi = AG.match(
        img2, icons, teams, ct, icon_frac=frac, margin=0.10, margin_exclusive=True, face_search=False, static_diff=None,
        mpass2_reject_worse=True, mpass2_min_score=round(neon_det["score"] + 0.05, 2),
    )
    assert {e["agent"] for e in dropped_hi} == {"X"}


def test_prior_speed_scale_min_sep_fs_margin_and_temporal_params():
    from tools import build_detections as BD

    # _temporal_params の展開確認（既定 & force_temporal=True での新キー伝搬）
    assert BD._temporal_params({}, force_temporal=False) is None
    tp_def = BD._temporal_params({}, force_temporal=True)
    assert tp_def["window"] == 2.5 and tp_def["strong"] == 0.66
    tp_new = BD._temporal_params({
        "tactics": {"agent_temporal": {
            "enabled": False, "window": 3.0, "strong": 0.66, "bonus": 0.06, "relax": 0.05,
            "overlap_margin": 0.15, "speed_scale": True, "min_sep": 0.45, "fs_margin": 0.06,
        }}
    }, force_temporal=True)
    assert tp_new["overlap_margin"] == 0.15
    assert tp_new["match"]["prior_speed_scale"] is True
    assert tp_new["match"]["prior_min_sep"] == 0.45
    assert tp_new["match"]["prior_fs_margin"] == 0.06
    assert TT._agent_temporal({"tactics": {"agent_temporal": {"enabled": True, "speed_scale": True, "min_sep": 0.45}}})["match"]["prior_min_sep"] == 0.45

    # prior_speed_scale=True なら Neon (RUN=1.5) は 0.08 < d=0.10 <= 0.12 で prior_search 救済される
    H = W = 400
    frac = 0.05
    D = int(frac * H)
    neon = _make_icon(1)
    sova = _make_icon(2)
    icons = {"Neon": neon, "Sova": sova}
    teams = {1: ["Neon", "Sova"], 2: []}
    ct = {"warm": 1, "cool": 2}
    img = np.full((H, W, 3), 70, np.uint8)
    _paste_icon(img, sova, 0.20, 0.20, "warm", D)
    _paste_icon(img, neon, 0.60, 0.50, "warm", D)
    prior = [{"team": 1, "agent": "Neon", "x": 0.50, "y": 0.50}]
    orig_find = AG.find_icons
    try:
        AG.find_icons = lambda *a, **kw: [c for c in orig_find(*a, **kw) if c["x"] < 0.35]
        off = AG.match(img, icons, teams, ct, icon_frac=frac, face_search=False, static_diff=None,
                       prior=prior, prior_move=0.08, prior_search=True, prior_speed_scale=False)
        on = AG.match(img, icons, teams, ct, icon_frac=frac, face_search=False, static_diff=None,
                      prior=prior, prior_move=0.08, prior_search=True, prior_speed_scale=True)
        assert [e["agent"] for e in off] == ["Sova"]
        assert {e["agent"] for e in on} == {"Sova", "Neon"}
        assert next(e for e in on if e["agent"] == "Neon")["source"] == "prior"

        # prior_fs_margin: 高い要求マージンなら落ちる
        blocked_m = AG.match(img, icons, teams, ct, icon_frac=frac, face_search=False, static_diff=None,
                             prior=prior, prior_move=0.08, prior_search=True, prior_speed_scale=True,
                             prior_fs_margin=2.0)
        assert [e["agent"] for e in blocked_m] == ["Sova"]

        # prior_min_sep: 既に近く (1.0*D 距離、非重複) に別エージェントがいれば 1.2 では落ち、0.8 では通る
        img_sep = np.full((H, W, 3), 70, np.uint8)
        sx = 0.60 + 1.0 * frac
        _paste_icon(img_sep, sova, sx, 0.50, "warm", D)
        _paste_icon(img_sep, neon, 0.60, 0.50, "warm", D)
        AG.find_icons = lambda *a, **kw: [c for c in orig_find(*a, **kw) if c["x"] > 0.60 + 0.5 * frac]
        sep_strict = AG.match(img_sep, icons, teams, ct, icon_frac=frac,
                              face_search=False, static_diff=None, prior=prior, prior_move=0.15,
                              prior_search=True, prior_min_sep=1.2)
        sep_loose = AG.match(img_sep, icons, teams, ct, icon_frac=frac,
                             face_search=False, static_diff=None, prior=prior, prior_move=0.15,
                             prior_search=True, prior_min_sep=0.8)
        assert [e["agent"] for e in sep_strict] == ["Sova"]
        assert {e["agent"] for e in sep_loose} == {"Sova", "Neon"}
    finally:
        AG.find_icons = orig_find


def test_rescue_missing_clears_stale_unknown_reasons():
    # 初回ループの finalize が空を返して dropped_empty を書いた後、rescue_missing=True の再実行で成功したらクリアされる
    frames = [(100.0 + t, [_e(1, "Viper", 0.40, 0.50, 0.64)] if t in (0, 6) else []) for t in range(7)]
    unk: dict = {}
    orig_resample = TR.resample
    calls = {"n": 0}

    def fake_resample(*a, **kw):
        calls["n"] += 1
        if calls["n"] == 1:
            return []
        return orig_resample(*a, **kw)

    TR.resample = fake_resample
    try:
        trk = TR.build(
            frames, 100.0, 106.0, SCALE, every=1.0, aspect=ASPECT,
            lone_gap=None, rescue_missing=True, max_hold=3.0, unknown_reasons=unk,
        )
    finally:
        TR.resample = orig_resample
    assert calls["n"] >= 2 and (1, "Viper") in trk
    reasons = unk.get((1, "Viper"), {})
    assert all(v != "dropped_empty" for v in reasons.values())


def test_default_yaml_stage1_settings_and_display_policy_untouched():
    cfg = yaml.safe_load((Path(__file__).resolve().parents[1] / "config" / "default.yaml").read_text("utf-8"))
    tk = TT._track_params(cfg)
    assert tk["backfill_start"] is False
    assert tk["drop_unfixable_interp"] is True
    assert tk["ability_jump_run_pad"] is True
    assert tk["interp_max_gap"] == 8.0
    assert tk["interp_max_dist"] == 0.30
    assert tk["interp_max_detour"] == 1.8
    assert tk["max_hold"] == 2.0
    assert tk["pre_hold"] == 1.0
    assert tk["lone_spatial_gap"] == 10.0
    assert tk["lone_spatial_dist"] == 0.15

    am = TT._agent_match_params(cfg)
    assert am["mpass2_min_score"] == 0.62
    assert am["mpass2_reject_worse"] is True

    tp_off = TT._agent_temporal(cfg)
    assert tp_off is None  # 既定の enabled=false は維持

    # jump 上書き後も Omen の ult / unconfirmed 等、既定の他ルールが規則単位で残ること
    merged_jump = TR.jump_rules((cfg.get("tactics") or {}).get("jump"))
    assert merged_jump["Omen"]["short"]["max_m"] == 17.0
    assert "ult" in merged_jump["Omen"] and "unconfirmed" in merged_jump["Omen"]
    assert merged_jump["Yoru"]["gatecrash"]["high_score_persist1"] == 0.72
    assert merged_jump["Chamber"]["rendezvous"]["max_scale"] == 0.35

    # 表示ポリシー（board_img.py の score 0.62 未満・補間点の既定非表示）が維持されていること
    from vreplay import board_img as BI
    assert BI._point_hidden({"src": "interp", "conf": 0.90}) is True
    assert BI._point_hidden({"src": "det", "conf": 0.61}) is True
    assert BI._point_hidden({"src": "det", "conf": 0.62}) is False
