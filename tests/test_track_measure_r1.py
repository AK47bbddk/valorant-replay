"""tracking-measure-r1: 可視カバー率・欠けの原因別内訳・Precision サンプルツールの単体テスト。"""
from __future__ import annotations

import csv
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tools import precision_sample as PS  # noqa: E402
from tools import track_coverage as TC    # noqa: E402


def test_visible_coverage_occlusion_levels_and_unknown():
    players = [(1, "Jett"), (1, "Sova"), (2, "Omen")]
    # 全員 t=0, 1 だけ生存（deaths=2.0）
    deaths = {p: 2.0 for p in players}
    icon_frac = 0.04  # 0.5D = 0.02, 1.0D = 0.04

    # t=0:
    # - Jett (0.10, 0.50) と Sova (0.11, 0.50): 距離 0.01 < 0.02 (0.5D でも 1.0D でも遮蔽)
    # - Omen (0.80, 0.50): 遠方なので非遮蔽
    # t=1:
    # - Jett (0.10, 0.50) と Sova (0.13, 0.50): 距離 0.03 (0.5D=0.02 以上、1.0D=0.04 未満 -> 0.5D は可視、1.0D は遮蔽)
    # - Omen: t=1 の正解位置無し（t=2 だけあるが整数秒一致しないので判定不能）
    saved_trk = {
        (1, "Jett"): [(0.0, 0.10, 0.50, 1.0, "det"), (1.0, 0.10, 0.50, 1.0, "det")],
        (1, "Sova"): [(0.0, 0.11, 0.50, 1.0, "det"), (1.0, 0.13, 0.50, 1.0, "det")],
        (2, "Omen"): [(0.0, 0.80, 0.50, 1.0, "det"), (2.0, 0.80, 0.50, 1.0, "det")],
    }

    # 測定対象の軌跡:
    # Jett: t=0 det, t=1 interp
    # Sova: t=0 欠け, t=1 det
    # Omen: t=0 det, t=1 欠け（そもそも正解位置なしなので unknown）
    trk = {
        (1, "Jett"): [(0.0, 0.10, 0.50, 0.9, "det"), (1.0, 0.10, 0.50, 0.5, "interp")],
        (1, "Sova"): [(1.0, 0.13, 0.50, 0.9, "det")],
        (2, "Omen"): [(0.0, 0.80, 0.50, 0.9, "det")],
    }

    vis = TC._new_visible_stats()
    TC._score_visible_round(vis, trk, saved_trk, players, deaths, icon_frac)

    assert vis["unknown"] == 1  # Omen t=1

    # k=0.5:
    # 非遮蔽 (3件): Omen t=0 (det), Jett t=1 (interp), Sova t=1 (det) -> vis_denom=3, vis_det=2, vis_any=3
    # 遮蔽 (2件): Jett t=0 (det), Sova t=0 (miss) -> occ_denom=2, occ_det=1, occ_any=1
    assert vis["0.5"] == {
        "vis_denom": 3, "vis_det": 2, "vis_any": 3,
        "occ_denom": 2, "occ_det": 1, "occ_any": 1,
    }

    # k=1.0:
    # 非遮蔽 (1件): Omen t=0 (det) -> vis_denom=1, vis_det=1, vis_any=1
    # 遮蔽 (4件): Jett t=0 (det), Sova t=0 (miss), Jett t=1 (interp), Sova t=1 (det)
    #   -> occ_denom=4, occ_det=2, occ_any=3
    assert vis["1.0"] == {
        "vis_denom": 1, "vis_det": 1, "vis_any": 1,
        "occ_denom": 4, "occ_det": 2, "occ_any": 3,
    }


