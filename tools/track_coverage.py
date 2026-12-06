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
import inspect
import json
import math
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
        "invalid_frames": 0,
        "invalid_denom": 0, "invalid_det": 0, "invalid_any": 0,
        "valid_denom": 0, "valid_det": 0, "valid_any": 0,
    }


def _new_visible_stats() -> dict:
    return {
        "unknown": 0,
        "invalid_frame": 0,
        "0.5": {"vis_denom": 0, "vis_det": 0, "vis_any": 0, "occ_denom": 0, "occ_det": 0, "occ_any": 0},
        "1.0": {"vis_denom": 0, "vis_det": 0, "vis_any": 0, "occ_denom": 0, "occ_det": 0, "occ_any": 0},
    }


def _new_cause_stats() -> dict:
    return {
        "total_miss": 0,
        "invalid_frame": 0,
        "unknown": 0,
        "occluded": 0,
        "margin": 0,
        "no_candidate": 0,
        "no_candidate_with_unassigned": 0,
        "other": 0,
    }


def _alive_ts_by_player(players: list[tuple[int, str]], deaths: dict) -> dict[tuple[int, str], list[int]]:
    res: dict[tuple[int, str], list[int]] = {}
    for key in players:
        d_sec = deaths.get(key)
        lim = 32.0 if d_sec is None else min(float(d_sec), 32.0)
        res[key] = [t for t in range(32) if t < lim]
    return res


def _gt_positions_by_t(saved_trk: dict | None,
                       alive_by_p: dict[tuple[int, str], list[int]]) -> dict[int, dict[tuple[int, str], tuple[float, float]]]:
    """保存済み軌跡から、生存秒 t（整数秒丸め一致）ごとの正解位置辞書を作る。"""
    gt_by_t: dict[int, dict[tuple[int, str], tuple[float, float]]] = {}
    if not saved_trk:
        return gt_by_t
    for key, alive_ts in alive_by_p.items():
        pts = saved_trk.get(key) or []
        by_t = {int(round(p[0])): (float(p[1]), float(p[2])) for p in pts}
        for t in alive_ts:
            if t in by_t:
                gt_by_t.setdefault(t, {})[key] = by_t[t]
    return gt_by_t


def _is_occluded(gt_at_t: dict[tuple[int, str], tuple[float, float]],
                 key: tuple[int, str], thresh: float) -> bool:
    if thresh <= 0.0:
        return False
    gx, gy = gt_at_t[key]
    for other_key, (ox, oy) in gt_at_t.items():
        if other_key != key and math.hypot(gx - ox, gy - oy) < thresh:
            return True
    return False


def _score_visible_round(vis_st: dict, trk: dict, saved_trk: dict | None,
                         players: list[tuple[int, str]], deaths: dict,
                         icon_frac: float | None,
                         invalid_ts: set[int] | None = None) -> None:
    """1 ラウンド分の可視カバー率（k=0.5, 1.0）と判定不能件数を vis_st に加算する。"""
    alive_by_p = _alive_ts_by_player(players, deaths)
    gt_by_t = _gt_positions_by_t(saved_trk, alive_by_p)
    d_base = float(icon_frac) if icon_frac is not None else 0.0
    inv = invalid_ts or set()
    for key in players:
        pts = trk.get(key) or []
        trk_by_t = {int(round(p[0])): p[4] for p in pts}
        for t in alive_by_p[key]:
            if t in inv:
                vis_st["invalid_frame"] = vis_st.get("invalid_frame", 0) + 1
                continue
            gt_at_t = gt_by_t.get(t)
            if not gt_at_t or key not in gt_at_t:
                vis_st["unknown"] += 1
                continue
            src = trk_by_t.get(t)
            has_any = src is not None
            has_det = src == "det"
            for k_str, k_val in (("0.5", 0.5), ("1.0", 1.0)):
                bucket = vis_st[k_str]
                if _is_occluded(gt_at_t, key, k_val * d_base):
                    bucket["occ_denom"] += 1
                    if has_det:
                        bucket["occ_det"] += 1
                    if has_any:
                        bucket["occ_any"] += 1
                else:
                    bucket["vis_denom"] += 1
                    if has_det:
                        bucket["vis_det"] += 1
                    if has_any:
                        bucket["vis_any"] += 1


