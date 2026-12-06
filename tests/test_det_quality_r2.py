"""det-quality-r2 項目0（測定の前提整備）の単体テスト。"""
from __future__ import annotations

import cv2
import numpy as np

from tools import build_detections as BD
from tools import track_coverage as TC
from vreplay import agents as AG
from vreplay import tactics as TT
from vreplay import track as TR
from vreplay.walls import Walls


def _synthetic_mask_and_valid_mm(size: int = 120) -> tuple[np.ndarray, np.ndarray]:
    """_frame_matches_mask の条件を満たす正方形床マスクと白縁付きミニマップ画像を生成する。"""
    mask = np.zeros((size, size), dtype=bool)
    mask[20:100, 20:100] = True

    mm = np.full((size, size, 3), 20, dtype=np.uint8)
    # 床の縁（mask の境界上）に明るい白い細線（1px）を引く
    mm[20, 20:100] = (230, 230, 230)
    mm[99, 20:100] = (230, 230, 230)
    mm[20:100, 20] = (230, 230, 230)
    mm[20:100, 99] = (230, 230, 230)
    return mask, mm


def test_is_valid_minimap_frame_handles_edge_cases_and_valid_invalid():
    mask, valid_mm = _synthetic_mask_and_valid_mm()
    black_mm = np.zeros_like(valid_mm)

    assert TT.is_valid_minimap_frame(None, mask) is False
    assert TT.is_valid_minimap_frame(np.zeros((0, 0, 3), dtype=np.uint8), mask) is False
    assert TT.is_valid_minimap_frame(valid_mm, None) is True
    assert TT.is_valid_minimap_frame(valid_mm, np.ones((10, 10), dtype=bool)) is True

    assert TT.is_valid_minimap_frame(valid_mm, mask) is True
    assert TT.is_valid_minimap_frame(black_mm, mask) is False


def test_enrich_found_preserves_route_fields():
    enriched = BD._enrich_found([
        {
            "team": 1, "agent": "Jett", "x": 0.25, "y": 0.50,
            "score": 0.64, "margin": 0.04,
            "source": "face", "tier": "gray",
            "rescued": True, "margin_pass": 2, "over_cap": True,
        }
    ])
    assert len(enriched) == 1
    d = enriched[0]
    assert d["second_score"] == 0.60
    assert d["source"] == "face"
    assert d["tier"] == "gray"
    assert d["rescued"] is True
    assert d["margin_pass"] == 2
    assert d["over_cap"] is True


def test_generate_detections_records_valid_and_filters_invalid(monkeypatch):
    mask, valid_mm = _synthetic_mask_and_valid_mm()
    black_mm = np.zeros_like(valid_mm)

    called_imgs: list[bool] = []

    def fake_match(img, icons, agent_teams, ct, **kw):
        is_nonblack = bool(img.sum() > 0)
        called_imgs.append(is_nonblack)
        return [{
            "team": 1, "agent": "Jett", "x": 0.5, "y": 0.5,
            "score": 0.72, "margin": 0.12,
            "source": "ring", "tier": "primary",
            "rescued": False, "margin_pass": 1, "over_cap": False,
        }]

    monkeypatch.setattr(AG, "match", fake_match)

    frames = {1: [(0.0, valid_mm), (1.0, black_mm)]}
    cfg = {"tactics": {"agent_temporal": {"enabled": True, "window": 2.5, "strong": 0.66}}}
    dummy_icon = np.zeros((16, 16, 3), dtype=np.uint8)

    out_unfiltered = BD.generate_detections(
        frames, {1: ["Jett"], 2: []}, {"warm": 1, "cool": 2}, {"Jett": dummy_icon},
        cfg, mask=mask, filter_invalid=False,
    )
    assert len(out_unfiltered["frames"]) == 2
    assert out_unfiltered["frames"][0]["valid"] is True
    assert out_unfiltered["frames"][1]["valid"] is False
    assert len(out_unfiltered["frames"][1]["found"]) == 1
    assert False in called_imgs and True in called_imgs

    called_imgs.clear()
    out_filtered = BD.generate_detections(
        frames, {1: ["Jett"], 2: []}, {"warm": 1, "cool": 2}, {"Jett": dummy_icon},
        cfg, mask=mask, filter_invalid=True, force_temporal=True,
    )
    assert len(out_filtered["frames"]) == 2
    assert [f["t"] for f in out_filtered["frames"]] == [0.0, 1.0]
    assert out_filtered["frames"][0]["valid"] is True
    assert out_filtered["frames"][1]["valid"] is False
    assert out_filtered["frames"][1]["found"] == []
    assert out_filtered["frames"][1]["unassigned"] == []
    # filter_invalid=True 時は 1 周目も 2 周目も invalid フレームで AG.match を呼ばない
    assert all(called_imgs)