def test_causes_priority_and_categories():
    players = [(1, "Jett"), (1, "Sova"), (2, "Omen"), (2, "Sage"), (2, "Cypher")]
    deaths = {p: 2.0 for p in players}
    icon_frac = 0.05  # 1.0D = 0.05

    # t=0: 全員正解位置あり
    # - Jett (0.10, 0.50) と Sova (0.12, 0.50): 距離 0.02 < 0.05 -> 互いに 1.0D 遮蔽
    #   Jett の位置に Sova の found もあるが、優先順位 1 位の occluded が勝つ
    # - Omen (0.40, 0.50): 非遮蔽、近傍 (0.42, 0.50) に Sage の found -> margin
    # - Sage (0.60, 0.50): 非遮蔽、1.0D 以内に found 無し、unassigned あり (0.61, 0.50) -> no_candidate (+unassigned)
    # - Cypher (0.80, 0.50): 非遮蔽、1.0D 以内に Cypher 自身の found があるが trk から落ちた -> other
    # t=1:
    # - Jett: 正解位置なし、trk も欠け -> unknown
    # - Sova: 正解位置あり、trk に点あり（ヒット） -> 欠けではないので数えない
    # - Omen: 正解位置あり (0.40, 0.50)、found も unassigned も無し -> no_candidate (unassigned 無し)
    saved_trk = {
        (1, "Jett"): [(0.0, 0.10, 0.50, 1.0, "det")],
        (1, "Sova"): [(0.0, 0.12, 0.50, 1.0, "det"), (1.0, 0.12, 0.50, 1.0, "det")],
        (2, "Omen"): [(0.0, 0.40, 0.50, 1.0, "det"), (1.0, 0.40, 0.50, 1.0, "det")],
        (2, "Sage"): [(0.0, 0.60, 0.50, 1.0, "det"), (1.0, 0.60, 0.50, 1.0, "det")],
        (2, "Cypher"): [(0.0, 0.80, 0.50, 1.0, "det"), (1.0, 0.80, 0.50, 1.0, "det")],
    }
    trk = {
        (1, "Sova"): [(1.0, 0.12, 0.50, 0.9, "det")],
        (2, "Sage"): [(1.0, 0.60, 0.50, 0.9, "det")],
        (2, "Cypher"): [(1.0, 0.80, 0.50, 0.9, "det")],
    }
    frames = [
        {
            "round": 1,
            "t": 0.0,
            "found": [
                {"team": 1, "agent": "Sova", "x": 0.11, "y": 0.50, "score": 0.8},
                {"team": 2, "agent": "Sage", "x": 0.42, "y": 0.50, "score": 0.8},
                {"team": 2, "agent": "Cypher", "x": 0.81, "y": 0.50, "score": 0.8},
            ],
            "unassigned": [
                {"x": 0.61, "y": 0.50, "score": 0.4},
            ],
        },
        {"round": 1, "t": 1.0, "found": [], "unassigned": []},
    ]

    cst = TC._new_cause_stats()
    TC._score_causes_round(cst, trk, saved_trk, frames, players, deaths, icon_frac)

    assert cst["total_miss"] == 7  # t=0: 5人全員欠け, t=1: Jett(unk) + Omen(no_cand)
    assert cst["occluded"] == 2    # Jett t=0, Sova t=0
    assert cst["margin"] == 1      # Omen t=0
    assert cst["no_candidate"] == 2  # Sage t=0, Omen t=1
    assert cst["no_candidate_with_unassigned"] == 1  # Sage t=0
    assert cst["other"] == 1       # Cypher t=0
    assert cst["unknown"] == 1     # Jett t=1


def _write_det(root: Path, m: str, frames: list[dict], icon_frac: float = 0.04) -> None:
    d = root / m
    d.mkdir(parents=True, exist_ok=True)
    (d / "detections.json").write_text(
        json.dumps({"icon_frac": icon_frac, "frames": frames}),
        encoding="utf-8",
    )


def test_precision_sample_diff_seed_repro_and_missing_frames(tmp_path: Path):
    base_dir = tmp_path / "base"
    cand_dir = tmp_path / "cand"

    _write_det(base_dir, "ascent", [
        {"round": 1, "t": 0.0, "found": [{"team": 1, "agent": "Jett", "x": 0.2, "y": 0.5, "score": 0.8}]},
        {"round": 1, "t": 1.0, "found": []},
    ])
    _write_det(cand_dir, "ascent", [
        {"round": 1, "t": 0.0, "found": [
            {"team": 1, "agent": "Jett", "x": 0.2, "y": 0.5, "score": 0.8},
            {"team": 1, "agent": "Sova", "x": 0.25, "y": 0.5, "score": 0.72},
        ]},
        {"round": 1, "t": 1.0, "found": [
            {"team": 2, "agent": "Omen", "x": 0.7, "y": 0.5, "score": 0.65},
            {"team": 2, "agent": "Sage", "x": 0.8, "y": 0.5, "score": 0.61},
        ]},
    ])
    _write_det(base_dir, "haven", [])
    _write_det(cand_dir, "haven", [
        {"round": 2, "t": 5.0, "found": [
            {"team": 1, "agent": "Astra", "x": 0.5, "y": 0.5, "score": 0.70},
        ]},
    ])

    pop = PS.extract_diff_cases(base_dir, cand_dir)
    keys = [(c["map"], c["round"], c["t"], c["team"], c["agent"]) for c in pop]
    assert keys == [
        ("ascent", 1, 0, 1, "Sova"),
        ("ascent", 1, 1, 2, "Omen"),
        ("ascent", 1, 1, 2, "Sage"),
        ("haven", 2, 5, 1, "Astra"),
    ]
    # Sova の最寄り他検出は同じフレームの Jett
    assert pop[0]["nearest"][0]["agent"] == "Jett"

    # seed 再現性
    s1 = PS.sample_cases(pop, n=3, seed=20261203)
    s2 = PS.sample_cases(pop, n=3, seed=20261203)
    assert [(c["map"], c["round"], c["t"], c["agent"]) for c in s1] == [
        (c["map"], c["round"], c["t"], c["agent"]) for c in s2
    ]

    # フレーム画像が無くても落ちずに panel=None を記録し、classification.csv テンプレートを出す
    out_dir = tmp_path / "out"
    res = PS.run_sample(base_dir, cand_dir, out_dir, n=3, seed=20261203, frame_roots={})
    assert res["population_count"] == 4
    assert res["sample_count"] == 3
    assert all(c["panel"] is None for c in res["cases"])
    assert (out_dir / "cases.json").exists()
    assert (out_dir / "classification.csv").exists()
    assert len(res["contact_sheets"]) == 1
    assert (out_dir / "contact_00.png").exists()


