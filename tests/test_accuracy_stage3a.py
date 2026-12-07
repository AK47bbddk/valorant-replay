"""Offline unit tests for Stage 3a (id=None preservation, roster-constrained snap, soft rim color)."""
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
from tools import track_coverage as TC
from vreplay import agents as AG
from vreplay import board_img as BI
from vreplay import openings as OP
from vreplay import playbook_v5 as PV5
from vreplay import tactics as TT
from vreplay import track as TR
from vreplay import track_metrics as TM

ROOT = Path(__file__).resolve().parents[1]


def test_default_yaml_stage3a_wiring_and_enabled():
    cfg = yaml.safe_load((ROOT / "config" / "default.yaml").read_text("utf-8"))
    am = TT._agent_match_params(cfg)
    tk = TT._track_params(cfg)

    # 2026-12-07 test_sealed判定合格で yolo/keep_unidentified/roster_snap を有効化
    # spike_guard はプリセット既定 ON、soft_rim_color は既定 OFF 維持
    assert am["yolo_enabled"] is True
    assert am["spike_guard"] is True
    assert am["keep_unidentified"] is True
    assert am["soft_rim_color"] is False
    assert tk["roster_snap"] is True

    # Wiring check
    for k in ("keep_unidentified", "yolo_unid_conf", "soft_rim_color", "soft_rim_penalty"):
        assert k in am
        assert k in AE.PARAM_KEYS
    for k in (
        "roster_snap", "snap_w_face", "snap_w_dist", "snap_w_color",
        "snap_max_cost", "snap_min_face", "snap_min_margin", "snap_min_yolo_conf",
        "snap_soft_rim", "snap_max_gap", "snap_bidirectional", "snap_rechain",
    ):
        assert k in tk
    assert am["yolo_unid_conf"] == 0.25
    assert tk["snap_soft_rim"] is True
    assert tk["snap_min_face"] == 0.42


def test_keep_unidentified_emits_id_none_with_face_candidates_and_filters_duplicates():
    H, W = 240, 240
    icon_frac = 0.08  # D = 19.2px
    D = icon_frac * H
    img = np.full((H, W, 3), 45, dtype=np.uint8)
    icons = {
        "Jett": _make_textured_icon(0),
        "Sova": _make_textured_icon(1),
        "Omen": _make_textured_icon(2),
    }
    teams = {1: ["Jett", "Omen"], 2: ["Sova"]}
    ct = {"warm": 1, "cool": 2}

    # (70, 70): clean Jett (will be identified)
    _draw_minimap_icon(img, 70, 70, D, icons["Jett"], (20, 30, 235))
    # (160, 160): heavily dimmed Omen (score < thr, should become id=None when keep_unidentified=True)
    dim_omen = cv2.addWeighted(icons["Omen"], 0.25, np.full_like(icons["Omen"], 75), 0.75, 0)
    _draw_minimap_icon(img, 160, 160, D, dim_omen, (20, 30, 235))
    # (200, 70): gold spike with YOLO false positive (should be excluded by spike_guard)
    sova_gold = np.clip(icons["Sova"].astype(np.float32) * 0.4, 0, 255).astype(np.uint8)
    sova_gold[:, :, 0] = 10
    sova_gold[:, :, 1] = 200
    sova_gold[:, :, 2] = 220
    _draw_minimap_icon(img, 200, 70, D, sova_gold, (45, 45, 45))
    # (70, 175): dimmed Omen with neutral gray rim (zero rim color evidence -> must keep team=None)
    _draw_minimap_icon(img, 70, 175, D, dim_omen, (95, 95, 95))

    sess = _fake_yolo_session_multi(
        (H, W),
        agents_px=[
            (70, 70, D, D, 0.90),     # identified Jett
            (160, 160, D, D, 0.78),   # low-face Omen -> id=None, team=1
            (200, 70, D, D, 0.60),    # spike -> filtered by spike_guard
            (110, 110, D, D, 0.12),   # below yolo_unid_conf=0.25 -> skipped
            (70, 175, D, D, 0.72),    # zero rim evidence -> id=None, team=None
        ],
    )

    res_off = AG.match(
        img, icons, teams, ct, icon_frac=icon_frac, thr=0.58, margin=0.06,
        face_search=False, yolo_enabled=True, yolo_mode="yolo_only", yolo_conf=0.10,
        yolo_session=sess, spike_guard=True, keep_unidentified=False,
    )
    assert len(res_off) == 1
    assert res_off[0]["agent"] == "Jett"

    dbg: list = []
    res_on = AG.match(
        img, icons, teams, ct, icon_frac=icon_frac, thr=0.58, margin=0.06,
        face_search=False, yolo_enabled=True, yolo_mode="yolo_only", yolo_conf=0.10,
        yolo_session=sess, spike_guard=True, keep_unidentified=True, yolo_unid_conf=0.25,
        debug=dbg,
    )
    identified = [r for r in res_on if r.get("agent") is not None]
    unid = [r for r in res_on if r.get("agent") is None]
    assert len(identified) == 1 and identified[0]["agent"] == "Jett"
    assert len(unid) == 2
    u_warm = next(u for u in unid if abs(u["x"] - 160 / W) < 0.02)
    assert u_warm["id"] is None
    assert u_warm["team"] == 1
    assert u_warm["tier"] == "unidentified"
    assert u_warm["cand_source"] == "yolo"
    assert abs(u_warm["y"] - 160 / H) < 0.02
    assert set(u_warm["rim_scores"]) == {"warm", "cool", "yellow"}
    assert len(u_warm["face_candidates"]) == 3
    assert {(c["team"], c["agent"]) for c in u_warm["face_candidates"]} == {(1, "Jett"), (1, "Omen"), (2, "Sova")}
    # Zero-rim-evidence point must have team=None so _snaps does not count it toward team zones
    u_norim = next(u for u in unid if abs(u["x"] - 70 / W) < 0.02)
    assert u_norim["id"] is None
    assert u_norim["team"] is None
    # debug still captures original rejection reason for the unidentified points
    assert any(abs(d["x"] - u_warm["x"]) < 0.01 and abs(d["y"] - u_warm["y"]) < 0.01 for d in dbg)