def test_track_coverage_invalid_ts_separate_accounting():
    players = [(1, "Jett"), (2, "Omen")]
    deaths = {(1, "Jett"): 3.0, (2, "Omen"): 3.0}  # t=0, 1, 2
    icon_frac = 0.04

    saved_trk = {
        (1, "Jett"): [(0.0, 0.2, 0.5, 1.0, "det"), (1.0, 0.2, 0.5, 1.0, "det"), (2.0, 0.2, 0.5, 1.0, "det")],
        (2, "Omen"): [(0.0, 0.8, 0.5, 1.0, "det"), (1.0, 0.8, 0.5, 1.0, "det"), (2.0, 0.8, 0.5, 1.0, "det")],
    }
    trk = {
        (1, "Jett"): [(0.0, 0.2, 0.5, 0.9, "det"), (1.0, 0.2, 0.5, 0.5, "interp"), (2.0, 0.2, 0.5, 0.9, "det")],
        # Omen は t=0 のみ det、t=1(invalid) と t=2(valid) が欠け
        (2, "Omen"): [(0.0, 0.8, 0.5, 0.9, "det")],
    }
    frames = [
        {"round": 1, "t": 0.0, "valid": True, "found": [], "unassigned": []},
        {"round": 1, "t": 1.0, "valid": False, "found": [], "unassigned": []},
        {"round": 1, "t": 2.0, "valid": True, "found": [], "unassigned": []},
    ]
    invalid_ts = {1}

    st = TC._new_stats()
    TC._score_round(st, trk, players, deaths, invalid_ts=invalid_ts)
    assert st["denom"] == 6
    assert st["det"] == 3
    assert st["any"] == 4
    assert st["invalid_frames"] == 1
    assert st["invalid_denom"] == 2
    assert st["invalid_det"] == 0
    assert st["invalid_any"] == 1  # Jett t=1 (interp)
    assert st["valid_denom"] == 4
    assert st["valid_det"] == 3
    assert st["valid_any"] == 3

    vis = TC._new_visible_stats()
    TC._score_visible_round(vis, trk, saved_trk, players, deaths, icon_frac, invalid_ts=invalid_ts)
    assert vis["invalid_frame"] == 2  # Jett t=1, Omen t=1
    assert vis["0.5"]["vis_denom"] == 4
    assert vis["0.5"]["vis_det"] == 3
    assert vis["0.5"]["vis_any"] == 3

    cst = TC._new_cause_stats()
    TC._score_causes_round(cst, trk, saved_trk, frames, players, deaths, icon_frac, invalid_ts=invalid_ts)
    assert cst["invalid_frame"] == 1  # Omen t=1
    assert cst["total_miss"] == 1     # Omen t=2 のみ
    assert cst["no_candidate"] == 1


def test_summarize_crosstab_counts_bands_sources_tiers_and_flags():
    frames = [
        {
            "round": 1,
            "t": 0.0,
            "found": [
                {"score": 0.55, "tier": "gray", "rescued": True},  # source 未指定 -> ring
                {"score": 0.60, "source": "ring", "tier": "primary", "margin_pass": 2},
                {"score": 0.64, "source": "face", "tier": "gray", "over_cap": True},
                {"score": 0.70, "source": "prior"},  # tier 未指定 -> primary
                {"score": 0.80, "source": "custom", "tier": "primary"},
            ],
        }
    ]
    ct = TC.summarize_crosstab(frames)
    assert ct["total"] == 5
    assert ct["by_band"] == {
        "<0.58": 1,
        "0.58-0.62": 1,
        "0.62-0.66": 1,
        "0.66-0.75": 1,
        ">=0.75": 1,
    }
    assert ct["by_source"] == {"ring": 2, "face": 1, "prior": 1, "custom": 1}
    assert ct["by_tier"] == {"primary": 3, "gray": 2}
    assert ct["by_flag"] == {"rescued": 1, "margin_pass_2": 1, "over_cap": 1}
    assert ct["table"]["<0.58"]["ring/gray"] == 1
    assert ct["table"]["0.58-0.62"]["ring/primary"] == 1
    assert ct["table"]["0.62-0.66"]["face/gray"] == 1
    assert ct["table"]["0.66-0.75"]["prior/primary"] == 1
    assert ct["table"][">=0.75"]["custom/primary"] == 1


def _high_density_noise_mm(size: int = 120) -> np.ndarray:
    """_outline の max_line_frac を超える高密度ノイズ画像（カットアウェイ模擬）を生成する。"""
    yy, xx = np.indices((size, size))
    checker = ((xx + yy) % 2 == 0).astype(np.uint8) * 255
    return np.stack([checker, checker, checker], axis=-1)


def test_agent_positions_skips_invalid_frames_and_caches_empty(monkeypatch):
    mask, valid_mm = _synthetic_mask_and_valid_mm()
    black_mm = np.zeros_like(valid_mm)
    noise_mm = _high_density_noise_mm()
    assert TT.is_valid_minimap_frame(valid_mm, mask) is True
    assert TT.is_valid_minimap_frame(black_mm, mask) is False
    assert TT.is_valid_minimap_frame(noise_mm, mask) is False

    called_ids: list[int] = []

    def fake_match(img, icons, agent_teams, ct, **kw):
        called_ids.append(id(img))
        return [{
            "team": 1, "agent": "Jett", "x": 0.5, "y": 0.5,
            "score": 0.72, "margin": 0.12,
            "source": "ring", "tier": "primary",
            "rescued": False, "margin_pass": 1, "over_cap": False,
        }]

    monkeypatch.setattr(AG, "match", fake_match)

    cfg = {"tactics": {"agent_temporal": {"enabled": True, "window": 2.5, "strong": 0.66}}}
    dummy_icon = np.zeros((16, 16, 3), dtype=np.uint8)
    placed = [{"name": "A Site", "super": "A", "x": 0.5, "y": 0.5}]
    keep = {
        (1, "1:40"): [
            (0.0, 10.0, valid_mm),
            (0.5, 10.5, black_mm),
            (1.0, 11.0, noise_mm),
        ]
    }
    round_tac = {1: {"start": 10.0, "end": 20.0, "side1": "攻撃"}}
    cache: dict = {}

    out = TT._agent_positions(
        cfg, {}, keep, {1: ["Jett"], 2: []}, {"warm": 1, "cool": 2},
        mask, None, placed, 1.0, 10.0, valid_mm.copy(),
        None, round_tac, None, icons={"Jett": dummy_icon}, cache=cache,
    )

    assert id(valid_mm) in called_ids
    assert id(black_mm) not in called_ids
    assert id(noise_mm) not in called_ids
    assert cache[id(black_mm)] == []
    assert cache[id(noise_mm)] == []
    assert len(cache[id(valid_mm)]) == 1
    assert out is not None and len(out["1"]["1:40"]) == 1


