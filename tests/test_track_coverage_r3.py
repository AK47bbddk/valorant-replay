"""tracking-coverage-r3: 2 周目 priors_for 照合付き detections.json 生成ツールのテスト。"""
from __future__ import annotations

import json
from pathlib import Path

import cv2
import numpy as np

from tools import build_detections as BD
from tools import track_coverage as TC
from vreplay import agents as AG
from vreplay import track as TR


def _dummy_img() -> np.ndarray:
    return np.zeros((304, 320, 3), dtype=np.uint8)


def test_generate_detections_runs_second_pass_and_saves_extended_fields(monkeypatch):
    """1 周目で落ちたフレームを 2 周目 priors_for 照合で救済し、second_score と unassigned を保存する。"""
    calls: list[tuple[float, list[dict] | None]] = []

    def fake_match(img, icons, agent_teams, ct, **kw):
        t_marker = float(img[0, 0, 0])
        prior = kw.get("prior")
        calls.append((t_marker, prior))
        dbg = kw.get("debug")
        if t_marker == 1.0 and not prior:
            if isinstance(dbg, list):
                dbg.append({
                    "x": 0.30, "y": 0.40, "color": "cool", "agent": "Yoru",
                    "score": 0.54, "second": 0.51, "second_agent": "Chamber",
                    "ring": 0.7, "reason": "margin",
                })
            return [{"team": 1, "agent": "Chamber", "x": 0.30, "y": 0.40, "score": 0.54, "margin": 0.03}]
        return [
            {"team": 2, "agent": "Yoru", "x": 0.31, "y": 0.41, "score": 0.78, "margin": 0.22,
             **({"prior": True} if prior else {})}
        ]

    monkeypatch.setattr(AG, "match", fake_match)

    frames = {
        14: [
            (0.0, np.full((304, 320, 3), 0, dtype=np.uint8)),
            (1.0, np.full((304, 320, 3), 1, dtype=np.uint8)),
            (2.0, np.full((304, 320, 3), 2, dtype=np.uint8)),
        ]
    }
    cfg = {
        "tactics": {
            "agent_temporal": {"enabled": False, "window": 2.5, "strong": 0.66, "bonus": 0.05, "relax": 0.04},
        }
    }
    out = BD.generate_detections(
        frames, {1: ["Chamber"], 2: ["Yoru"]}, {"warm": 1, "cool": 2}, {"Yoru": _dummy_img()},
        cfg, force_temporal=True,
    )

    assert out["temporal"] is True
    assert len(out["frames"]) == 3
    f1 = out["frames"][1]
    assert f1["round"] == 14 and f1["t"] == 1.0
    assert f1["found"][0]["agent"] == "Yoru"
    assert f1["found"][0]["team"] == 2
    assert f1["found"][0]["second_score"] == 0.56
    assert f1["found"][0]["prior"] is True
    assert f1["unassigned"] == []
    # 1 周目 t=1.0 は debug を保持し、2 周目で prior 付き再照合が走っていること
    assert any(t == 1.0 and pr is not None and any(p["agent"] == "Yoru" for p in pr) for t, pr in calls)


def test_generate_detections_preserves_unassigned_and_round_isolation(monkeypatch):
    """未割当てドットが保存され、2 周目 priors_for がラウンドを跨がないこと。"""
    calls: list[tuple[int, float, list[dict] | None]] = []

    def fake_match(img, icons, agent_teams, ct, **kw):
        r_marker = int(img[0, 0, 0])
        t_marker = float(img[0, 0, 1])
        prior = kw.get("prior")
        calls.append((r_marker, t_marker, prior))
        dbg = kw.get("debug")
        if r_marker == 5:
            if t_marker == 0.0:
                return [{"team": 1, "agent": "Neon", "x": 0.11, "y": 0.11, "score": 0.85, "margin": 0.30}]
            return []
        if t_marker == 0.0:
            return [{"team": 2, "agent": "Sova", "x": 0.88, "y": 0.88, "score": 0.82, "margin": 0.25}]
        if isinstance(dbg, list):
            dbg.append({
                "x": 0.50, "y": 0.50, "color": "warm", "agent": "Neon",
                "score": 0.52, "second": 0.49, "second_agent": "Raze",
                "ring": 0.4, "reason": "thr",
            })
        return []

    monkeypatch.setattr(AG, "match", fake_match)

    def mk_img(r_id: int, t_id: int) -> np.ndarray:
        arr = np.zeros((304, 320, 3), dtype=np.uint8)
        arr[0, 0, 0] = r_id
        arr[0, 0, 1] = t_id
        return arr

    frames = {
        5: [(0.0, mk_img(5, 0)), (1.0, mk_img(5, 1))],
        8: [(0.0, mk_img(8, 0)), (1.0, mk_img(8, 1))],
    }
    cfg = {"tactics": {"agent_temporal": {"enabled": True, "window": 2.5, "strong": 0.66}}}
    out = BD.generate_detections(
        frames, {1: ["Neon"], 2: ["Sova"]}, {"warm": 1, "cool": 2},
        {"Neon": _dummy_img(), "Sova": _dummy_img()}, cfg,
    )

    r5_priors = [pr for r, t, pr in calls if r == 5 and t == 1.0 and pr is not None]
    r8_priors = [pr for r, t, pr in calls if r == 8 and t == 1.0 and pr is not None]
    assert len(r5_priors) == 1
    assert [p["agent"] for p in r5_priors[0]] == ["Neon"]
    assert (r5_priors[0][0]["x"], r5_priors[0][0]["y"]) == (0.11, 0.11)
    assert len(r8_priors) == 1
    assert [p["agent"] for p in r8_priors[0]] == ["Sova"]
    assert (r8_priors[0][0]["x"], r8_priors[0][0]["y"]) == (0.88, 0.88)

    r8_t1 = [f for f in out["frames"] if f["round"] == 8 and f["t"] == 1.0][0]
    assert r8_t1["found"] == []
    assert len(r8_t1["unassigned"]) == 1
    assert r8_t1["unassigned"][0]["agent"] == "Neon"
    assert r8_t1["unassigned"][0]["reason"] == "thr"
    assert r8_t1["unassigned"][0]["second"] == 0.49


