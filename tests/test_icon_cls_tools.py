"""Offline tests for tools/train_icon_cls.py, tools/eval_icon_cls.py and tools/pack_icon_train_assets.py."""
from __future__ import annotations

import csv
import json
import sys
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageDraw

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "tools"))

import eval_icon_cls as EV  # noqa: E402
import gen_icon_dataset as GEN  # noqa: E402
import pack_icon_train_assets as PACK  # noqa: E402
import train_icon_cls as TR  # noqa: E402


def _dummy_assets(root: Path, n_icons: int = 3) -> tuple[Path, Path]:
    icons, bgs = root / "icons", root / "bgs"
    icons.mkdir(exist_ok=True)
    bgs.mkdir(exist_ok=True)
    names = ["jett", "kayo", "sova", "omen"][:n_icons]
    for i, n in enumerate(names):
        im = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
        ImageDraw.Draw(im).ellipse((4, 4, 60, 60), fill=(40 + 60 * i, 90, 200 - 40 * i, 255))
        im.save(icons / f"{n}.png")
    for i, rgb in enumerate(((45, 55, 65), (85, 90, 80))):
        Image.new("RGB", (96, 96), rgb).save(bgs / f"haven_{i}.png")
    return icons, bgs


class _DummyBackend:
    """Deterministic numpy-only backend for offline eval_icon_cls tests without torch."""

    def __init__(self, num_classes: int = TR.NUM_CLASSES) -> None:
        self.num_classes = num_classes

    def logits(self, x_uint8: np.ndarray) -> np.ndarray:
        n = len(x_uint8)
        out = np.zeros((n, self.num_classes), dtype=np.float32)
        for i in range(n):
            out[i, i % self.num_classes] = 2.0
        return out


def test_norm_name_matches_vreplay_agents_norm() -> None:
    from vreplay import agents as AG

    for s in ("KAY/O", "Kayo", "kayo.png", "Jett", "", None):
        assert TR.norm_name(s) == AG._norm(s) == EV.norm_name(s)
    assert TR.norm_name("KAY/O") == "kayo"


def test_model_contract_and_size() -> None:
    torch = pytest.importorskip("torch")

    model = TR.build_model()
    assert TR.count_params(model) < 1_000_000
    out = model(torch.rand(4, 3, 32, 32))
    assert tuple(out.shape) == (4, 30)


def test_random_erase_only_erases_and_never_flips() -> None:
    torch = pytest.importorskip("torch")

    gen = torch.Generator().manual_seed(0)
    x = torch.rand(64, 3, 32, 32, generator=gen)
    assert torch.equal(TR.random_erase(x, gen, prob=0.0), x)
    y = TR.random_erase(x, gen, prob=1.0)
    changed = (y != x).flatten(1).any(1)
    assert changed.float().mean() > 0.9
    frac = (y != x).float().mean().item()
    assert 0.01 < frac < 0.2  # small patches, not whole-image replacement


