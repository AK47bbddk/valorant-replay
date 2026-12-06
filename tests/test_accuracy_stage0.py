"""accuracy-stage0-r1 項目1（新KPI「正しく位置づけられた率」）の単体・統合テスト。"""
from __future__ import annotations

import json
import sys

import pytest

from tools import track_coverage as TC
from tools import track_measure as TM_TOOL
from vreplay import track as TR


def test_wilson_ci_edge_cases_and_known_value():
    z0 = TC.wilson_ci(0, 0)
    assert z0 == {
        "k": 0,
        "n": 0,
        "rate": 0.0,
        "pct": 0.0,
        "ci_low": 0.0,
        "ci_high": 0.0,
        "ci_low_pct": 0.0,
        "ci_high_pct": 0.0,
        "half_width_pt": 0.0,
    }

    c_zero = TC.wilson_ci(0, 100)
    assert c_zero["rate"] == 0.0
    assert c_zero["ci_low"] == 0.0
    assert 0.0 < c_zero["ci_high"] < 0.05

    c_full = TC.wilson_ci(100, 100)
    assert c_full["rate"] == 1.0
    assert c_full["ci_high"] == 1.0
    assert 0.95 < c_full["ci_low"] < 1.0

    # H43 の代表値 254/320 = 79.38% (±4.43pt)
    c_254 = TC.wilson_ci(254, 320)
    assert c_254["k"] == 254
    assert c_254["n"] == 320
    assert c_254["pct"] == 79.38
    assert c_254["half_width_pt"] == pytest.approx(4.43, abs=0.02)
    assert c_254["ci_low_pct"] < c_254["pct"] < c_254["ci_high_pct"]


def test_match_localized_tp_swap_fn_fp_and_agent_normalization():
    gt_pts = [
        {"team": 1, "agent": "KAY/O", "x": 0.20, "y": 0.50},   # gi=0: Kayo と名前正規化で TP
        {"team": 1, "agent": "Jett", "x": 0.40, "y": 0.50},    # gi=1: 位置一致だが Omen と ID 違い -> swap
        {"team": 2, "agent": "Sova", "x": 0.80, "y": 0.50},    # gi=2: 半径外 -> FN
    ]
    pred_pts = [
        {"team": 1, "agent": "Kayo", "x": 0.21, "y": 0.50},    # pj=0 -> TP with gi=0
        {"team": 1, "agent": "Omen", "x": 0.41, "y": 0.50},    # pj=1 -> swap with gi=1
        {"team": 2, "agent": "Sova", "x": 0.90, "y": 0.50},    # pj=2 -> 半径外 -> FP
    ]
    res = TC.match_localized(gt_pts, pred_pts, tol=0.05)
    assert [(g, p) for g, p, _ in res["tp"]] == [(0, 0)]
    assert [(g, p) for g, p, _ in res["swap"]] == [(1, 1)]
    assert res["fn"] == [2]
    assert res["fp"] == [2]


def test_match_localized_multiple_candidates_min_total_distance():
    # 同一 (team, agent) の複数候補があるとき最小総距離の 1 対 1 割当になる
    gt_pts = [
        {"team": 1, "agent": "Jett", "x": 0.10, "y": 0.50},
        {"team": 1, "agent": "Jett", "x": 0.14, "y": 0.50},
    ]
    pred_pts = [
        {"team": 1, "agent": "Jett", "x": 0.141, "y": 0.50},
        {"team": 1, "agent": "Jett", "x": 0.101, "y": 0.50},
    ]
    res = TC.match_localized(gt_pts, pred_pts, tol=0.06)
    assert sorted((g, p) for g, p, _ in res["tp"]) == [(0, 1), (1, 0)]
    assert res["swap"] == []
    assert res["fn"] == []
    assert res["fp"] == []