def test_soft_rim_color_in_match_off_vs_on():
    H, W = 220, 220
    icon_frac = 0.09
    D = icon_frac * H
    img = np.full((H, W, 3), 45, dtype=np.uint8)
    icons = {"Sova": _make_textured_icon(1), "Jett": _make_textured_icon(0)}
    teams = {1: ["Jett"], 2: ["Sova"]}
    ct = {"warm": 1, "cool": 2}

    # Draw Team-2 Sova with a Team-1 warm rim (e.g., overlapping enemy rim bleed)
    _draw_minimap_icon(img, 110, 110, D, icons["Sova"], (20, 30, 235))
    sess = _fake_yolo_session_multi((H, W), agents_px=[(110, 110, D, D, 0.90)])

    res_hard = AG.match(
        img, icons, teams, ct, icon_frac=icon_frac, thr=0.58, margin=0.06,
        face_search=False, yolo_enabled=True, yolo_mode="yolo_only", yolo_conf=0.25,
        yolo_session=sess, soft_rim_color=False,
    )
    assert res_hard == []

    res_soft = AG.match(
        img, icons, teams, ct, icon_frac=icon_frac, thr=0.58, margin=0.06,
        face_search=False, yolo_enabled=True, yolo_mode="yolo_only", yolo_conf=0.25,
        yolo_session=sess, soft_rim_color=True, soft_rim_penalty=0.25,
    )
    assert len(res_soft) == 1
    assert res_soft[0]["team"] == 2
    assert res_soft[0]["agent"] == "Sova"
    assert res_soft[0]["rim"] == "warm"
    assert res_soft[0]["color"] == "cool"