def _index_frames_by_t(frames: list[dict]) -> dict[int, dict]:
    by_t: dict[int, tuple[float, dict]] = {}
    for fr in frames:
        tf = float(fr["t"])
        ti = int(round(tf))
        diff = abs(tf - ti)
        if ti not in by_t or diff < by_t[ti][0]:
            by_t[ti] = (diff, fr)
    return {ti: fr for ti, (_, fr) in by_t.items()}


def _score_causes_round(cst: dict, trk: dict, saved_trk: dict | None,
                        frames: list[dict], players: list[tuple[int, str]],
                        deaths: dict, icon_frac: float | None,
                        invalid_ts: set[int] | None = None) -> None:
    """1 ラウンド分の欠け（any 未取得）を優先順位付きで原因別分類し cst に加算する。"""
    alive_by_p = _alive_ts_by_player(players, deaths)
    gt_by_t = _gt_positions_by_t(saved_trk, alive_by_p)
    frame_by_t = _index_frames_by_t(frames)
    d_thresh = float(icon_frac) if icon_frac is not None else 0.0
    inv = invalid_ts or set()
    for key in players:
        pts = trk.get(key) or []
        trk_by_t = {int(round(p[0])): p[4] for p in pts}
        for t in alive_by_p[key]:
            if t in trk_by_t:
                continue
            if t in inv:
                cst["invalid_frame"] = cst.get("invalid_frame", 0) + 1
                continue
            cst["total_miss"] += 1
            gt_at_t = gt_by_t.get(t)
            if not gt_at_t or key not in gt_at_t:
                cst["unknown"] += 1
                continue
            if _is_occluded(gt_at_t, key, d_thresh):
                cst["occluded"] += 1
                continue
            gx, gy = gt_at_t[key]
            fr = frame_by_t.get(t) or {}
            found = fr.get("found") or []
            if any((int(f["team"]), f["agent"]) != key
                   and math.hypot(gx - float(f["x"]), gy - float(f["y"])) <= d_thresh
                   for f in found):
                cst["margin"] += 1
                continue
            if not any(math.hypot(gx - float(f["x"]), gy - float(f["y"])) <= d_thresh
                       for f in found):
                cst["no_candidate"] += 1
                unassigned = fr.get("unassigned") or []
                if any(math.hypot(gx - float(u["x"]), gy - float(u["y"])) <= d_thresh
                       for u in unassigned):
                    cst["no_candidate_with_unassigned"] += 1
                continue
            cst["other"] += 1


def _score_round(st: dict, trk: dict, players: list[tuple[int, str]], deaths: dict,
                 invalid_ts: set[int] | None = None) -> None:
    """1 ラウンド分のカバー率と欠け分解を st に加算する。"""
    inv = invalid_ts or set()
    if inv:
        st["invalid_frames"] = st.get("invalid_frames", 0) + len(inv)
    for key in players:
        d_sec = deaths.get(key)
        lim = 32.0 if d_sec is None else min(float(d_sec), 32.0)
        alive_ts = [t for t in range(32) if t < lim]
        st["denom"] += len(alive_ts)
        pts = trk.get(key) or []
        if not pts:
            st["miss_whole"] += len(alive_ts)
            for t in alive_ts:
                if t in inv:
                    st["invalid_denom"] = st.get("invalid_denom", 0) + 1
                else:
                    st["valid_denom"] = st.get("valid_denom", 0) + 1
            continue
        by_t = {int(round(p[0])): p[4] for p in pts}
        t_min, t_max = min(by_t), max(by_t)
        for t in alive_ts:
            src = by_t.get(t)
            is_inv = t in inv
            if is_inv:
                st["invalid_denom"] = st.get("invalid_denom", 0) + 1
                if src is not None:
                    st["invalid_any"] = st.get("invalid_any", 0) + 1
                if src == "det":
                    st["invalid_det"] = st.get("invalid_det", 0) + 1
            else:
                st["valid_denom"] = st.get("valid_denom", 0) + 1
                if src is not None:
                    st["valid_any"] = st.get("valid_any", 0) + 1
                if src == "det":
                    st["valid_det"] = st.get("valid_det", 0) + 1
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