def test_precision_aggregate_counts_and_invalid_verdict(tmp_path: Path):
    csv_path = tmp_path / "classification.csv"
    with csv_path.open("w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["id", "verdict", "note"])
        w.writerow(["case_000", "本物", ""])
        w.writerow(["case_001", "本物", "ok"])
        w.writerow(["case_002", "誤同定", "wrong agent"])
        w.writerow(["case_003", "偽位置", ""])
        w.writerow(["case_004", "重複", ""])
        w.writerow(["case_005", "", "unclassified"])

    json_out = tmp_path / "precision_summary.json"
    summary = PS.aggregate_classification(csv_path, json_out)
    assert summary["total_rows"] == 6
    assert summary["classified"] == 5
    assert summary["unclassified"] == 1
    assert summary["precision"] == 0.4
    assert summary["counts"] == {"本物": 2, "誤同定": 1, "偽位置": 1, "重複": 1}
    assert json_out.exists()

    bad_csv = tmp_path / "bad.csv"
    with bad_csv.open("w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["id", "verdict", "note"])
        w.writerow(["case_000", "不明", ""])
    with pytest.raises(ValueError):
        PS.aggregate_classification(bad_csv)


def test_visible_gt_integer_rounding_and_no_nearest_fallback():
    players = [(1, "Jett"), (1, "Sova")]
    # 両者とも t=0, 1, 2 生存
    deaths = {p: 3.0 for p in players}
    icon_frac = 0.04

    # Jett は t=1.4 (丸め->1) と t=1.6 (丸め->2) のみ点を持つ。
    # t=0 に丸まる点は無いため、t=0 は「最も近い点 (1.4)」ではなく判定不能になる。
    # Sova は t=0, 1, 2 すべてにあり、(0.11, 0.50) に居る。
    # Jett は t=1.4 で (0.10, 0.50) なので t=1 では Sova と距離 0.01 < 0.5D (遮蔽)、
    # t=1.6 で (0.80, 0.50) なので t=2 では Sova と距離 0.69 >= 1.0D (非遮蔽)。
    saved_trk = {
        (1, "Jett"): [(1.4, 0.10, 0.50, 1.0, "det"), (1.6, 0.80, 0.50, 1.0, "det")],
        (1, "Sova"): [(0.0, 0.11, 0.50, 1.0, "det"), (1.0, 0.11, 0.50, 1.0, "det"), (2.0, 0.11, 0.50, 1.0, "det")],
    }
    trk = {
        (1, "Jett"): [(0.0, 0.10, 0.50, 0.9, "det"), (1.0, 0.10, 0.50, 0.9, "det"), (2.0, 0.80, 0.50, 0.9, "det")],
        (1, "Sova"): [(0.0, 0.11, 0.50, 0.9, "det"), (1.0, 0.11, 0.50, 0.9, "det"), (2.0, 0.11, 0.50, 0.9, "det")],
    }

    vis = TC._new_visible_stats()
    TC._score_visible_round(vis, trk, saved_trk, players, deaths, icon_frac)

    assert vis["unknown"] == 1  # Jett t=0
    # k=0.5, k=1.0 ともに:
    # t=0: Sova のみ可視 (1件)
    # t=1: Jett と Sova が互いに遮蔽 (2件)
    # t=2: Jett と Sova が互いに非遮蔽 (2件)
    assert vis["0.5"]["vis_denom"] == 3
    assert vis["0.5"]["occ_denom"] == 2
    assert vis["1.0"]["vis_denom"] == 3
    assert vis["1.0"]["occ_denom"] == 2


def test_visible_occlusion_exact_kd_boundary_is_not_occluded():
    players = [(1, "Jett"), (1, "Sova"), (2, "Omen"), (2, "Sage")]
    deaths = {p: 1.0 for p in players}
    icon_frac = 0.0625  # 2 進表現で正確な値: 0.5D = 0.03125, 1.0D = 0.0625

    # Jett-Sova 間の距離 = 0.03125 == 0.5D (k=0.5 では未満でないので非遮蔽、k=1.0 では < 1.0D で遮蔽)
    # Omen-Sage 間の距離 = 0.0625 == 1.0D (k=0.5, k=1.0 ともに未満でないので非遮蔽)
    saved_trk = {
        (1, "Jett"): [(0.0, 0.25, 0.50, 1.0, "det")],
        (1, "Sova"): [(0.0, 0.28125, 0.50, 1.0, "det")],
        (2, "Omen"): [(0.0, 0.50, 0.50, 1.0, "det")],
        (2, "Sage"): [(0.0, 0.5625, 0.50, 1.0, "det")],
    }
    trk = {p: [(0.0, pts[0][1], pts[0][2], 0.9, "det")] for p, pts in saved_trk.items()}

    vis = TC._new_visible_stats()
    TC._score_visible_round(vis, trk, saved_trk, players, deaths, icon_frac)

    assert vis["unknown"] == 0
    assert vis["0.5"]["vis_denom"] == 4
    assert vis["0.5"]["occ_denom"] == 0
    assert vis["1.0"]["vis_denom"] == 2
    assert vis["1.0"]["occ_denom"] == 2


def test_visible_dead_player_is_not_counted_as_occluder():
    players = [(1, "Jett"), (1, "Sova")]
    # Jett は t=0, 1 生存; Sova は t=1 より前に死亡 (t=0 のみ生存)
    deaths = {(1, "Jett"): 2.0, (1, "Sova"): 1.0}
    icon_frac = 0.04

    # Sova の保存軌跡に t=1 の点が残っていても、t=1 で死亡済みなので遮蔽相手に数えない
    saved_trk = {
        (1, "Jett"): [(0.0, 0.10, 0.50, 1.0, "det"), (1.0, 0.10, 0.50, 1.0, "det")],
        (1, "Sova"): [(0.0, 0.10, 0.50, 1.0, "det"), (1.0, 0.10, 0.50, 1.0, "det")],
    }
    trk = {
        (1, "Jett"): [(0.0, 0.10, 0.50, 0.9, "det"), (1.0, 0.10, 0.50, 0.9, "det")],
        (1, "Sova"): [(0.0, 0.10, 0.50, 0.9, "det")],
    }

    vis = TC._new_visible_stats()
    TC._score_visible_round(vis, trk, saved_trk, players, deaths, icon_frac)

    assert vis["unknown"] == 0
    # t=0: Jett, Sova ともに生存で同位置 -> occ_denom=2
    # t=1: Jett のみ生存 (Sova は死亡済み) -> vis_denom=1
    assert vis["0.5"]["occ_denom"] == 2
    assert vis["0.5"]["vis_denom"] == 1
    assert vis["1.0"]["occ_denom"] == 2
    assert vis["1.0"]["vis_denom"] == 1


def test_precision_run_sample_refuses_overwrite_without_force_and_aggregate_writes_both_jsons(tmp_path: Path, monkeypatch):
    base_dir = tmp_path / "base"
    cand_dir = tmp_path / "cand"
    _write_det(base_dir, "ascent", [{"round": 1, "t": 0.0, "found": []}])
    _write_det(cand_dir, "ascent", [
        {"round": 1, "t": 0.0, "found": [{"team": 1, "agent": "Jett", "x": 0.2, "y": 0.5, "score": 0.8}]},
    ])

    out_dir = tmp_path / "out"
    out_dir.mkdir(parents=True, exist_ok=True)
    csv_path = out_dir / "classification.csv"
    csv_path.write_text("id,verdict,note\ncase_000,本物,keep me\n", encoding="utf-8")

    # force=False のときは上書きを拒否し、既存の記入済み CSV を保護する
    with pytest.raises(FileExistsError):
        PS.run_sample(base_dir, cand_dir, out_dir, n=1, frame_roots={})
    assert "keep me" in csv_path.read_text(encoding="utf-8")

    # --aggregate CLI で precision.json と precision_summary.json の両方が書かれる
    monkeypatch.setattr(sys, "argv", ["precision_sample.py", "--out", str(out_dir), "--aggregate"])
    PS.main()
    assert (out_dir / "precision.json").exists()
    assert (out_dir / "precision_summary.json").exists()
    assert json.loads((out_dir / "precision.json").read_text("utf-8")) == json.loads(
        (out_dir / "precision_summary.json").read_text("utf-8")
    )

    # force=True のときは上書きできる
    PS.run_sample(base_dir, cand_dir, out_dir, n=1, frame_roots={}, force=True)
    assert "keep me" not in csv_path.read_text(encoding="utf-8")