def test_roster_snap_recovers_bracketed_gap_and_abstain_and_death_guards():
    # Anchor frames at t=0 and t=10 for Team 1 Jett & Omen, Team 2 Sova (dies at t=5.0)
    def _fc(scores: dict[tuple[int, str], float]) -> list[dict]:
        return sorted(
            [{"team": t, "agent": a, "score": s} for (t, a), s in scores.items()],
            key=lambda x: -x["score"],
        )

    frames = [
        (0.0, [
            {"agent": "Jett", "team": 1, "x": 0.20, "y": 0.50, "score": 0.85, "color": "warm"},
            {"agent": "Omen", "team": 1, "x": 0.80, "y": 0.50, "score": 0.85, "color": "warm"},
            {"agent": "Sova", "team": 2, "x": 0.50, "y": 0.20, "score": 0.85, "color": "cool"},
        ]),
        (5.0, [
            # Jett is confirmed -> must NOT be snapped a second time
            {"agent": "Jett", "team": 1, "x": 0.22, "y": 0.50, "score": 0.85, "color": "warm"},
            # Omen id=None with inverted cool rim (overlap bleed) -> soft rim snap recovers it, hard rim rejects
            {
                "agent": None, "id": None, "team": 2, "x": 0.78, "y": 0.50,
                "score": 0.48, "color": "cool", "rim": "cool",
                "rim_scores": {"warm": 0.08, "cool": 0.16, "yellow": 0.0},
                "overlap": True, "yolo_conf": 0.80, "guess": "Omen",
                "face_candidates": _fc({(1, "Omen"): 0.48, (1, "Jett"): 0.20, (2, "Sova"): 0.25}),
            },
            # Dead Sova near (0.50, 0.20) -> must NOT be snapped because Sova died at t=5.0
            {
                "agent": None, "id": None, "team": 2, "x": 0.50, "y": 0.22,
                "score": 0.65, "color": "cool", "rim": "cool",
                "rim_scores": {"warm": 0.0, "cool": 0.30, "yellow": 0.0},
                "overlap": False, "yolo_conf": 0.75, "guess": "Sova",
                "face_candidates": _fc({(2, "Sova"): 0.65, (1, "Omen"): 0.10}),
            },
        ]),
        (10.0, [
            {"agent": "Jett", "team": 1, "x": 0.24, "y": 0.50, "score": 0.85, "color": "warm"},
            {"agent": "Omen", "team": 1, "x": 0.76, "y": 0.50, "score": 0.85, "color": "warm"},
        ]),
    ]
    roster = {1: ["Jett", "Omen"], 2: ["Sova"]}
    ct = {"warm": 1, "cool": 2}
    deaths = {(2, "Sova"): 5.0}

    # roster_snap=False: Omen at t=5 stays interpolated, unidentified side-channel still carries id=None points
    unid_off: list = []
    trk_off = TR.build(
        frames, 0.0, 10.0, scale=0.8, every=5.0, deaths=deaths,
        roster=roster, color_team=ct, unidentified=unid_off, roster_snap=False,
    )
    omen_t5_off = [p for p in trk_off[(1, "Omen")] if p[0] == 5.0][0]
    assert omen_t5_off[4] == "interp"
    assert len(unid_off) == 2
    assert all(k[1] for k in trk_off)

    # snap_soft_rim=False (hard rim): Omen id=None has cool rim -> rejected
    unid_hard: list = []
    snap_hard: dict = {}
    TR.build(
        frames, 0.0, 10.0, scale=0.8, every=5.0, deaths=deaths,
        roster=roster, color_team=ct, unidentified=unid_hard, snapped=snap_hard,
        roster_snap=True, snap_soft_rim=False, snap_min_face=0.40,
    )
    assert (1, "Omen") not in snap_hard
    assert (2, "Sova") not in snap_hard

    # snap_soft_rim=True: Omen snapped at t=5.0 ("det"), dead Sova stays unassigned
    unid_soft: list = []
    snap_soft: dict = {}
    trk_soft = TR.build(
        frames, 0.0, 10.0, scale=0.8, every=5.0, deaths=deaths,
        roster=roster, color_team=ct, unidentified=unid_soft, snapped=snap_soft,
        roster_snap=True, snap_soft_rim=True, snap_min_face=0.40,
    )
    assert len(snap_soft[(1, "Omen")]) == 1
    assert (2, "Sova") not in snap_soft
    assert all(k[1] for k in trk_soft)
    omen_t5_soft = [p for p in trk_soft[(1, "Omen")] if p[0] == 5.0][0]
    assert omen_t5_soft[4] == "det"
    assert (omen_t5_soft[1], omen_t5_soft[2]) == (0.78, 0.5)
    assert len(unid_soft) == 1 and unid_soft[0]["reason"] == "infeasible"