SCORE_BANDS = ("<0.58", "0.58-0.62", "0.62-0.66", "0.66-0.75", ">=0.75")


def _score_band(score: float | None) -> str:
    if score is None:
        return "<0.58"
    s = float(score)
    if s < 0.58:
        return "<0.58"
    if s < 0.62:
        return "0.58-0.62"
    if s < 0.66:
        return "0.62-0.66"
    if s < 0.75:
        return "0.66-0.75"
    return ">=0.75"


def summarize_crosstab(frames: list[dict]) -> dict:
    """全 found 検出についてスコア帯・source・tier・フラグ別の集計とクロス表を返す。"""
    by_band = {b: 0 for b in SCORE_BANDS}
    by_source: dict[str, int] = {"ring": 0, "face": 0, "prior": 0}
    by_tier: dict[str, int] = {"primary": 0, "gray": 0}
    by_flag: dict[str, int] = {"rescued": 0, "margin_pass_2": 0, "over_cap": 0}
    table: dict[str, dict[str, int]] = {b: {} for b in SCORE_BANDS}
    total = 0
    for fr in frames:
        for d in fr.get("found") or []:
            total += 1
            band = _score_band(d.get("score"))
            src = str(d.get("source") or "ring")
            tier = str(d.get("tier") or "primary")
            by_band[band] += 1
            by_source[src] = by_source.get(src, 0) + 1
            by_tier[tier] = by_tier.get(tier, 0) + 1
            if d.get("rescued"):
                by_flag["rescued"] += 1
            if d.get("margin_pass") == 2 or d.get("margin_pass_2"):
                by_flag["margin_pass_2"] += 1
            if d.get("over_cap"):
                by_flag["over_cap"] += 1
            cell_key = f"{src}/{tier}"
            table[band][cell_key] = table[band].get(cell_key, 0) + 1
    return {
        "total": total,
        "by_band": by_band,
        "by_source": by_source,
        "by_tier": by_tier,
        "by_flag": by_flag,
        "table": table,
    }


def _print_crosstab(ct: dict) -> None:
    print(f"\n[crosstab] total={ct['total']}")
    print(f"  by_source: {ct['by_source']}")
    print(f"  by_tier:   {ct['by_tier']}")
    print(f"  by_flag:   {ct['by_flag']}")
    cols = sorted({k for row in ct["table"].values() for k in row})
    hdr = f"{'band':<10} " + " ".join(f"{c:>12}" for c in cols)
    print(hdr)
    print("-" * len(hdr))
    for b in SCORE_BANDS:
        row = ct["table"][b]
        print(f"{b:<10} " + " ".join(f"{row.get(c, 0):>12}" for c in cols))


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
        if "spawn_window" in inspect.signature(mod.build).parameters:
            kw.setdefault("spawn_window", 8.0)
        else:
            kw.pop("spawn_window", None)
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