def test_agent_tracks_skips_invalid_frames_and_interpolates_gap(monkeypatch):
    mask, valid_mm_0 = _synthetic_mask_and_valid_mm()
    valid_mm_2 = valid_mm_0.copy()
    black_mm = np.zeros_like(valid_mm_0)
    noise_mm = _high_density_noise_mm()
    assert TT.is_valid_minimap_frame(black_mm, mask) is False
    assert TT.is_valid_minimap_frame(noise_mm, mask) is False

    called_ids: list[int] = []

    def fake_match(img, icons, agent_teams, ct, **kw):
        called_ids.append(id(img))
        x = 0.3 if img is valid_mm_0 else 0.7
        return [{
            "team": 1, "agent": "Jett", "x": x, "y": 0.5,
            "score": 0.72, "margin": 0.12,
            "source": "ring", "tier": "primary",
            "rescued": False, "margin_pass": 1, "over_cap": False,
        }]

    monkeypatch.setattr(AG, "match", fake_match)

    cfg = {"tactics": {"agent_temporal": {"enabled": True, "window": 2.5, "strong": 0.66}}}
    dummy_icon = np.zeros((16, 16, 3), dtype=np.uint8)
    placed = [{"name": "A Site", "super": "A", "x": 0.5, "y": 0.5}]
    keep_trk = {
        (1, 0): (0.0, 10.0, valid_mm_0),
        (1, 1): (0.0, 15.0, black_mm),
        (1, 2): (0.0, 20.0, valid_mm_2),
        (1, 3): (0.0, 25.0, noise_mm),
    }
    round_tac = {1: {"start": 10.0, "end": 25.0, "side1": "攻撃"}}
    # cache に無効フレームの ID が入っていても is_valid_minimap_frame で除外されること
    cache = {
        id(black_mm): [{
            "team": 1, "agent": "Jett", "x": 0.9, "y": 0.9,
            "score": 0.99, "margin": 0.2,
        }]
    }

    TT._agent_tracks(
        cfg, keep_trk, {}, {1: ["Jett"], 2: []}, {"warm": 1, "cool": 2},
        mask, None, placed, 1.0, valid_mm_0.copy(),
        round_tac, None, icons={"Jett": dummy_icon}, every=5.0,
        cache=cache, threads=1,
    )

    assert id(valid_mm_0) in called_ids
    assert id(valid_mm_2) in called_ids
    assert id(black_mm) not in called_ids
    assert id(noise_mm) not in called_ids

    pts = round_tac[1]["tracks"]["1"]["Jett"]
    by_e = {p[0]: p for p in pts}
    assert by_e[0.0][4] == "det"
    assert by_e[5.0][4] == "interp"
    assert by_e[5.0][1] == 0.5 and by_e[5.0][2] == 0.5
    assert by_e[10.0][4] == "det"


def test_interp_kind_records_all_five_kinds_and_matches_trajectory():
    # 1. backfill / interp_between / hold / pre_tp を TR.build(..., interp_kind=...) で検証
    frames = [
        (100.0, [{"team": 1, "agent": "Omen", "x": 0.2, "y": 0.5, "score": 0.9}]),
        (103.0, [{"team": 1, "agent": "Omen", "x": 0.8, "y": 0.5, "score": 0.9},
                 {"team": 1, "agent": "Jett", "x": 0.2, "y": 0.5, "score": 0.9}]),
        (107.0, [{"team": 1, "agent": "Jett", "x": 0.25, "y": 0.5, "score": 0.9}]),
    ]
    spawns = {"attack": (0.1, 0.5), "defense": (0.9, 0.5)}
    ults = {(1, "Omen"): [101.0]}

    trk_none = TR.build(
        frames, start=100.0, end=110.0, scale=1.0, every=1.0,
        ults=ults, spawns=spawns, attack_team=1, backfill_start=True,
    )
    ik: dict = {}
    trk_with = TR.build(
        frames, start=100.0, end=110.0, scale=1.0, every=1.0,
        ults=ults, spawns=spawns, attack_team=1, backfill_start=True,
        interp_kind=ik,
    )

    # interp_kind={} と interp_kind=None で出力軌跡が 100% 完全一致すること
    assert trk_with == trk_none

    # Jett: e=0.0, 1.0 が backfill, e=5.0 が interp_between, e=9.0, 10.0 が hold
    jett_kinds = ik[(1, "Jett")]
    assert jett_kinds[0.0] == "backfill"
    assert jett_kinds[1.0] == "backfill"
    assert jett_kinds[5.0] == "interp_between"
    assert jett_kinds[9.0] == "hold"
    assert jett_kinds[10.0] == "hold"

    # Omen: e=2.0 (t=102.0 < 103.0 - 0.5, near=103.0) が pre_tp
    omen_kinds = ik[(1, "Omen")]
    assert omen_kinds[2.0] == "pre_tp"

    # すべての "interp" 点が漏れなく interp_kind に含まれ、"det" / "tp" 点は含まれないこと
    for key, pts in trk_with.items():
        interp_es = {e for e, _x, _y, _c, s in pts if s == "interp"}
        non_interp_es = {e for e, _x, _y, _c, s in pts if s != "interp"}
        if interp_es:
            assert set(ik[key].keys()) == interp_es
        else:
            assert key not in ik
        assert set(ik.get(key, {}).keys()).isdisjoint(non_interp_es)

    # 2. outlier: drop_outliers(..., kinds=...) が外れ値置換時刻を "outlier" で上書き記録すること
    pts = [
        (100.0, 0.2, 0.5, 0.9, "det"),
        (105.0, 0.95, 0.5, 0.7, "interp"),
        (110.0, 0.22, 0.5, 0.9, "det"),
    ]
    kinds_out: dict = {105.0: "interp_between"}
    new_pts, fx = TR.drop_outliers(pts, reach=lambda dt: 0.05 * dt + 0.02, kinds=kinds_out)
    assert fx == [105.0]
    assert new_pts[1][4] == "interp"
    assert kinds_out[105.0] == "outlier"