def test_evaluate_localized_confirmed_only_tol_and_exclude_invalid():
    gt_frames = [
        {
            "map": "sunset",
            "round": 1,
            "t": 2,
            "is_human_confirmed": True,
            "players": [
                {"team": 1, "agent": "Jett", "x": 0.20, "y": 0.50},
                {"team": 2, "agent": "Omen", "x": 0.80, "y": 0.50},
            ],
        },
        {
            "map": "sunset",
            "round": 1,
            "t": 5,
            "is_human_confirmed": False,  # 下書き：confirmed_only=True では厳密に除外
            "players": [
                {"team": 1, "agent": "Jett", "x": 0.30, "y": 0.50},
            ],
        },
        {
            "map": "ascent",
            "round": 2,
            "t": 3,
            "is_human_confirmed": True,
            "players": [
                {"team": 1, "agent": "Sova", "x": 0.50, "y": 0.50},
            ],
        },
    ]
    pred_by_key = {
        ("sunset", 1, 2): [
            {"team": 1, "agent": "Jett", "x": 0.24, "y": 0.50},  # 距離 0.04
            {"team": 2, "agent": "Raze", "x": 0.81, "y": 0.50},  # 距離 0.01 だが ID 違い (swap)
        ],
        ("sunset", 1, 5): [
            {"team": 1, "agent": "Jett", "x": 0.30, "y": 0.50},
        ],
        ("ascent", 2, 3): [
            {"team": 1, "agent": "Sova", "x": 0.50, "y": 0.50},
        ],
    }
    icon_frac_by_map = {"sunset": 0.05, "ascent": 0.05}
    valid_by_key = {("sunset", 1, 2): True, ("sunset", 1, 5): True, ("ascent", 2, 3): False}

    # confirmed_only=True かつ exclude_invalid=True:
    # t=5 (unconfirmed) と ascent (invalid) が除外され、sunset t=2 のみ評価される
    res = TC.evaluate_localized(
        gt_frames,
        pred_by_key,
        icon_frac_by_map,
        tol_d=1.0,
        valid_by_key=valid_by_key,
        exclude_invalid=True,
        confirmed_only=True,
    )
    assert res["frames_total"] == 3
    assert res["frames_unconfirmed_skipped"] == 1
    assert res["frames_invalid_excluded"] == 1
    assert res["frames_evaluated"] == 1
    assert res["frames_confirmed"] == 1
    assert res["counts"] == {"n_gt": 2, "n_pred": 2, "tp": 1, "swap": 1, "fn": 0, "fp": 0}
    assert res["correctly_localized_recall"]["pct"] == 50.0
    assert res["pos_recall"]["pct"] == 100.0
    assert "sunset" in res["per_map"]
    assert "ascent" not in res["per_map"]

    # tol_d を 0.5 に狭めると距離 0.04 > 0.025 で Jett が FN/FP になる
    res_tight = TC.evaluate_localized(
        gt_frames,
        pred_by_key,
        0.05,
        tol_d=0.5,
        valid_by_key=valid_by_key,
        exclude_invalid=False,
        confirmed_only=False,
    )
    assert res_tight["frames_evaluated"] == 3
    assert res_tight["frames_confirmed"] == 2
    assert res_tight["counts"]["tp"] == 2  # sunset t=5 + ascent t=3
    assert res_tight["counts"]["swap"] == 1
    assert res_tight["counts"]["fn"] == 1
    assert res_tight["counts"]["fp"] == 1
    assert set(res_tight["per_map"].keys()) == {"ascent", "sunset"}


def _make_dummy_dataset(data_dir):
    for m in TC.MAPS:
        mdir = data_dir / m
        mdir.mkdir(parents=True, exist_ok=True)
        det = {
            "icon_frac": 0.05,
            "frames": [
                {
                    "round": 1,
                    "t": float(t),
                    "valid": True,
                    "found": [
                        {"team": 1, "agent": "Jett", "x": 0.20, "y": 0.50, "score": 0.90},
                    ],
                }
                for t in range(4)
            ],
        }
        rep = {
            "team1": "T1",
            "team2": "T2",
            "players": [{"name": "P1", "team": 1, "agent": "Jett"}],
            "rounds": [{"n": 1, "kills": []}],
            "tactics": {
                "callouts_placed": [
                    {"name": "Spawn", "super": "Attacker Side", "x": 0.15, "y": 0.50},
                    {"name": "Spawn", "super": "Defender Side", "x": 0.85, "y": 0.50},
                ],
                "rounds": {"1": {"start": 0.0, "end": 32.0, "side1": "attack", "ults": []}},
            },
        }
        (mdir / "detections.json").write_text(json.dumps(det), "utf-8")
        (mdir / "report.json").write_text(json.dumps(rep), "utf-8")