def test_roster_snap_margin_abstention_and_penalties_ignore_id_none():
    # Two competing remaining players at equal distance and nearly identical face score -> snap_min_margin abstains
    frames = [
        (0.0, [
            {"agent": "Jett", "team": 1, "x": 0.40, "y": 0.50, "score": 0.85, "color": "warm"},
            {"agent": "Omen", "team": 1, "x": 0.60, "y": 0.50, "score": 0.85, "color": "warm"},
        ]),
        (5.0, [
            {
                "agent": None, "id": None, "team": 1, "x": 0.50, "y": 0.50,
                "score": 0.52, "color": "warm", "rim": "warm",
                "rim_scores": {"warm": 0.25, "cool": 0.0, "yellow": 0.0},
                "overlap": False, "yolo_conf": 0.70, "guess": "Jett",
                "face_candidates": [
                    {"team": 1, "agent": "Jett", "score": 0.52},
                    {"team": 1, "agent": "Omen", "score": 0.51},
                ],
            },
        ]),
    ]
    # Verify _penalties ignores id=None entries
    pens = TR._penalties([
        (0.0, [
            {"agent": "Jett", "team": 1, "x": 0.40, "y": 0.50, "score": 0.85},
            {"agent": None, "id": None, "team": 1, "x": 0.405, "y": 0.50, "score": 0.40},
        ])
    ], icon_frac=0.058, aspect=1.0)
    assert pens == {}

    unid_m: list = []
    snap_m: dict = {}
    TR.build(
        frames, 0.0, 6.0, scale=0.8, every=5.0,
        roster={1: ["Jett", "Omen"], 2: []}, color_team={"warm": 1, "cool": 2},
        unidentified=unid_m, snapped=snap_m,
        roster_snap=True, snap_min_face=0.40, snap_min_margin=0.05,
    )
    assert snap_m == {}
    assert len(unid_m) == 1 and unid_m[0]["reason"] == "snap_margin"