def test_agent_tracks_saves_tracks_interp_kind_without_changing_tracks(monkeypatch):
    mask, valid_mm_0 = _synthetic_mask_and_valid_mm()
    valid_mm_2 = valid_mm_0.copy()
    black_mm = np.zeros_like(valid_mm_0)

    def fake_match(img, icons, agent_teams, ct, **kw):
        x = 0.3 if img is valid_mm_0 else 0.7
        return [{
            "team": 1, "agent": "Jett", "x": x, "y": 0.5,
            "score": 0.72, "margin": 0.12,
            "source": "ring", "tier": "primary",
            "rescued": False, "margin_pass": 1, "over_cap": False,
        }]

    monkeypatch.setattr(AG, "match", fake_match)

    cfg = {"tactics": {"agent_temporal": {"enabled": True, "window": 2.5, "strong": 0.66}}}
    dummy_icon = np.zeros((16, 16, 3), dtype=np.uint8)
    placed = [{"name": "A Site", "super": "A", "x": 0.5, "y": 0.5}]
    keep_trk = {
        (1, 0): (0.0, 10.0, valid_mm_0),
        (1, 1): (0.0, 15.0, black_mm),
        (1, 2): (0.0, 20.0, valid_mm_2),
    }
    round_tac = {1: {"start": 10.0, "end": 20.0, "side1": "攻撃"}}

    TT._agent_tracks(
        cfg, keep_trk, {}, {1: ["Jett"], 2: []}, {"warm": 1, "cool": 2},
        mask, None, placed, 1.0, valid_mm_0.copy(),
        round_tac, None, icons={"Jett": dummy_icon}, every=5.0,
        cache={}, threads=1,
    )

    pts = round_tac[1]["tracks"]["1"]["Jett"]
    assert all(len(p) == 7 for p in pts)
    interp_es = {p[0] for p in pts if p[4] == "interp"}
    assert interp_es == {5.0}
    assert round_tac[1]["tracks_interp_kind"] == {"1:Jett": {5.0: "interp_between"}}



# ---------------------------------------------------------------------------
# 項目5: 表示面の実装（score < 0.62 と interp を既定非表示、トグル/オプションで復元）
# ---------------------------------------------------------------------------


def test_agents_check_html_item5_toggle_and_filter(tmp_path, monkeypatch):
    import json
    from PIL import Image
    import tools.agents_check_html as ACH

    img_path = tmp_path / "r01_t00.png"
    Image.new("RGB", (64, 64), (20, 20, 20)).save(img_path)

    meta = {
        "frames": [{
            "file": img_path.name,
            "round": 1,
            "t": 0,
            "color_team": {"warm": 1, "cool": 2},
        }],
        "teams": {1: ["Jett", "Omen"], 2: ["Sova"]},
        "params": {},
        "icon_frac": 0.05,
    }
    (tmp_path / "meta.json").write_text(json.dumps(meta), encoding="utf-8")

    monkeypatch.setattr(ACH.E, "replay", lambda dump_dir, **params: [{
        "file": img_path.name,
        "round": 1,
        "t": 0,
        "found": [
            {"team": 1, "agent": "Jett", "x": 0.5, "y": 0.5, "score": 0.80, "source": "ring"},
            {"team": 1, "agent": "Omen", "x": 0.2, "y": 0.2, "score": 0.60, "source": "ring"},
            {"team": 2, "agent": "Sova", "x": 0.8, "y": 0.8, "score": 0.70, "source": "interp"},
        ],
        "rejected": [],
    }])

    html_v3, _ = ACH.build(str(tmp_path), {1: "T1", 2: "T2"}, "Test v3", None)
    assert 'id="showLowInterp"' in html_v3
    assert 'id="showLowInterp" checked' not in html_v3
    assert "isLowOrInterp" in html_v3
    assert "0.62" in html_v3
    assert 'p.src === "interp"' in html_v3

    html_v4, _ = ACH.build_blind([{"dir": str(tmp_path), "label": "g1", "team1": "T1", "team2": "T2"}], "Test v4", None)
    assert 'id="showLowInterp"' in html_v4
    assert 'id="showLowInterp" checked' not in html_v4
    assert "isLowOrInterp" in html_v4
    assert "0.62" in html_v4
    assert 'opt("showLowInterp").checked || !isLowOrInterp(p)' in html_v4