def test_track_coverage_cli_with_and_without_gt(tmp_path, monkeypatch, capsys):
    data_dir = tmp_path / "data"
    _make_dummy_dataset(data_dir)
    gt_path = tmp_path / "gt.json"
    gt_frames = [
        {
            "map": "sunset",
            "round": 1,
            "t": 1,
            "is_human_confirmed": True,
            "players": [{"team": 1, "agent": "Jett", "x": 0.20, "y": 0.50}],
        },
        {
            "map": "sunset",
            "round": 1,
            "t": 2,
            "is_human_confirmed": False,
            "players": [{"team": 1, "agent": "Jett", "x": 0.20, "y": 0.50}],
        },
    ]
    gt_path.write_text(json.dumps(gt_frames), "utf-8")

    monkeypatch.setattr(TM_TOOL, "load_base", lambda _rev: TR)

    # 1) --gt 無し：既存 JSON スキーマ完全互換（localized キーなし）
    out_plain = tmp_path / "out_plain.json"
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "track_coverage.py",
            "--data", str(data_dir),
            "--saved", "",
            "--map-icons", "",
            "--json", str(out_plain),
        ],
    )
    TC.main()
    plain_json = json.loads(out_plain.read_text("utf-8"))
    assert "overall" in plain_json
    assert "per_map" in plain_json
    assert "localized" not in plain_json

    # 2) --gt あり（--gt-confirmed-only 指定）：従来の3点セットと新KPI localized が併記出力される
    out_gt = tmp_path / "out_gt.json"
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "track_coverage.py",
            "--data", str(data_dir),
            "--saved", "",
            "--map-icons", "",
            "--gt", str(gt_path),
            "--gt-tol-d", "1.0",
            "--gt-confirmed-only",
            "--json", str(out_gt),
        ],
    )
    TC.main()
    stdout = capsys.readouterr().out
    assert "det%" in stdout and "any%" in stdout
    assert "CL-Recall%(±CI)" in stdout and "Pos-R%" in stdout

    gt_json = json.loads(out_gt.read_text("utf-8"))
    assert "overall" in gt_json and "localized" in gt_json
    loc = gt_json["localized"]["new(config)"]
    assert loc["confirmed_only"] is True
    assert loc["frames_unconfirmed_skipped"] == 1
    assert loc["frames_evaluated"] == 1
    assert loc["correctly_localized_recall"]["pct"] == 100.0


def test_evaluate_localized_require_in_valid_and_icon_frac_fallback(capsys):
    gt_frames = [
        # valid_by_key 外 -> require_in_valid=True でスキップ (frames_missing_in_data == 1)
        {
            "map": "breeze",
            "round": 1,
            "t": 1,
            "is_human_confirmed": True,
            "icon_frac": 0.10,
            "players": [{"team": 1, "agent": "Jett", "x": 0.20, "y": 0.50}],
        },
        # valid_by_key 内 (True) かつ予測が空 -> スキップされず全 FN
        {
            "map": "sunset",
            "round": 1,
            "t": 2,
            "is_human_confirmed": True,
            "players": [
                {"team": 1, "agent": "Jett", "x": 0.20, "y": 0.50},
                {"team": 2, "agent": "Omen", "x": 0.80, "y": 0.50},
            ],
        },
        # icon_frac_by_map にマップ名が無い -> frame の icon_frac (0.10) にフォールバック
        # 距離 0.08 は 0.058 超だが 0.10 以下なので TP になる
        {
            "map": "haven",
            "round": 1,
            "t": 3,
            "is_human_confirmed": True,
            "icon_frac": 0.10,
            "players": [{"team": 1, "agent": "Sova", "x": 0.20, "y": 0.50}],
        },
    ]
    pred_by_key = {
        ("breeze", 1, 1): [{"team": 1, "agent": "Jett", "x": 0.20, "y": 0.50}],
        ("sunset", 1, 2): [],
        ("haven", 1, 3): [{"team": 1, "agent": "Sova", "x": 0.28, "y": 0.50}],
    }
    valid_by_key = {
        ("sunset", 1, 2): True,
        ("haven", 1, 3): True,
    }
    icon_frac_by_map = {"sunset": 0.05}

    res = TC.evaluate_localized(
        gt_frames,
        pred_by_key,
        icon_frac_by_map,
        tol_d=1.0,
        valid_by_key=valid_by_key,
        exclude_invalid=True,
        confirmed_only=True,
        require_in_valid=True,
    )
    assert res["frames_total"] == 3
    assert res["frames_missing_in_data"] == 1
    assert res["frames_evaluated"] == 2
    assert res["counts"] == {"n_gt": 3, "n_pred": 1, "tp": 1, "swap": 0, "fn": 2, "fp": 0}
    assert "breeze" not in res["per_map"]
    assert res["per_map"]["sunset"]["counts"]["fn"] == 2
    assert res["per_map"]["haven"]["counts"]["tp"] == 1

    TC._print_localized_table({"new(config)": res})
    out = capsys.readouterr().out
    assert "skipped_out_of_data=1" in out