def test_enrich_found_omits_second_score_when_margin_zero_or_missing():
    """margin が 0.0（フォールバック等）または欠損の検出では second_score を付けないこと。"""
    enriched = BD._enrich_found([
        {"team": 1, "agent": "Neon", "x": 0.1, "y": 0.1, "score": 0.80, "margin": 0.25},
        {"team": 1, "agent": "Jett", "x": 0.2, "y": 0.2, "score": 0.60, "margin": 0.0},
        {"team": 2, "agent": "Sova", "x": 0.3, "y": 0.3, "score": 0.70},
        {"team": 2, "agent": "Omen", "x": 0.4, "y": 0.4, "score": 0.65, "margin": None},
    ])
    assert enriched[0]["second_score"] == 0.55
    assert "second_score" not in enriched[1]
    assert "second_score" not in enriched[2]
    assert "second_score" not in enriched[3]


def test_extended_detections_compatible_with_track_coverage_build_round():
    """拡張形式（second_score・unassigned 付き）が track_coverage._build_round で壊れないこと。"""
    frames = [
        {
            "round": 1, "t": 0.0,
            "found": [{"team": 1, "agent": "Neon", "x": 0.20, "y": 0.20, "score": 0.80, "second_score": 0.50}],
            "unassigned": [{"x": 0.60, "y": 0.60, "color": "cool", "agent": "Yoru", "score": 0.45,
                            "second": 0.40, "second_agent": "Sova", "ring": 0.5, "reason": "thr"}],
        },
        {
            "round": 1, "t": 1.0,
            "found": [{"team": 1, "agent": "Neon", "x": 0.22, "y": 0.22, "score": 0.78, "second_score": 0.48}],
            "unassigned": [],
        },
    ]
    ctx = {"deaths": {}, "attack_team": 1, "ults": []}
    tk = {
        "lone_gap": None, "lone_score": None, "lone_hold": None, "lone_span": None,
        "early_enemy_sec": None,
    }
    trk = TC._build_round(TR, frames, ctx, scale=0.75, icon_frac=0.058, spawns=None, walls=None, tk=tk)
    assert (1, "Neon") in trk
    assert len(trk[(1, "Neon")]) >= 2


def test_cli_build_detections_roundtrip(tmp_path: Path, monkeypatch):
    """CLI main() が manifest と report.json から拡張 detections.json を書き出せること。"""
    img_path = tmp_path / "f0.png"
    cv2.imwrite(str(img_path), _dummy_img())
    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_text(json.dumps([{"round": 1, "t": 0.0, "image": str(img_path)}]), "utf-8")

    rep_path = tmp_path / "report.json"
    rep_path.write_text(json.dumps({
        "team1": "A", "team2": "B",
        "players": [{"name": "p1", "team": 1, "agent": "Neon"}],
        "rounds": [{"n": 1, "kills": [], "ults": []}],
        "tactics": {"rounds": {"1": {"start": 10.0, "end": 42.0, "side1": "attack"}}},
    }), "utf-8")

    monkeypatch.setattr(AG, "load_icons", lambda cfg, ags: {"Neon": _dummy_img()})
    monkeypatch.setattr(
        AG, "match",
        lambda *a, **kw: [{"team": 1, "agent": "Neon", "x": 0.2, "y": 0.2, "score": 0.75, "margin": 0.2}],
    )

    out_path = tmp_path / "detections.json"
    monkeypatch.setattr(
        "sys.argv",
        ["build_detections.py", str(manifest_path), str(rep_path), "--out", str(out_path), "--temporal"],
    )
    BD.main()
    data = json.loads(out_path.read_text("utf-8"))
    assert data["temporal"] is True
    assert len(data["frames"]) == 1
    assert data["frames"][0]["found"][0]["second_score"] == 0.55