def test_render_match_gifs_item5_hide_and_dual_gifs(tmp_path, monkeypatch):
    import json
    import cv2
    from PIL import Image
    import tools.render_match_gifs as RMG

    assert RMG._is_hidden_low_interp({"x": 0.5, "y": 0.5, "score": 0.61}) is True
    assert RMG._is_hidden_low_interp({"x": 0.5, "y": 0.5, "score": 0.62}) is False
    assert RMG._is_hidden_low_interp({"x": 0.5, "y": 0.5, "score": 0.85, "src": "interp"}) is True
    assert RMG._is_hidden_low_interp({"x": 0.5, "y": 0.5, "score": 0.85, "temporal": "interp"}) is True
    assert RMG._is_hidden_low_interp({"x": 0.5, "y": 0.5, "score": 0.85, "interp_kind": "hold"}) is True

    # _draw_annotated_frame のテキスト集計（ATK:1 DEF:0 vs ATK:2 DEF:1）を確認
    texts_default = []
    texts_all = []
    orig_put_text = cv2.putText

    def spy_put_text(img, text, org, fontFace, fontScale, color, thickness=1, lineType=cv2.LINE_8, bottomLeftOrigin=False):
        if "ATK:" in str(text):
            texts_default.append(text)
        return orig_put_text(img, text, org, fontFace, fontScale, color, thickness, lineType, bottomLeftOrigin)

    frame = np.zeros((64, 64, 3), dtype=np.uint8)
    agents = [
        {"x": 0.5, "y": 0.5, "side": "ATK", "agent": "Jett", "score": 0.85},
        {"x": 0.3, "y": 0.3, "side": "ATK", "agent": "Omen", "score": 0.59},
        {"x": 0.7, "y": 0.7, "side": "DEF", "agent": "Sova", "score": 0.80, "temporal": "interp"},
    ]
    monkeypatch.setattr(cv2, "putText", spy_put_text)
    RMG._draw_annotated_frame(frame, "R01", 0, agents, [], [])
    assert texts_default == ["R01 #00 | ATK:1 DEF:0 Smk:0 Trp:0"]

    def spy_put_text_all(img, text, org, fontFace, fontScale, color, thickness=1, lineType=cv2.LINE_8, bottomLeftOrigin=False):
        if "ATK:" in str(text):
            texts_all.append(text)
        return orig_put_text(img, text, org, fontFace, fontScale, color, thickness, lineType, bottomLeftOrigin)

    monkeypatch.setattr(cv2, "putText", spy_put_text_all)
    RMG._draw_annotated_frame(frame, "R01", 0, agents, [], [], show_low_interp=True)
    assert texts_all == ["R01 #00 | ATK:2 DEF:1 Smk:0 Trp:0"]
    monkeypatch.setattr(cv2, "putText", orig_put_text)

    # render_match_gifs で r01_annotated.gif + r01_annotated_all.gif + gif_all_file + toggleLowInterp
    match_dir = tmp_path / "match"
    match_dir.mkdir()
    out_dir = tmp_path / "out"
    pil_frames = []
    for k in range(4):
        arr = np.full((120, 120, 3), 40, dtype=np.uint8)
        cv2.circle(arr, (40 + k * 4, 50), 4, (255, 0, 0), -1)
        cv2.circle(arr, (80 - k * 4, 70), 4, (0, 200, 255), -1)
        pil_frames.append(Image.fromarray(arr))
    pil_frames[0].save(match_dir / "r01_minimap.gif", save_all=True, append_images=pil_frames[1:], duration=100, loop=0)

    monkeypatch.setattr(RMG.YO, "load_session", lambda *a, **kw: None)
    summary = RMG.render_match_gifs(match_dir, out_dir, step_frames=1, icon_cache_dir=tmp_path / "cache")
    assert (out_dir / "r01_annotated.gif").exists()
    assert (out_dir / "r01_annotated_all.gif").exists()
    assert summary["rounds"][0]["gif_all_file"] == "r01_annotated_all.gif"

    disk_summary = json.loads((out_dir / "match_summary.json").read_text(encoding="utf-8"))
    assert disk_summary["rounds"][0]["gif_all_file"] == "r01_annotated_all.gif"

    index_html = (out_dir / "index.html").read_text(encoding="utf-8")
    assert "id='toggleLowInterp'" in index_html
    assert "id='toggleLowInterp' checked" not in index_html
    assert "data-default-src='r01_annotated.gif'" in index_html
    assert "data-all-src='r01_annotated_all.gif'" in index_html


def test_build_playbook_html_item5_toggle_and_chips():
    import tools.build_playbook_html as BPH

    data = {
        "map_name": "Ascent",
        "team": "T1",
        "side": "ATK",
        "matches_count": 1,
        "matches": [{"match_id": "m1", "match_label": "M1", "rounds_count": 1, "wins": 1, "losses": 0}],
        "total_rounds": 1,
        "wins": 1,
        "losses": 0,
        "rounds": [{
            "match_id": "m1",
            "match_label": "M1",
            "round": "R01",
            "round_num": 1,
            "win": True,
            "buy_cat": "フル",
            "buy_self": "フルバイ",
            "buy_opp": "フルバイ",
            "formation": "3-2",
            "final_tendency": "A 攻め",
            "tags": ["a_main"],
            "opening_agents": [
                {"agent": "Jett", "callout": "A Main", "macro": "A", "score": 0.85},
                {"agent": "Omen", "callout": "Mid", "macro": "B", "score": 0.59},
                {"agent": "Sova", "callout": "B Main", "macro": "B", "score": 0.78, "src": "interp"},
            ],
            "first_smoke": None,
            "raw_gif_file": "r01_raw.gif",
            "gif_file": "r01_annotated.gif",
            "gif_all_file": "r01_annotated_all.gif",
        }],
    }
    out_html = BPH.render_playbook_html(data)
    assert 'id="toggleLowInterp"' in out_html
    assert 'id="toggleLowInterp" checked' not in out_html
    assert "low-interp-chip low-interp-hidden" in out_html
    assert "data-low-interp='1'" in out_html
    assert "data-default-src='r01_annotated.gif'" in out_html
    assert "data-all-src='r01_annotated_all.gif'" in out_html


