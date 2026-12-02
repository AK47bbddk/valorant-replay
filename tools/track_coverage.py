"""追跡カバー率の前後比較（base vs new vs 保存済み軌跡）。

使い方:
  python tools/track_coverage.py [--data C:/Users/Aokki/trackr1/data]
                                 [--saved C:/Users/Aokki/barrier_v2_data/tracks/openings_mass.json]
                                 [--map-icons C:/Users/Aokki/barrier_v2_data/map_icons]
                                 [--config config/default.yaml]
                                 [--base 730bf54] [--ablation] [--json out.json]
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tools import track_measure as TM_TOOL  # noqa: E402
from vreplay import tactics as TT           # noqa: E402
from vreplay import track as TR             # noqa: E402

MAPS = ("ascent", "haven", "lotus", "split", "summit", "sunset")


def _new_stats() -> dict:
    return {
        "denom": 0, "det": 0, "any": 0,
        "miss_whole": 0, "miss_start": 0, "miss_mid": 0, "miss_end": 0,
        "rescued": 0, "swapped": 0,
    }


def _score_round(st: dict, trk: dict, players: list[tuple[int, str]], deaths: dict) -> None:
    """1 ラウンド分のカバー率と欠け分解を st に加算する。"""
    for key in players:
        d_sec = deaths.get(key)
        lim = 32.0 if d_sec is None else min(float(d_sec), 32.0)
        alive_ts = [t for t in range(32) if t < lim]
        st["denom"] += len(alive_ts)
        pts = trk.get(key) or []
        if not pts:
            st["miss_whole"] += len(alive_ts)
            continue
        by_t = {int(round(p[0])): p[4] for p in pts}
        t_min, t_max = min(by_t), max(by_t)
        for t in alive_ts:
            src = by_t.get(t)
            if src is not None:
                st["any"] += 1
                if src == "det":
                    st["det"] += 1
            elif t < t_min:
                st["miss_start"] += 1
            elif t > t_max:
                st["miss_end"] += 1
            else:
                st["miss_mid"] += 1


def _load_saved_index(path: Path | None) -> dict:
    if not path or not path.exists():
        return {}
    items = json.loads(path.read_text("utf-8"))
    idx = {}
    for it in items:
        tn = it.get("team_names") or {}
        k = (str(it["map"]).lower(), int(it["round"]), tn.get("1"), tn.get("2"))
        trk = {}
        for sk, pts in (it.get("tracks") or {}).items():
            t_str, ag = sk.split(":", 1)
            trk[(int(t_str), ag)] = [tuple(p) for p in pts]
        idx[k] = trk
    return idx


def _build_round(mod, frames: list, ctx: dict, scale: float, icon_frac: float | None,
                 spawns: dict | None, walls, tk: dict, new_flags: dict | None = None,
                 rescued: dict | None = None, swapped: dict | None = None) -> dict:
    fr = [(float(f["t"]), f["found"]) for f in frames]
    kw: dict = {
        "deaths": dict(ctx["deaths"]),
        "icon_frac": icon_frac,
        "walls": walls,
        "lone_gap": tk["lone_gap"],
        "lone_score": tk["lone_score"],
        "lone_hold": tk["lone_hold"],
        "lone_span": tk["lone_span"],
        "early_enemy_sec": tk["early_enemy_sec"],
        "spawns": spawns,
        "attack_team": ctx["attack_team"],
    }
    by_u: dict = {}
    for u in ctx["ults"]:
        by_u.setdefault((u["team"], u["agent"]), []).append(float(u["e"]))
    if by_u:
        kw["ults"] = by_u
    if new_flags is not None:
        kw.update(new_flags)
        if rescued is not None:
            kw["rescued"] = rescued
        if swapped is not None:
            kw["swapped"] = swapped
    return mod.build(fr, 0.0, 31.0, scale, every=1.0, aspect=TM_TOOL.ASPECT, **kw)


def _fmt_pct(num: int, den: int) -> str:
    return f"{(100.0 * num / den):.1f}%" if den else "0.0%"


def _print_table(results: dict[str, dict]) -> None:
    hdr = f"{'condition':<18} {'denom':>6} {'det%':>7} {'any%':>7} {'whole':>6} {'start':>6} {'mid':>6} {'end':>6}"
    print(hdr)
    print("-" * len(hdr))
    for name, st in results.items():
        print(f"{name:<18} {st['denom']:>6} {_fmt_pct(st['det'], st['denom']):>7} "
              f"{_fmt_pct(st['any'], st['denom']):>7} {st['miss_whole']:>6} "
              f"{st['miss_start']:>6} {st['miss_mid']:>6} {st['miss_end']:>6}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default=r"C:\Users\Aokki\trackr1\data")
    ap.add_argument("--saved", default=r"C:\Users\Aokki\barrier_v2_data\tracks\openings_mass.json")
    ap.add_argument("--map-icons", default=r"C:\Users\Aokki\barrier_v2_data\map_icons")
    ap.add_argument("--config", default=str(ROOT / "config" / "default.yaml"))
    ap.add_argument("--base", default="730bf54")
    ap.add_argument("--ablation", action="store_true")
    ap.add_argument("--json")
    a = ap.parse_args()

    cfg = yaml.safe_load(Path(a.config).read_text("utf-8")) or {}
    tk = TT._track_params(cfg)
    base_mod = TM_TOOL.load_base(a.base)
    saved_idx = _load_saved_index(Path(a.saved) if a.saved else None)

    variants: list[tuple[str, object, dict | None]] = [
        ("base", base_mod, None),
        ("new(config)", TR, {
            "rescue_missing": tk["rescue_missing"],
            "anchor_teams": tk["anchor_teams"],
            "backfill_start": tk["backfill_start"],
        }),
    ]
    if a.ablation:
        variants.extend([
            ("new(all_on)", TR, {"rescue_missing": True, "anchor_teams": True, "backfill_start": True}),
            ("only_rescue", TR, {"rescue_missing": True, "anchor_teams": False, "backfill_start": False}),
            ("only_anchor", TR, {"rescue_missing": False, "anchor_teams": True, "backfill_start": False}),
            ("only_backfill", TR, {"rescue_missing": False, "anchor_teams": False, "backfill_start": True}),
        ])

    stats: dict[str, dict] = {name: _new_stats() for name, _, _ in variants}
    if saved_idx:
        stats["saved"] = _new_stats()
    per_map: dict[str, dict[str, dict]] = {}

    data_root = Path(a.data)
    icons_root = Path(a.map_icons) if a.map_icons else None
    n_rounds = 0
    for m in MAPS:
        mdir = data_root / m
        det = json.loads((mdir / "detections.json").read_text("utf-8"))
        rep = json.loads((mdir / "report.json").read_text("utf-8"))
        placed = rep["tactics"]["callouts_placed"]
        scale = TT.spawn_scale(placed, TM_TOOL.ASPECT)
        spawns = TM_TOOL.spawns_of(placed)
        icon_frac = det.get("icon_frac")
        icon_path = icons_root / f"{m}.png" if icons_root else None
        bg_path = mdir / "background.png"
        walls = None
        if icon_path and icon_path.exists() and bg_path.exists():
            walls = TM_TOOL.load_walls(str(icon_path), str(bg_path), rep["tactics"].get("transform"))

        players = [(int(p["team"]), p["agent"]) for p in rep["players"]]
        rounds = sorted({int(f["round"]) for f in det["frames"]})
        per_map[m] = {name: _new_stats() for name in stats}

        for rnum in rounds:
            n_rounds += 1
            frames = [f for f in det["frames"] if int(f["round"]) == rnum]
            ctx = TM_TOOL.context(rep, rnum)
            for name, mod, flags in variants:
                res_d: dict = {}
                swp_d: dict = {}
                trk = _build_round(mod, frames, ctx, scale, icon_frac, spawns, walls, tk,
                                   new_flags=flags, rescued=res_d, swapped=swp_d)
                _score_round(stats[name], trk, players, ctx["deaths"])
                _score_round(per_map[m][name], trk, players, ctx["deaths"])
                stats[name]["rescued"] += len(res_d)
                stats[name]["swapped"] += len(swp_d)
                per_map[m][name]["rescued"] += len(res_d)
                per_map[m][name]["swapped"] += len(swp_d)
            if saved_idx:
                sk = (m, rnum, rep.get("team1"), rep.get("team2"))
                if sk in saved_idx:
                    _score_round(stats["saved"], saved_idx[sk], players, ctx["deaths"])
                    _score_round(per_map[m]["saved"], saved_idx[sk], players, ctx["deaths"])

    print(f"Rounds: {n_rounds}")
    _print_table(stats)
    if a.json:
        out = {"rounds": n_rounds, "overall": stats, "per_map": per_map}
        Path(a.json).write_text(json.dumps(out, ensure_ascii=False, indent=2), "utf-8")


if __name__ == "__main__":
    main()