def test_load_synthetic_drops_low_visibility_and_maps_classes(tmp_path: Path, monkeypatch) -> None:
    icons, bgs = _dummy_assets(tmp_path)
    monkeypatch.setattr(GEN, "PROB_OVERLAP", 1.0)
    out = tmp_path / "ds"
    GEN.generate_dataset(icons, bgs, out, per_class=60, seed=11, ring_colors=GEN.parse_ring_colors(GEN.DEFAULT_RING_COLORS))
    classes = sorted(TR.norm_name(p.stem) for p in icons.glob("*.png"))
    with (out / "metadata.csv").open(encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    expect_drop = sum(float(r["main_visible_ratio"]) < TR.MIN_VISIBLE_RATIO for r in rows)
    x, y, st = TR.load_synthetic(out, classes)
    assert st["dropped_low_visibility"] == expect_drop
    assert len(x) == len(y) == len(rows) - expect_drop
    assert x.shape[1:] == (32, 32, 3) and x.dtype == np.uint8
    assert set(y.tolist()) <= set(range(len(classes)))
    x_all, _, st_all = TR.load_synthetic(out, classes, min_visible=0.0)
    assert st_all["dropped_low_visibility"] == 0 and len(x_all) == len(rows)


def test_check_manifest_rejects_forbidden_backgrounds(tmp_path: Path) -> None:
    icons, bgs = _dummy_assets(tmp_path)
    GEN.generate_dataset(icons, bgs, tmp_path / "ok", per_class=4, seed=1, ring_colors=GEN.parse_ring_colors(GEN.DEFAULT_RING_COLORS))
    manifest = TR.check_manifest(tmp_path / "ok" / "manifest.json")
    assert manifest["forbidden_found"] == []

    bad = json.loads((tmp_path / "ok" / "manifest.json").read_text("utf-8"))
    bad["forbidden_found"] = ["summit_uv.png"]
    bad_path = tmp_path / "bad.json"
    bad_path.write_text(json.dumps(bad), encoding="utf-8")
    with pytest.raises(SystemExit):
        TR.check_manifest(bad_path)

    bad["forbidden_found"] = []
    bad["backgrounds"].append({"name": "ascent_uv.png"})
    bad_path.write_text(json.dumps(bad), encoding="utf-8")
    with pytest.raises(SystemExit):
        TR.check_manifest(bad_path)

    weak = {"forbidden_found": [], "forbidden_tokens": [], "backgrounds": [{"name": "a.png"}]}
    bad_path.write_text(json.dumps(weak), encoding="utf-8")
    with pytest.raises(SystemExit):
        TR.check_manifest(bad_path)


def test_temperature_fit_softens_overconfident_logits() -> None:
    rng = np.random.default_rng(0)
    labels = rng.integers(0, 30, size=2000)
    logits = rng.normal(0, 1, size=(2000, 30))
    wrong = rng.random(2000) < 0.3  # 30% of the time the confident class is wrong
    target = np.where(wrong, (labels + 1) % 30, labels)
    logits[np.arange(2000), target] += 12.0
    temp, nll = TR.fit_temperature(logits, labels)
    assert temp > 1.5
    assert nll["nll_after"] < nll["nll_before"]


def test_smoke_test_runs_end_to_end(capsys) -> None:
    pytest.importorskip("torch")
    assert TR.main(["--smoke-test", "--seed", "42"]) == 0
    assert "SMOKE TEST PASSED" in capsys.readouterr().out


def test_masked_probs_ece_pairs_and_auc() -> None:
    row = np.array([5.0, 4.0, 3.0, 9.0])
    p = EV.masked_probs(row, [0, 1, 2], temperature=1.0)
    assert p[3] == 0.0 and abs(p.sum() - 1.0) < 1e-9 and p.argmax() == 0

    probs = np.array([[0.9, 0.1], [0.2, 0.8]])
    m = EV.ece_nll(probs, np.array([0, 1]))
    assert 0.0 <= m["ece"] <= 0.25 and m["nll"] > 0

    classes = ["fade", "chamber", "neon", "yoru", "sova", "astra"]
    pred = np.array([1, 0, 3, 5])
    labels = np.array([0, 1, 0, 3])
    pc = EV.pair_confusions(pred, labels, classes)
    assert pc["fade<->chamber"] == 2 and pc["astra<->yoru"] == 1 and pc["fade<->yoru"] == 1 and pc["sova<->chamber"] == 0

    assert EV.auc_pos_vs_neg(np.array([0.9, 0.8]), np.array([0.1, 0.2])) == 1.0
    assert EV.auc_pos_vs_neg(np.array([0.5]), np.array([0.5])) == 0.5


def test_eval_synthetic_and_negatives_pipeline_offline(tmp_path: Path) -> None:
    icons, bgs = _dummy_assets(tmp_path, n_icons=3)
    ds = tmp_path / "hold"
    GEN.generate_dataset(icons, bgs, ds, per_class=12, seed=5, ring_colors=GEN.parse_ring_colors(GEN.DEFAULT_RING_COLORS))
    classes = sorted(TR.norm_name(p.stem) for p in icons.glob("*.png"))
    meta = {"classes": classes + [f"pad{i}" for i in range(TR.NUM_CLASSES - len(classes))], "temperature": 1.5}
    backend = _DummyBackend()
    res = EV.eval_synthetic(backend, meta, ds)
    assert res["n"] == 36 and 0.0 <= res["macro_acc"] <= 1.0
    assert "ring_yellow" in res["strata"] or "ring_green" in res["strata"]
    assert len(res["confusion"]["matrix"]) == TR.NUM_CLASSES

    neg = EV.background_negatives(bgs, 8, seed=1)
    out = EV.eval_negatives(backend, meta, neg, np.random.default_rng(0).normal(size=(10, 30)))
    assert out["n"] == 8 and "p50" in out["max_prob_metaT"] and out["auc_max_prob_pos_vs_neg"] is not None


def test_eval_synthetic_pipeline_with_torch_backend(tmp_path: Path) -> None:
    torch = pytest.importorskip("torch")

    icons, bgs = _dummy_assets(tmp_path, n_icons=3)
    ds = tmp_path / "hold"
    GEN.generate_dataset(icons, bgs, ds, per_class=12, seed=5, ring_colors=GEN.parse_ring_colors(GEN.DEFAULT_RING_COLORS))
    model = TR.build_model(num_classes=TR.NUM_CLASSES)
    ckpt = tmp_path / "icon_cls.pt"
    torch.save(model.state_dict(), ckpt)
    classes = sorted(TR.norm_name(p.stem) for p in icons.glob("*.png"))
    meta = {"classes": classes + [f"pad{i}" for i in range(TR.NUM_CLASSES - len(classes))], "temperature": 1.5}
    res = EV.eval_synthetic(EV.TorchBackend(ckpt), meta, ds)
    assert res["n"] == 36 and 0.0 <= res["macro_acc"] <= 1.0
    assert "ring_yellow" in res["strata"] or "ring_green" in res["strata"]
    assert len(res["confusion"]["matrix"]) == TR.NUM_CLASSES

    neg = EV.background_negatives(bgs, 8, seed=1)
    out = EV.eval_negatives(EV.TorchBackend(ckpt), meta, neg, np.random.default_rng(0).normal(size=(10, 30)))
    assert out["n"] == 8 and "p50" in out["max_prob_metaT"] and out["auc_max_prob_pos_vs_neg"] is not None


def test_eval_refuses_forbidden_inputs(tmp_path: Path) -> None:
    bgs = tmp_path / "bgs"
    bgs.mkdir()
    Image.new("RGB", (64, 64)).save(bgs / "summit_uv.png")
    with pytest.raises(SystemExit):
        EV.background_negatives(bgs, 2, seed=0)

    gt = {"frames": [{"frame_id": "ascent_r01_t00", "map": "ascent", "match_id": "754742", "round": 1, "t": 0,
                      "split": "test_sealed", "players": [{"agent": "Jett", "team": 1, "x": 0.5, "y": 0.5}]}]}
    gt_path = tmp_path / "gt.json"
    gt_path.write_text(json.dumps(gt), encoding="utf-8")
    with pytest.raises(SystemExit):
        EV.load_real_crops(gt_path, {"ascent": tmp_path})


def _roster_gt(tmp_path: Path, drop_agent: bool = False) -> tuple[Path, dict[str, Path]]:
    teams = {
        "ascent_like": {1: ["jett", "kayo", "sova", "omen", "sage"], 2: ["fade", "neon", "yoru", "astra", "viper"]},
        "haven_like": {1: ["reyna", "raze", "brimstone", "cypher", "killjoy"], 2: ["skye", "breach", "gekko", "chamber", "clove"]},
    }
    maps = {"ascent_like": "bind", "haven_like": "haven"}
    frames = []
    roots: dict[str, Path] = {}
    for key, per_team in teams.items():
        m = maps[key]
        root = tmp_path / m
        root.mkdir()
        roots[m] = root
        Image.new("RGB", (200, 200), (30, 40, 50)).save(root / "r01_t00.png")
        Image.new("RGB", (200, 200), (30, 40, 50)).save(root / "r01_t05.png")
        for t, n_visible in ((0, 10), (5, 3)):  # sparse second frame shows only 3 players
            players = []
            for team, agents in per_team.items():
                shown = agents if n_visible == 10 else agents[:2 if team == 1 else 1]
                for i, a in enumerate(shown):
                    players.append({"agent": a, "team": team, "x": 0.2 + 0.1 * i, "y": 0.3 + 0.3 * (team - 1)})
            frames.append({"frame_id": f"{m}_r01_t{t:02d}", "map": m, "match_id": "999", "round": 1, "t": t,
                           "split": "dev", "players": players})
    if drop_agent:
        frames = [dict(f, players=[p for p in f["players"] if p["agent"] != "sage"]) for f in frames]
    gt_path = tmp_path / "gt.json"
    gt_path.write_text(json.dumps({"frames": frames}), encoding="utf-8")
    return gt_path, roots


def test_real_crops_roster_keyed_by_match_map_team_not_frame_headcount(tmp_path: Path) -> None:
    gt_path, roots = _roster_gt(tmp_path)
    crops = EV.load_real_crops(gt_path, roots)
    assert crops
    rosters = {
        "bind": ({1: {"jett", "kayo", "sova", "omen", "sage"}, 2: {"fade", "neon", "yoru", "astra", "viper"}}),
        "haven": ({1: {"reyna", "raze", "brimstone", "cypher", "killjoy"}, 2: {"skye", "breach", "gekko", "chamber", "clove"}}),
    }
    for c in crops:
        expect_team = rosters[c["map"]][c["team"]]
        expect_map = rosters[c["map"]][1] | rosters[c["map"]][2]
        assert set(c["roster_team"]) == expect_team and len(c["roster_team"]) == 5
        assert set(c["roster_match"]) == expect_map and len(c["roster_match"]) == 10
        assert c["agent"] in c["roster_team"]
        assert c["match"] == f"999/{c['map']}"
    # sparse frame (t=5) must see the same full rosters as the full frame (t=0)
    assert {c["frame_id"] for c in crops} >= {"bind_r01_t00", "bind_r01_t05", "haven_r01_t00", "haven_r01_t05"}
    assert set().union(*(set(c["roster_match"]) for c in crops if c["map"] == "bind")).isdisjoint(
        set().union(*(set(c["roster_match"]) for c in crops if c["map"] == "haven")))


def test_real_crops_stops_when_roster_is_not_five(tmp_path: Path) -> None:
    gt_path, roots = _roster_gt(tmp_path, drop_agent=True)
    with pytest.raises(SystemExit):
        EV.load_real_crops(gt_path, roots)


def test_pack_rejects_test_sealed_and_non_dev_backgrounds(tmp_path: Path) -> None:
    src = tmp_path / "src"
    src.mkdir()
    for n in ("haven_uv.png", "lotus_uv.png", "ascent_uv.png", "summit_uv.png", "754742_1_Lotus.png", "bind_uv.png", "754741_2_Abyss.png"):
        Image.new("RGB", (64, 64)).save(src / n)
    accepted, rejected = PACK.select_backgrounds([src])
    assert sorted(p.name for p in accepted) == ["754741_2_Abyss.png", "haven_uv.png", "lotus_uv.png"]
    reasons = {r["name"]: r["reason"] for r in rejected}
    assert "forbidden" in reasons["ascent_uv.png"] and "forbidden" in reasons["summit_uv.png"]
    assert "forbidden" in reasons["754742_1_Lotus.png"] and "not a dev map" in reasons["bind_uv.png"]


def test_pack_builds_manifest_proving_exclusion(tmp_path: Path) -> None:
    icons = tmp_path / "icons"
    icons.mkdir()
    for i in range(30):
        Image.new("RGBA", (64, 64), (i, 0, 0, 255)).save(icons / f"agent{i:02d}.png")
    src = tmp_path / "src"
    src.mkdir()
    for n in ("haven_uv.png", "summit_uv.png"):
        Image.new("RGB", (64, 64)).save(src / n)
    out = tmp_path / "pkg"
    m = PACK.pack(icons, [src], out, tmp_path / "pkg.zip")
    assert m["forbidden_present_in_package"] == [] and m["real_gt_included"] is False
    assert [r["name"] for r in m["rejected"]] == ["summit_uv.png"]
    on_disk = json.loads((out / "assets_manifest.json").read_text("utf-8"))
    assert [b["name"] for b in on_disk["backgrounds"]] == ["haven_uv.png"]
    assert not (out / "backgrounds_train" / "summit_uv.png").exists()
    assert (out / "tools" / "train_icon_cls.py").is_file() and (tmp_path / "pkg.zip").is_file()


def _ten_player_gt_frame(
    frame_id: str, map_name: str, *, duplicate_first_two: bool = False, extra: dict | None = None
) -> dict:
    t1 = ["jett", "kayo", "sova", "omen", "sage"]
    t2 = ["fade", "neon", "yoru", "astra", "viper"]
    players = []
    for i, a in enumerate(t1):
        x, y = (0.5, 0.5) if (duplicate_first_two and i < 2) else (0.15 + 0.12 * i, 0.3)
        players.append({"agent": a, "team": 1, "x": x, "y": y})
    for i, a in enumerate(t2):
        players.append({"agent": a, "team": 2, "x": 0.15 + 0.12 * i, "y": 0.7})
    fr = {"frame_id": frame_id, "map": map_name, "match_id": "999", "round": 1, "t": 0, "split": "dev", "players": players}
    if extra:
        fr.update(extra)
    return fr


def test_eval_subset_player_idx_disambiguates_duplicate_coords(tmp_path: Path) -> None:
    root = tmp_path / "haven"
    root.mkdir()
    Image.new("RGB", (200, 200), (40, 50, 60)).save(root / "r01_t00.png")
    gt_path = tmp_path / "gt.json"
    gt_path.write_text(json.dumps({"frames": [_ten_player_gt_frame("haven_r01_t00", "haven", duplicate_first_two=True)]}), encoding="utf-8")

    classes = sorted(["jett", "kayo", "sova", "omen", "sage", "fade", "neon", "yoru", "astra", "viper"]
                     + [f"pad{i}" for i in range(TR.NUM_CLASSES - 10)])
    meta = {"classes": classes, "temperature": 1.0}
    backend = _DummyBackend()

    crops = EV.load_real_crops(gt_path, {"haven": root})
    assert len(crops) == 10
    res_idx = EV.eval_real(backend, meta, crops, None, subset={("haven_r01_t00", 0)})
    res_xy = EV.eval_real(backend, meta, crops, None, subset={("haven_r01_t00", 0.5, 0.5)})
    assert res_idx["n"] == 1
    assert res_xy["n"] == 2


def test_load_real_crops_orig_file_subset_root_and_normalize_diam(tmp_path: Path) -> None:
    sub_dir = tmp_path / "dump_sunset"
    sub_dir.mkdir()
    Image.new("RGB", (432, 411), (60, 70, 80)).save(sub_dir / "frame_a.png")
    fr = _ten_player_gt_frame(
        "h43_sunset_r01_t000", "sunset", extra={"subset": "h43_sunset", "orig_file": "frame_a.png", "icon_frac": 0.0427}
    )
    gt_path = tmp_path / "h43.json"
    gt_path.write_text(json.dumps({"frames": [fr]}), encoding="utf-8")

    crops = EV.load_real_crops(gt_path, {"h43_sunset": sub_dir}, normalize_diam=12.5)
    assert len(crops) == 10
    assert all(c["crop"].shape == (32, 32, 3) for c in crops)

    bad_fr = _ten_player_gt_frame("ascent_r01_t00", "ascent", extra={"subset": "h43_sunset", "orig_file": "frame_a.png", "icon_frac": 0.0427})
    bad_gt = tmp_path / "bad.json"
    bad_gt.write_text(json.dumps({"frames": [bad_fr]}), encoding="utf-8")
    with pytest.raises(SystemExit):
        EV.load_real_crops(bad_gt, {"h43_sunset": sub_dir}, normalize_diam=12.5)


def test_make_stage3b2_eval_inputs_pos_match_and_forbidden_guard() -> None:
    import make_stage3b2_eval_inputs as MK

    gt_pts = [{"x": 0.20, "y": 0.20}, {"x": 0.50, "y": 0.50}]
    pred_pts = [{"x": 0.21, "y": 0.20}, {"x": 0.22, "y": 0.20}, {"x": 0.90, "y": 0.90}]
    pairs = MK.pos_match(gt_pts, pred_pts, tol=0.04)
    assert len(pairs) == 1 and pairs[0][:2] == (0, 0)

    ok_fr = {"frame_id": "haven_r01_t00", "map": "haven", "split": "dev", "is_human_confirmed": True}
    unconf_fr = {"frame_id": "haven_r01_t05", "map": "haven", "split": "dev", "is_human_confirmed": False}
    assert MK.guard_dev_frames([ok_fr, unconf_fr]) == [ok_fr]

    for bad in (
        {"frame_id": "a", "map": "ascent", "split": "dev", "is_human_confirmed": True},
        {"frame_id": "s", "map": "summit", "split": "dev", "is_human_confirmed": True},
        {"frame_id": "x", "map": "haven", "split": "test_sealed", "is_human_confirmed": True},
    ):
        with pytest.raises(SystemExit):
            MK.guard_dev_frames([bad])