def test_board_img_item5_hide_and_restore():
    import vreplay.board_img as BI

    # from_tracks: <0.62, "interp", tracks_interp_kind ("1:Fade" / "interp"), および文字列 "x" の安全処理
    r_tracks = {
        "plant_e": 30.0,
        "tracks": {
            "Jett": [(10.0, 0.2, 0.2, 0.85, "det"), (30.0, 0.3, 0.3, 0.80, "det")],
            "Sova": [(10.0, 0.4, 0.4, "x", "det"), (30.0, 0.5, 0.5, "x", "det")],
            "Omen": [(10.0, 0.6, 0.6, 0.85, "det"), (30.0, 0.7, 0.7, 0.55, "det")],  # 1点しか残らず除外
            "Viper": [(10.0, 0.1, 0.1, 0.80, "det"), (30.0, 0.2, 0.2, 0.80, "interp")],  # 1点しか残らず除外
            "Fade": [(10.0, 0.8, 0.8, 0.80, "det"), (30.0, 0.9, 0.9, 0.80)],
        },
        "tracks_interp_kind": {"1:Fade": {30.0: "interp"}},
    }
    res_def = BI.from_tracks(r_tracks, k=2, start=10.0)
    assert res_def is None  # 有効点 >= 2 が Jett と Sova の 2 人だけになるため None

    res_arg = BI.from_tracks(r_tracks, k=2, start=10.0, show_low_interp=True)
    assert res_arg is not None
    assert {d["label"] for d in res_arg["dots"]} == {"Jett", "Sova", "Omen", "Viper", "Fade"}

    res_cfg = BI.from_tracks(r_tracks, k=2, start=10.0, cfg={"display": {"show_low_interp": True}})
    assert res_cfg is not None
    assert len(res_cfg["dots"]) == 5

    # from_round: 4-tuple / 5-tuple と文字列 "x" スコア
    r_round = {
        "agents": {
            "1:30": [("Jett", 0.2, 0.2, 0.85, "det"), ("Sova", 0.3, 0.3, "x"), ("Omen", 0.4, 0.4, 0.50)],
            "1:15": [("Jett", 0.25, 0.25, 0.85, "det"), ("Sova", 0.35, 0.35, "x"), ("Omen", 0.45, 0.45, 0.80, "interp")],
        }
    }
    fr_def = BI.from_round(r_round)
    assert fr_def is None  # Omen が両時刻で隠れ、残りが 2 人のため None

    fr_all = BI.from_round(r_round, show_low_interp=True)
    assert fr_all is not None
    assert {d["label"] for d in fr_all["dots"]} == {"Jett", "Sova", "Omen"}


def test_playbook_v5_positions_at_item5_hide_and_restore():
    import vreplay.playbook_v5 as PV5

    item = {
        "r": {
            "tracks": {
                "Jett": [(10.0, 0.2, 0.2, 0.85, "det")],
                "Omen": [(10.0, 0.4, 0.4, 0.58, "det")],
                "Sova": [(10.0, 0.6, 0.6, 0.80, "interp")],
                "Viper": [(10.0, 0.7, 0.7, "x", "det")],
                "Fade": [(10.0, 0.8, 0.8, 0.82, "det")],
            },
            "tracks_interp_kind": {"Fade": {10.0: "backfill"}},
        }
    }
    def_dots = PV5._positions_at(item, None, 10.0)
    assert {d["label"] for d in def_dots} == {"Jett", "Viper"}

    arg_dots = PV5._positions_at(item, None, 10.0, show_low_interp=True)
    assert {d["label"] for d in arg_dots} == {"Jett", "Omen", "Sova", "Viper", "Fade"}

    cfg_dots = PV5._positions_at(item, None, 10.0, cfg={"display": {"show_low_interp": True}})
    assert {d["label"] for d in cfg_dots} == {"Jett", "Omen", "Sova", "Viper", "Fade"}


def test_is_valid_minimap_frame_strict_shape():
    mask = np.ones((20, 20), dtype=bool)
    small = np.zeros((10, 10, 3), dtype=np.uint8)
    assert TT.is_valid_minimap_frame(small, mask, strict_shape=False) is True
    assert TT.is_valid_minimap_frame(small, mask, strict_shape=True) is False
    outline_small = np.zeros((10, 10), dtype=bool)
    assert TT.is_valid_minimap_frame(None, mask, outline=outline_small, strict_shape=False) is True
    assert TT.is_valid_minimap_frame(None, mask, outline=outline_small, strict_shape=True) is False


def test_board_img_from_tracks_none_pts_with_show_low_interp():
    import vreplay.board_img as BI

    r_tracks = {
        "plant_e": 30.0,
        "tracks": {
            "A": None,
            "Jett": [(10.0, 0.2, 0.2, 0.85, "det"), (30.0, 0.3, 0.3, 0.80, "det")],
            "Sova": [(10.0, 0.4, 0.4, 0.85, "det"), (30.0, 0.5, 0.5, 0.80, "det")],
            "Omen": [(10.0, 0.6, 0.6, 0.85, "det"), (30.0, 0.7, 0.7, 0.80, "det")],
        },
    }
    res = BI.from_tracks(r_tracks, k=2, start=10.0, show_low_interp=True)
    assert res is not None
    assert {d["label"] for d in res["dots"]} == {"Jett", "Sova", "Omen"}


def test_playbook_v5_positions_at_skips_distant_det_when_hidden_and_supports_team_agent_key():
    import vreplay.playbook_v5 as PV5

    item = {
        "r": {
            "no": 1,
            "tracks": {
                # t=30 では interp（または <0.62）のみで、最寄りの det は 20s 離れた t=10
                "Jett": [(10.0, 0.2, 0.2, 0.85, "det"), (30.0, 0.4, 0.4, 0.80)],
                "Omen": [(10.0, 0.5, 0.5, 0.85, "det"), (30.0, 0.6, 0.6, 0.50, "det")],
                "Sova": [(30.0, 0.8, 0.8, 0.85, "det")],
            },
            "tracks_interp_kind": {"1:Jett": {30.0: "interp"}},
        }
    }
    hidden = PV5._positions_at(item, None, 30.0, show_low_interp=False)
    assert {d["label"] for d in hidden} == {"Sova"}

    shown = PV5._positions_at(item, None, 30.0, show_low_interp=True)
    assert {d["label"] for d in shown} == {"Jett", "Omen", "Sova"}