def test_downstream_id_none_safety_across_display_and_playbook(tmp_path):
    # 1. agents.contact_sheet / drop_dead / priors_for / consensus
    img = np.zeros((120, 120, 3), dtype=np.uint8)
    unid_ent = {"agent": None, "id": None, "team": None, "x": 0.5, "y": 0.5, "score": 0.42, "color": "yellow", "rim": "yellow"}
    unid_t1 = {"agent": None, "id": None, "team": 1, "x": 0.3, "y": 0.4, "score": 0.45, "color": "warm", "rim": "warm"}
    cs_path = AG.contact_sheet(img, [unid_ent, unid_t1], {}, tmp_path / "cs.jpg")
    assert cs_path.exists()
    assert len(AG.drop_dead([unid_ent, unid_t1], 10.0, {(1, "Jett"): 5.0})) == 2
    assert AG.priors_for([0.0, 5.0], [[unid_ent, unid_t1], []], 1) == []
    assert AG.consensus([(0.0, [unid_ent, unid_t1])]) == []

    # 2. tactics.board_png / _agent_setups / _snaps / _dump_sheets
    bp = TT.board_png(img, [unid_ent, unid_t1], {}, tmp_path / "board.jpg", lambda e: (e["x"] * 120, e["y"] * 120))
    assert bp.exists()
    (tmp_path / "dump").mkdir()
    TT._dump_sheets([("f0.png", img, [unid_ent, unid_t1], [])], tmp_path / "dump")
    assert (tmp_path / "dump" / "sheet.jpg").exists()

    round_tac = {1: {
        "start": 0.0, "end": 20.0, "side1": TT.ATTACK,
        "tracks": {"1": {
            "Jett": [[0.0, 0.2, 0.2, 0.8, "det", "A", "A Main"]],
            "Omen": [[0.0, 0.3, 0.3, 0.8, "det", "A", "A Lobby"]],
            "Sova": [[0.0, 0.5, 0.5, 0.8, "det", "Mid", "Mid Top"]],
        }},
        "tracks_unidentified": [
            {"t": 0.0, "x": 0.8, "y": 0.8, "team": 1, "agent": None, "id": None, "zone": "B", "callout": "B Main"},
            {"t": 0.0, "x": 0.805, "y": 0.805, "team": 1, "agent": None, "id": None, "zone": "B", "callout": "B Main"},
            {"t": 0.0, "x": 0.9, "y": 0.9, "team": None, "agent": None, "id": None, "zone": "B", "callout": "B Site"},
            {"t": 0.0, "x": 0.4, "y": 0.4, "team": 1, "agent": None, "id": None, "reason": "dup_confirmed", "zone": "C", "callout": "C Main"},
            {"t": 0.0, "x": 0.45, "y": 0.45, "team": 1, "agent": None, "id": None, "reason": "low_yolo_conf", "zone": "C", "callout": "C Lobby"},
            {"t": 1.0, "x": 0.4, "y": 0.6, "team": 1, "agent": None, "id": None, "reason": "infeasible", "zone": "C", "callout": "C Site"},
        ],
    }}
    TT._snaps(round_tac, {}, {}, {1: 0.0}, every=10.0)
    sn1 = round_tac[1]["snaps"]["0"]["1"]
    assert sn1["zones"] == {"A": 2, "Mid": 1, "B": 1}
    assert None not in sn1["who"]
    assert set(sn1["who"]) == {"Jett", "Omen", "Sova"}

    agent_info = {"1": {"1:15": [
        {"agent": "Jett", "team": 1, "x": 0.2, "y": 0.2, "zone": "A", "callout": "A Main"},
        {"agent": "Omen", "team": 1, "x": 0.3, "y": 0.3, "zone": "A", "callout": "A Lobby"},
        {"agent": "Sova", "team": 1, "x": 0.5, "y": 0.5, "zone": "Mid", "callout": "Mid Top"},
        {"agent": None, "team": 1, "x": 0.8, "y": 0.8, "zone": "B", "callout": "B Main"},
    ]}}
    TT._agent_setups(agent_info, round_tac)
    assert round_tac[1]["setups"]["1"]["n"] == 4
    assert all(None not in ags for ags in round_tac[1]["setups"]["1"]["who"].values())

    # 3. board_img / playbook_v5 / openings / track_metrics / track_coverage
    assert BI.from_tracks({"tracks": {None: [[0, 0.5, 0.5, 0.8, "det"]]}}) is None
    assert BI.from_round({"agents": {"1:30": [(None, 0.5, 0.5)], "1:15": [(None, 0.6, 0.6)]}}) is None
    pts_pv5 = PV5._positions_at({"tracks": {None: [[10.0, 0.5, 0.5, 0.8, "det"]], "?": [[10.0, 0.5, 0.5, 0.8, "det"]]}}, None, 10.0)
    assert pts_pv5 == []
    # openings._split_teams / track_metrics.normalize: ensure None/"?" entries do not leak or crash
    atk_t, dfn_t = OP._split_teams({
        "attack_team": 1,
        "tracks": {
            "1:Jett": [[0.0, 0.2, 0.2], [5.0, 0.25, 0.25]],
            "1:None": [[0.0, 0.8, 0.8]],
            "1:?": [[0.0, 0.7, 0.7]],
        },
    })
    assert atk_t["Jett"] == [(0.0, 0.2, 0.2), (5.0, 0.25, 0.25)]
    assert dfn_t == {}
    assert all(k not in atk_t for k in (None, "", "?", "None"))
    norm_tm = TM.normalize({
        "1": {**round_tac[1]["tracks"]["1"], None: [[0.0, 0.8, 0.8, 0.4, "det"]], "?": [[0.0, 0.9, 0.9, 0.4, "det"]]},
    })
    assert set(norm_tm) == {(1, "Jett"), (1, "Omen"), (1, "Sova")}
    assert len(norm_tm[(1, "Jett")]) == 1

    loc = TC.match_localized(
        [{"team": 1, "agent": "Jett", "x": 0.2, "y": 0.2}],
        [unid_ent, unid_t1, {"team": 1, "agent": "Jett", "x": 0.2, "y": 0.2}],
        tol=0.05,
    )
    assert len(loc["tp"]) == 1 and len(loc["fp"]) == 2
    cst = TC._new_cause_stats()
    TC._score_causes_round(
        cst, {}, {(1, "Jett"): [(0.0, 0.2, 0.2)]},
        [{"t": 0.0, "found": [unid_ent, unid_t1]}],
        [(1, "Jett")], {}, 0.05,
    )
    assert cst["no_candidate"] == 1