def _print_visible_table(title: str, results: dict[str, dict]) -> None:
    print(f"\n[{title}]")
    hdr = (f"{'condition':<18} {'k':>4} {'vis_den':>7} {'v_det%':>7} {'v_any%':>7} "
           f"{'occ_den':>7} {'o_det%':>7} {'o_any%':>7} {'unk':>5}")
    print(hdr)
    print("-" * len(hdr))
    for name, st in results.items():
        vis = st.get("visible")
        if not vis:
            continue
        for k_str in ("0.5", "1.0"):
            b = vis[k_str]
            print(f"{name:<18} {k_str:>4} {b['vis_denom']:>7} "
                  f"{_fmt_pct(b['vis_det'], b['vis_denom']):>7} "
                  f"{_fmt_pct(b['vis_any'], b['vis_denom']):>7} "
                  f"{b['occ_denom']:>7} "
                  f"{_fmt_pct(b['occ_det'], b['occ_denom']):>7} "
                  f"{_fmt_pct(b['occ_any'], b['occ_denom']):>7} "
                  f"{vis['unknown']:>5}")


def _print_causes_table(cond: str, overall: dict, per_map: dict[str, dict]) -> None:
    print(f"\n[causes: {cond}]")
    hdr = (f"{'scope':<10} {'miss':>6} {'occl':>6} {'margin':>6} "
           f"{'no_cand':>7} {'(unass)':>7} {'other':>6} {'unk':>5}")
    print(hdr)
    print("-" * len(hdr))
    rows = [("overall", overall), *[(m, per_map[m]) for m in MAPS if m in per_map]]
    for scope, c in rows:
        print(f"{scope:<10} {c['total_miss']:>6} {c['occluded']:>6} {c['margin']:>6} "
              f"{c['no_candidate']:>7} {c['no_candidate_with_unassigned']:>7} "
              f"{c['other']:>6} {c['unknown']:>5}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default=r"C:\Users\Aokki\trackr1\data")
    ap.add_argument("--saved", default=r"C:\Users\Aokki\barrier_v2_data\tracks\openings_mass.json")
    ap.add_argument("--map-icons", default=r"C:\Users\Aokki\barrier_v2_data\map_icons")
    ap.add_argument("--config", default=str(ROOT / "config" / "default.yaml"))
    ap.add_argument("--base", default="730bf54")
    ap.add_argument("--ablation", action="store_true")
    ap.add_argument("--visible", action="store_true")
    ap.add_argument("--causes", action="store_true")
    ap.add_argument("--cause-condition", default="new(config)")
    ap.add_argument("--crosstab", action="store_true")
    ap.add_argument("--json")
    a = ap.parse_args()

    cfg = yaml.safe_load(Path(a.config).read_text("utf-8")) or {}
    tk = TT._track_params(cfg)
    spawn_window = float((cfg.get("tactics") or {}).get("spawn_window_seconds", 8.0))
    base_mod = TM_TOOL.load_base(a.base)
    saved_idx = _load_saved_index(Path(a.saved) if a.saved else None)

    variants: list[tuple[str, object, dict | None]] = [
        ("base", base_mod, None),
        ("new(config)", TR, {
            "rescue_missing": tk["rescue_missing"],
            "anchor_teams": tk["anchor_teams"],
            "backfill_start": tk["backfill_start"],
            "spawn_window": spawn_window,
        }),
    ]
    if a.ablation:
        variants.extend([
            ("new(all_on)", TR, {"rescue_missing": True, "anchor_teams": True, "backfill_start": True, "spawn_window": spawn_window}),
            ("only_rescue", TR, {"rescue_missing": True, "anchor_teams": False, "backfill_start": False, "spawn_window": spawn_window}),
            ("only_anchor", TR, {"rescue_missing": False, "anchor_teams": True, "backfill_start": False, "spawn_window": spawn_window}),
            ("only_backfill", TR, {"rescue_missing": False, "anchor_teams": False, "backfill_start": True, "spawn_window": spawn_window}),
        ])

    stats: dict[str, dict] = {name: _new_stats() for name, _, _ in variants}
    if saved_idx:
        stats["saved"] = _new_stats()
    if a.visible:
        for st in stats.values():
            st["visible"] = _new_visible_stats()
    per_map: dict[str, dict[str, dict]] = {}
    cause_stats = _new_cause_stats() if a.causes else None
    per_map_causes: dict[str, dict] = {}
    all_frames: list[dict] = []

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
        if a.visible:
            for st in per_map[m].values():
                st["visible"] = _new_visible_stats()
        if a.causes:
            per_map_causes[m] = _new_cause_stats()

        for rnum in rounds:
            n_rounds += 1
            frames = [f for f in det["frames"] if int(f["round"]) == rnum]
            if a.crosstab:
                all_frames.extend(frames)
            invalid_ts = {
                int(round(float(f["t"])))
                for f in frames
                if f.get("valid") is False
            }
            ctx = TM_TOOL.context(rep, rnum)
            sk = (m, rnum, rep.get("team1"), rep.get("team2"))
            saved_trk = saved_idx.get(sk) if saved_idx else None

            for name, mod, flags in variants:
                res_d: dict = {}
                swp_d: dict = {}
                trk = _build_round(mod, frames, ctx, scale, icon_frac, spawns, walls, tk,
                                   new_flags=flags, rescued=res_d, swapped=swp_d)
                _score_round(stats[name], trk, players, ctx["deaths"], invalid_ts=invalid_ts)
                _score_round(per_map[m][name], trk, players, ctx["deaths"], invalid_ts=invalid_ts)
                stats[name]["rescued"] += len(res_d)
                stats[name]["swapped"] += len(swp_d)
                per_map[m][name]["rescued"] += len(res_d)
                per_map[m][name]["swapped"] += len(swp_d)
                if a.visible:
                    _score_visible_round(stats[name]["visible"], trk, saved_trk, players, ctx["deaths"], icon_frac, invalid_ts=invalid_ts)
                    _score_visible_round(per_map[m][name]["visible"], trk, saved_trk, players, ctx["deaths"], icon_frac, invalid_ts=invalid_ts)
                if a.causes and name == a.cause_condition:
                    assert cause_stats is not None
                    _score_causes_round(cause_stats, trk, saved_trk, frames, players, ctx["deaths"], icon_frac, invalid_ts=invalid_ts)
                    _score_causes_round(per_map_causes[m], trk, saved_trk, frames, players, ctx["deaths"], icon_frac, invalid_ts=invalid_ts)
            if saved_idx and sk in saved_idx:
                _score_round(stats["saved"], saved_idx[sk], players, ctx["deaths"], invalid_ts=invalid_ts)
                _score_round(per_map[m]["saved"], saved_idx[sk], players, ctx["deaths"], invalid_ts=invalid_ts)
                if a.visible:
                    _score_visible_round(stats["saved"]["visible"], saved_idx[sk], saved_idx[sk], players, ctx["deaths"], icon_frac, invalid_ts=invalid_ts)
                    _score_visible_round(per_map[m]["saved"]["visible"], saved_idx[sk], saved_idx[sk], players, ctx["deaths"], icon_frac, invalid_ts=invalid_ts)

    print(f"Rounds: {n_rounds}")
    _print_table(stats)
    if a.visible:
        _print_visible_table("visible: overall", stats)
        for m in MAPS:
            _print_visible_table(f"visible: {m}", per_map[m])
    if a.causes and cause_stats is not None:
        _print_causes_table(a.cause_condition, cause_stats, per_map_causes)
    crosstab = summarize_crosstab(all_frames) if a.crosstab else None
    if crosstab is not None:
        _print_crosstab(crosstab)
    if a.json:
        out: dict = {"rounds": n_rounds, "overall": stats, "per_map": per_map}
        if a.causes and cause_stats is not None:
            out["causes"] = {
                "condition": a.cause_condition,
                "overall": cause_stats,
                "per_map": per_map_causes,
            }
        if crosstab is not None:
            out["crosstab"] = crosstab
        Path(a.json).write_text(json.dumps(out, ensure_ascii=False, indent=2), "utf-8")


if __name__ == "__main__":
    main()