def test_agents_check_html_blind_export_records_show_low_interp_and_min_score():
    from tools import agents_check_html as ACH

    tpl = ACH.BLIND_TEMPLATE
    assert "show_low_interp: opt(\"showLowInterp\").checked" in tpl
    assert "min_score: 0.62" in tpl


def test_backfill_start_caps_spawn_window_when_unreachable_or_wall_blocked():
    walk = np.zeros((100, 100), dtype=bool)
    walk[10:30, 10:30] = True
    walk[10:30, 70:90] = True
    walls = Walls(walk, tol_px=0)

    pts = [(10.0, 0.8, 0.2, 0.9, "det")]
    times = [float(i) for i in range(11)]
    out = TR._backfill_start(
        pts, times, 0.0, (0.2, 0.2), lambda dt: 0.2 * dt, 1.0, walls,
        spawn_window=8.0, max_gap=12.0,
    )
    by_t = {p[0]: p for p in out}
    assert sorted(by_t) == [0.0, 1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0, 10.0]
    assert 9.0 not in by_t
    for t in range(9):
        assert by_t[float(t)][1:3] == (0.2, 0.2)
        assert by_t[float(t)][4] == "interp"


def test_backfill_start_caps_spawn_window_when_dt_exceeds_max_gap():
    # t1=20.0 (dt > 12.0), 到達可能距離でも max_gap 超えなら 0..8s のみスポーン固定補完
    # t=17..19 の既存 hold 点は残し、t=9..16 は空にする
    pts = [
        (17.0, 0.35, 0.5, 0.68, "interp"),
        (18.0, 0.35, 0.5, 0.68, "interp"),
        (19.0, 0.35, 0.5, 0.68, "interp"),
        (20.0, 0.35, 0.5, 0.9, "det"),
    ]
    times = [float(i) for i in range(21)]
    out = TR._backfill_start(
        pts, times, 0.0, (0.2, 0.5), lambda dt: 0.1 * dt, 1.0, None,
        spawn_window=8.0, max_gap=12.0,
    )
    by_t = {p[0]: p for p in out}
    assert sorted(by_t) == [0.0, 1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0, 17.0, 18.0, 19.0, 20.0]
    for t in range(9):
        assert by_t[float(t)][1:3] == (0.2, 0.5)
        assert by_t[float(t)][4] == "interp"
    for t in (17.0, 18.0, 19.0):
        assert by_t[t][1:3] == (0.35, 0.5)


def test_backfill_start_snaps_off_floor_spawn_to_nearest_floor():
    walk = np.zeros((100, 100), dtype=bool)
    walk[0:80, 0:100] = True  # y < 0.80 のみ床
    walls = Walls(walk, tol_px=0)
    own_sp = (0.10, 0.90)
    assert walls.on_floor(own_sp) is False

    pts = [(5.0, 0.20, 0.50, 0.9, "det")]
    times = [float(i) for i in range(6)]
    out = TR._backfill_start(
        pts, times, 0.0, own_sp, lambda dt: 0.2 * dt, 1.0, walls,
        spawn_window=8.0, max_gap=12.0,
    )
    interp_pts = [p for p in out if p[4] == "interp"]
    assert len(interp_pts) == 5
    for _, x, y, _, _ in interp_pts:
        assert walls.on_floor((x, y)) is True
    # t=0.0 は最寄り床画素 (x=10, y=79) の中心へ補正される
    assert abs(interp_pts[0][1] - 0.105) < 1e-6
    assert abs(interp_pts[0][2] - 0.795) < 1e-6


def _synth_icon(seed: int) -> np.ndarray:
    rng = np.random.default_rng(seed)
    img = np.zeros((64, 64, 3), np.uint8)
    for _ in range(6):
        c = tuple(int(v) for v in rng.integers(30, 255, 3))
        cv2.circle(img, tuple(int(v) for v in rng.integers(10, 54, 2)), int(rng.integers(6, 16)), c, -1)
    return img