def test_roster_snap_skips_unanchored_players_when_no_rechain():
    frames = [
        (0.0, [{"agent": "Jett", "team": 1, "x": 0.20, "y": 0.50, "score": 0.85, "color": "warm"}]),
        (5.0, [
            {"agent": "Jett", "team": 1, "x": 0.22, "y": 0.50, "score": 0.85, "color": "warm"},
            {
                "agent": None, "id": None, "team": 1, "x": 0.70, "y": 0.50,
                "score": 0.55, "color": "warm", "rim": "warm",
                "rim_scores": {"warm": 0.25, "cool": 0.0, "yellow": 0.0},
                "overlap": False, "yolo_conf": 0.70, "guess": "Omen",
                "face_candidates": [{"team": 1, "agent": "Omen", "score": 0.55}],
            },
        ]),
        (10.0, [{"agent": "Jett", "team": 1, "x": 0.24, "y": 0.50, "score": 0.85, "color": "warm"}]),
    ]
    unid: list = []
    snapped: dict = {}
    trk = TR.build(
        frames, 0.0, 10.0, scale=0.8, every=5.0,
        roster={1: ["Jett", "Omen"], 2: []}, color_team={"warm": 1, "cool": 2},
        unidentified=unid, snapped=snapped,
        roster_snap=True, snap_rechain=False, snap_min_face=0.40,
    )
    assert snapped == {}
    assert (1, "Omen") not in trk
    assert all(k[1] for k in trk)
    assert len(unid) == 1 and unid[0]["reason"] == "no_rem_players"


def test_anchor_chains_excludes_points_dropped_by_finalize(monkeypatch):
    # finalize の drop_outliers が t=5.0 の外れ値 (0.01, 0.01) を除去した場合、
    # anchor_chains にもその外れ値を残さず、_roster_snap が t=5.0 の正当な id=None 点へスナップできること。
    orig_caj = TR.chain_and_jumps

    def fake_caj(dets, *args, **kwargs):
        if any(abs(d[1] - 0.80) < 0.05 for d in dets):
            return [(0.0, 0.80, 0.50, 0.90), (5.0, 0.01, 0.01, 0.60), (10.0, 0.82, 0.50, 0.90)], []
        return orig_caj(dets, *args, **kwargs)

    monkeypatch.setattr(TR, "chain_and_jumps", fake_caj)
    frames = [
        (0.0, [
            {"agent": "Jett", "team": 1, "x": 0.20, "y": 0.50, "score": 0.90, "color": "warm"},
            {"agent": "Omen", "team": 1, "x": 0.80, "y": 0.50, "score": 0.90, "color": "warm"},
        ]),
        (5.0, [
            {"agent": "Jett", "team": 1, "x": 0.21, "y": 0.50, "score": 0.90, "color": "warm"},
            {
                "agent": None, "id": None, "team": 1, "x": 0.81, "y": 0.50,
                "score": 0.52, "color": "warm", "rim": "warm",
                "rim_scores": {"warm": 0.25, "cool": 0.0, "yellow": 0.0},
                "overlap": False, "yolo_conf": 0.75, "guess": "Omen",
                "face_candidates": [{"team": 1, "agent": "Omen", "score": 0.52}],
            },
        ]),
        (10.0, [
            {"agent": "Jett", "team": 1, "x": 0.22, "y": 0.50, "score": 0.90, "color": "warm"},
            {"agent": "Omen", "team": 1, "x": 0.82, "y": 0.50, "score": 0.90, "color": "warm"},
        ]),
    ]
    fixed: dict = {}
    snapped: dict = {}
    trk = TR.build(
        frames, 0.0, 10.0, scale=0.8, every=5.0, aspect=1.0,
        roster={1: ["Jett", "Omen"], 2: []}, color_team={"warm": 1, "cool": 2},
        fixed=fixed, snapped=snapped,
        roster_snap=True, snap_rechain=False, snap_min_face=0.40,
    )
    assert len(snapped.get((1, "Omen"), [])) == 1
    assert all(k[1] for k in trk)
    omen_t5 = [p for p in trk[(1, "Omen")] if p[0] == 5.0][0]
    assert omen_t5[4] == "det"
    assert (omen_t5[1], omen_t5[2]) == (0.81, 0.5)
    assert fixed == {}