def _stamp_agent(img: np.ndarray, icon: np.ndarray, x: float, y: float,
                 color: str | None = "warm", frac: float = 0.058, blend: float = 1.0) -> None:
    H, W = img.shape[:2]
    D = int(frac * H)
    t = cv2.resize(icon, (D, D))
    m = np.zeros((D, D), np.uint8)
    cv2.circle(m, (D // 2, D // 2), D // 2 - 1, 255, -1)
    x0, y0 = int(x * W) - D // 2, int(y * H) - D // 2
    roi = img[y0:y0 + D, x0:x0 + D]
    if blend < 1.0:
        blended = np.clip(roi.astype(np.float32) * (1.0 - blend) + t.astype(np.float32) * blend, 0, 255).astype(np.uint8)
        roi[m > 0] = blended[m > 0]
    else:
        roi[m > 0] = t[m > 0]
    if color is not None:
        rim = {"warm": (40, 40, 230), "cool": (200, 190, 30), "yellow": (40, 220, 235)}[color]
        cv2.circle(img, (int(x * W), int(y * H)), int(D * 0.52), rim, 3)


def test_filter_static_and_match_drops_static_pattern_and_records_debug():
    sova = _synth_icon(10)
    jett = _synth_icon(11)
    icons = {"Sova": sova, "Jett": jett}
    teams = {1: ["Sova"], 2: ["Jett"]}

    bg = np.full((400, 400, 3), 70, np.uint8)
    # 背景にのみ存在する静止模様（一部を背景色で欠損させて score < 0.66 の低スコア誤検出を模擬）
    _stamp_agent(bg, sova, 0.25, 0.25, color="warm")
    bg[102:112, 88:112] = 70

    img = bg.copy()
    # 本物アイコン（背景には無い動くアイコン）
    _stamp_agent(img, jett, 0.70, 0.70, color="cool")

    # AG.match 内で filter_static が静止模様を落とし、debug に reason="static" が記録されること
    dbg: list[dict] = []
    found = AG.match(
        img, icons, teams, {"warm": 1, "cool": 2},
        thr=0.45, background=bg, bg_mode="flag", debug=dbg, elapsed=20.0,
    )
    agents_kept = {(e["team"], e["agent"]) for e in found}
    assert (2, "Jett") in agents_kept
    assert (1, "Sova") not in agents_kept
    assert any(d.get("reason") == "static" and d.get("agent") == "Sova" for d in dbg)

    # score < static_max_score (0.66) の通常検出も filter_static で落ちること
    D = 0.058 * 400
    cands = [
        {"team": 1, "agent": "Sova", "x": 0.25, "y": 0.25, "score": 0.62, "rim": "warm", "ring": 0.5},
        {"team": 2, "agent": "Jett", "x": 0.70, "y": 0.70, "score": 0.62, "rim": "cool", "ring": 0.5},
    ]
    kept, lost = AG.filter_static(img, bg, cands, icons, D, elapsed=20.0)
    assert [e["agent"] for e in kept] == ["Jett"]
    assert [e["agent"] for e in lost] == ["Sova"]


def test_filter_static_spawn_window_guard_and_expiry():
    sova = _synth_icon(20)
    icons = {"Sova": sova}
    bg = np.full((400, 400, 3), 70, np.uint8)
    # Sunset (0.623, 0.944) 相当の静止模様、攻撃スポーン (0.55, 0.90) から距離約 0.085 <= 0.12
    _stamp_agent(bg, sova, 0.623, 0.944, color="warm")
    img = bg.copy()
    D = 0.058 * 400
    spawns = {"attack": (0.55, 0.90), "defense": (0.50, 0.10)}
    cands = [{"team": 1, "agent": "Sova", "x": 0.623, "y": 0.944, "score": 0.62, "rim": "warm"}]

    # elapsed <= spawn_window かつスポーン半径内 -> ガードが効いて残る
    kept_early, lost_early = AG.filter_static(
        img, bg, cands, icons, D, elapsed=5.0, spawn_window=8.0, spawns=spawns, spawn_radius=0.12,
    )
    assert len(kept_early) == 1 and lost_early == []

    # elapsed > spawn_window -> スポーン付近でも静止模様として除外される
    kept_late, lost_late = AG.filter_static(
        img, bg, cands, icons, D, elapsed=12.0, spawn_window=8.0, spawns=spawns, spawn_radius=0.12,
    )
    assert kept_late == [] and len(lost_late) == 1


def test_filter_static_empty_spawns_window_guard():
    sova = _synth_icon(20)
    icons = {"Sova": sova}
    bg = np.full((400, 400, 3), 70, np.uint8)
    _stamp_agent(bg, sova, 0.623, 0.944, color="warm")
    img = bg.copy()
    D = 0.058 * 400
    cands = [{"team": 1, "agent": "Sova", "x": 0.623, "y": 0.944, "score": 0.62, "rim": "warm"}]

    # spawns が空 dict のときも、開幕窓内なら静止模様として落とさない
    kept_early, lost_early = AG.filter_static(
        img, bg, cands, icons, D, elapsed=5.0, spawn_window=8.0, spawns={}, spawn_radius=0.12,
    )
    assert len(kept_early) == 1 and lost_early == []

    # 窓を過ぎたら spawns が空でも静止模様として除外される
    kept_late, lost_late = AG.filter_static(
        img, bg, cands, icons, D, elapsed=12.0, spawn_window=8.0, spawns={}, spawn_radius=0.12,
    )
    assert kept_late == [] and len(lost_late) == 1


def test_filter_static_disabled_when_background_is_none():
    sova = _synth_icon(30)
    icons = {"Sova": sova}
    img = np.full((400, 400, 3), 70, np.uint8)
    _stamp_agent(img, sova, 0.5, 0.5, color="warm")
    cands = [{"team": 1, "agent": "Sova", "x": 0.5, "y": 0.5, "score": 0.60, "rim": "warm"}]

    kept, lost = AG.filter_static(img, None, cands, icons, 0.058 * 400, elapsed=20.0)
    assert kept == cands
    assert lost == []

    dbg: list[dict] = []
    found = AG.match(
        img, icons, {1: ["Sova"], 2: []}, {"warm": 1, "cool": 2},
        background=None, debug=dbg, elapsed=20.0,
    )
    assert len(found) == 1
    assert not any(d.get("reason") == "static" for d in dbg)


def test_filter_static_default_static_diff_is_0_04(monkeypatch):
    import inspect

    assert inspect.signature(AG.match).parameters["static_diff"].default == 0.04
    assert inspect.signature(AG.filter_static).parameters["static_diff"].default == 0.04

    bg = np.full((100, 100, 3), 70, np.uint8)
    img = bg.copy()
    icons = {"Sova": _synth_icon(31)}
    monkeypatch.setattr(AG, "_face_score", lambda *args, **kwargs: 0.56)

    cands = [
        # score - bs = 0.58 - 0.56 = 0.02 <= 0.04 -> 静止模様として除外
        {"team": 1, "agent": "Sova", "x": 0.3, "y": 0.3, "score": 0.58, "rim": "warm"},
        # score - bs = 0.62 - 0.56 = 0.06 > 0.04 -> 既定値 0.04 では残る
        {"team": 1, "agent": "Sova", "x": 0.7, "y": 0.7, "score": 0.62, "rim": "warm"},
    ]
    kept, lost = AG.filter_static(img, bg, cands, icons, 20.0, elapsed=20.0)
    assert [e["x"] for e in kept] == [0.7]
    assert [e["x"] for e in lost] == [0.3]
