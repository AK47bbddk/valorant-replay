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
import re
import sys
from pathlib import Path

import yaml

try:
    from scipy.optimize import linear_sum_assignment as _linear_sum_assignment
except ImportError:  # pragma: no cover
    _linear_sum_assignment = None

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
            if any(f.get("agent") and f.get("team") is not None and (int(f["team"]), f["agent"]) != key
                   and math.hypot(gx - float(f["x"]), gy - float(f["y"])) <= d_thresh
                   for f in found):
                cst["margin"] += 1
                continue
            if not any(f.get("agent") and math.hypot(gx - float(f["x"]), gy - float(f["y"])) <= d_thresh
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
    sig_params = inspect.signature(mod.build).parameters
    for k_tk, v_tk in tk.items():
        if k_tk in sig_params and k_tk not in kw:
            kw[k_tk] = v_tk
    if new_flags is not None:
        for k_nf, v_nf in new_flags.items():
            if k_nf in sig_params or k_nf in kw:
                kw[k_nf] = v_nf
        if "spawn_window" in sig_params:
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


def _norm_agent_name(agent: str | None) -> str:
    return re.sub(r"[^a-z0-9]", "", str(agent or "").lower())


def wilson_ci(k: int, n: int, z: float = 1.959963984540054) -> dict:
    """二項比率 k/n の Wilson 95% 信頼区間を返す。"""
    if n <= 0:
        return {
            "k": int(k),
            "n": int(n),
            "rate": 0.0,
            "pct": 0.0,
            "ci_low": 0.0,
            "ci_high": 0.0,
            "ci_low_pct": 0.0,
            "ci_high_pct": 0.0,
            "half_width_pt": 0.0,
        }
    p = k / n
    z2_n = (z * z) / n
    denom = 1.0 + z2_n
    center = (p + z2_n / 2.0) / denom
    margin = (z * math.sqrt((p * (1.0 - p) + z2_n / 4.0) / n)) / denom
    lo = max(0.0, center - margin)
    hi = min(1.0, center + margin)
    return {
        "k": int(k),
        "n": int(n),
        "rate": round(p, 6),
        "pct": round(100.0 * p, 2),
        "ci_low": round(lo, 6),
        "ci_high": round(hi, 6),
        "ci_low_pct": round(100.0 * lo, 2),
        "ci_high_pct": round(100.0 * hi, 2),
        "half_width_pt": round(50.0 * (hi - lo), 2),
    }


def match_localized(gt_pts: list[dict], pred_pts: list[dict], tol: float) -> dict:
    """1フレーム内の GT 点と予測点を Pass1(ID一致最小総距離) + Pass2(位置一致swap) で照合する。"""
    matched_g: set[int] = set()
    matched_p: set[int] = set()
    tp_pairs: list[tuple[int, int, float]] = []

    gt_groups: dict[tuple[int, str], list[int]] = {}
    for gi, g in enumerate(gt_pts):
        gt_groups.setdefault((int(g["team"]), _norm_agent_name(g.get("agent"))), []).append(gi)
    pred_groups: dict[tuple[int, str], list[int]] = {}
    for pj, p in enumerate(pred_pts):
        ag_n = _norm_agent_name(p.get("agent"))
        tm_v = p.get("team")
        if tm_v is not None and ag_n:
            pred_groups.setdefault((int(tm_v), ag_n), []).append(pj)

    for key, g_idxs in gt_groups.items():
        p_idxs = pred_groups.get(key)
        if not p_idxs:
            continue
        if len(g_idxs) == 1 and len(p_idxs) == 1:
            gi, pj = g_idxs[0], p_idxs[0]
            d = math.hypot(float(gt_pts[gi]["x"]) - float(pred_pts[pj]["x"]),
                           float(gt_pts[gi]["y"]) - float(pred_pts[pj]["y"]))
            if d <= tol:
                tp_pairs.append((gi, pj, d))
                matched_g.add(gi)
                matched_p.add(pj)
            continue

        if _linear_sum_assignment is not None:
            big = 1e9
            cost: list[list[float]] = []
            dists: list[list[float]] = []
            has_valid = False
            for gi in g_idxs:
                gx, gy = float(gt_pts[gi]["x"]), float(gt_pts[gi]["y"])
                c_row: list[float] = []
                d_row: list[float] = []
                for pj in p_idxs:
                    d = math.hypot(gx - float(pred_pts[pj]["x"]), gy - float(pred_pts[pj]["y"]))
                    d_row.append(d)
                    if d <= tol:
                        c_row.append(d)
                        has_valid = True
                    else:
                        c_row.append(big)
                cost.append(c_row)
                dists.append(d_row)
            if has_valid:
                row_ind, col_ind = _linear_sum_assignment(cost)
                for r, c in zip(row_ind, col_ind):
                    d = dists[int(r)][int(c)]
                    if d <= tol:
                        gi = g_idxs[int(r)]
                        pj = p_idxs[int(c)]
                        tp_pairs.append((gi, pj, d))
                        matched_g.add(gi)
                        matched_p.add(pj)
        else:
            cands = []
            for gi in g_idxs:
                gx, gy = float(gt_pts[gi]["x"]), float(gt_pts[gi]["y"])
                for pj in p_idxs:
                    d = math.hypot(gx - float(pred_pts[pj]["x"]), gy - float(pred_pts[pj]["y"]))
                    if d <= tol:
                        cands.append((d, gi, pj))
            cands.sort()
            for d, gi, pj in cands:
                if gi not in matched_g and pj not in matched_p:
                    tp_pairs.append((gi, pj, d))
                    matched_g.add(gi)
                    matched_p.add(pj)

    tp_pairs.sort(key=lambda x: (x[0], x[1]))

    swap_cands: list[tuple[float, int, int]] = []
    for gi, g in enumerate(gt_pts):
        if gi in matched_g:
            continue
        gx, gy = float(g["x"]), float(g["y"])
        for pj, p in enumerate(pred_pts):
            if pj in matched_p:
                continue
            d = math.hypot(gx - float(p["x"]), gy - float(p["y"]))
            if d <= tol:
                swap_cands.append((d, gi, pj))
    swap_cands.sort()

    swap_pairs: list[tuple[int, int, float]] = []
    for d, gi, pj in swap_cands:
        if gi not in matched_g and pj not in matched_p:
            swap_pairs.append((gi, pj, d))
            matched_g.add(gi)
            matched_p.add(pj)

    fn_idx = [gi for gi in range(len(gt_pts)) if gi not in matched_g]
    fp_idx = [pj for pj in range(len(pred_pts)) if pj not in matched_p]
    return {"tp": tp_pairs, "swap": swap_pairs, "fn": fn_idx, "fp": fp_idx}


def _new_loc_counts() -> dict[str, int]:
    return {"n_gt": 0, "n_pred": 0, "tp": 0, "swap": 0, "fn": 0, "fp": 0}


def _summarize_loc_counts(c: dict[str, int]) -> dict:
    tp = c["tp"]
    swap = c["swap"]
    n_gt = c["n_gt"]
    n_pred = c["n_pred"]
    return {
        "counts": dict(c),
        "correctly_localized_recall": wilson_ci(tp, n_gt),
        "correctly_localized_precision": wilson_ci(tp, n_pred),
        "pos_recall": wilson_ci(tp + swap, n_gt),
        "pos_precision": wilson_ci(tp + swap, n_pred),
    }


def evaluate_localized(
    gt_frames: list[dict],
    pred_by_key: dict[tuple[str, int, int], list[dict]],
    icon_frac_by_map: dict[str, float] | float,
    *,
    tol_d: float = 1.0,
    valid_by_key: dict[tuple[str, int, int], bool] | None = None,
    exclude_invalid: bool = False,
    confirmed_only: bool = False,
    require_in_valid: bool = False,
) -> dict:
    """GT フレーム群に対して新KPI（正しく位置づけられた率）と位置 P/R を集計する。"""
    overall = _new_loc_counts()
    per_map_counts: dict[str, dict[str, int]] = {}
    per_map_frames: dict[str, int] = {}
    frames_evaluated = 0
    frames_confirmed = 0
    frames_unconfirmed_skipped = 0
    frames_invalid_excluded = 0
    frames_missing_in_data = 0

    for fr in gt_frames:
        is_confirmed = fr.get("is_human_confirmed") is True
        if confirmed_only and not is_confirmed:
            frames_unconfirmed_skipped += 1
            continue
        map_name = str(fr.get("map", "")).lower()
        k = (map_name, int(fr["round"]), int(round(float(fr["t"]))))
        if require_in_valid and valid_by_key is not None and k not in valid_by_key:
            frames_missing_in_data += 1
            continue
        if exclude_invalid and valid_by_key is not None and valid_by_key.get(k) is False:
            frames_invalid_excluded += 1
            continue

        frames_evaluated += 1
        if is_confirmed:
            frames_confirmed += 1

        if isinstance(icon_frac_by_map, dict):
            raw_if = icon_frac_by_map.get(map_name)
            if raw_if is None:
                raw_if = fr.get("icon_frac")
            icon_frac = 0.058 if raw_if is None else float(raw_if)
        else:
            icon_frac = float(icon_frac_by_map)
        tol = float(tol_d) * icon_frac

        gt_pts = fr.get("players") or []
        pred_pts = pred_by_key.get(k) or []
        res = match_localized(gt_pts, pred_pts, tol)

        mc = per_map_counts.setdefault(map_name, _new_loc_counts())
        per_map_frames[map_name] = per_map_frames.get(map_name, 0) + 1

        inc = {
            "n_gt": len(gt_pts),
            "n_pred": len(pred_pts),
            "tp": len(res["tp"]),
            "swap": len(res["swap"]),
            "fn": len(res["fn"]),
            "fp": len(res["fp"]),
        }
        for key, val in inc.items():
            overall[key] += val
            mc[key] += val

    per_map_out = {
        m: {"frames": per_map_frames[m], **_summarize_loc_counts(per_map_counts[m])}
        for m in sorted(per_map_counts)
    }
    return {
        "tol_d": float(tol_d),
        "confirmed_only": bool(confirmed_only),
        "frames_total": len(gt_frames),
        "frames_evaluated": frames_evaluated,
        "frames_confirmed": frames_confirmed,
        "frames_unconfirmed_skipped": frames_unconfirmed_skipped,
        "frames_invalid_excluded": frames_invalid_excluded,
        "frames_missing_in_data": frames_missing_in_data,
        **_summarize_loc_counts(overall),
        "per_map": per_map_out,
    }


def _collect_trk_preds(pred_by_key: dict[tuple[str, int, int], list[dict]],
                       map_name: str, rnum: int, trk: dict) -> None:
    for (team, agent), pts in (trk or {}).items():
        for p in pts or []:
            k = (map_name, int(rnum), int(round(float(p[0]))))
            pred_by_key.setdefault(k, []).append({
                "team": int(team),
                "agent": agent,
                "x": float(p[1]),
                "y": float(p[2]),
                "score": float(p[3]) if len(p) > 3 and p[3] is not None else 0.0,
                "source": p[4] if len(p) > 4 else "det",
            })


def _fmt_ci_pct(ci: dict) -> str:
    return f"{ci['pct']:.2f}±{ci['half_width_pt']:.2f}"


def _print_localized_table(localized_results: dict[str, dict]) -> None:
    if not localized_results:
        return
    first = next(iter(localized_results.values()))
    tol_d = first.get("tol_d", 1.0)
    conf_only = first.get("confirmed_only", False)
    missing = first.get("frames_missing_in_data", 0)
    extra = f" skipped_out_of_data={missing}" if missing > 0 else ""
    print(f"\n[localized: tol={tol_d:g}D confirmed_only={conf_only}{extra}]")
    hdr = (f"{'condition':<18} {'CL-Recall%(±CI)':>16} {'CL-Prec%(±CI)':>16} "
           f"{'Pos-R%':>7} {'Pos-P%':>7} {'n_gt':>6} {'n_pred':>6} {'conf/eval':>10}")
    print(hdr)
    print("-" * len(hdr))
    for name, res in localized_results.items():
        c = res["counts"]
        clr = _fmt_ci_pct(res["correctly_localized_recall"])
        clp = _fmt_ci_pct(res["correctly_localized_precision"])
        pr = f"{res['pos_recall']['pct']:.2f}%"
        pp = f"{res['pos_precision']['pct']:.2f}%"
        fe = f"{res['frames_confirmed']}/{res['frames_evaluated']}"
        print(f"{name:<18} {clr:>16} {clp:>16} {pr:>7} {pp:>7} "
              f"{c['n_gt']:>6} {c['n_pred']:>6} {fe:>10}")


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
    ap.add_argument("--gt")
    ap.add_argument("--gt-tol-d", type=float, default=1.0)
    ap.add_argument("--gt-confirmed-only", action="store_true")
    ap.add_argument("--json")
    a = ap.parse_args()

    gt_frames: list[dict] | None = None
    if a.gt:
        raw_gt = json.loads(Path(a.gt).read_text("utf-8"))
        gt_frames = raw_gt["frames"] if isinstance(raw_gt, dict) and "frames" in raw_gt else raw_gt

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
    preds_by_cond: dict[str, dict[tuple[str, int, int], list[dict]]] = (
        {name: {} for name in stats} if gt_frames is not None else {}
    )
    valid_by_key: dict[tuple[str, int, int], bool] = {}
    icon_frac_by_map: dict[str, float] = {}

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
        if gt_frames is not None:
            icon_frac_by_map[m] = float(icon_frac) if icon_frac is not None else 0.058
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
            if gt_frames is not None:
                for f in frames:
                    valid_by_key[(m, rnum, int(round(float(f["t"]))))] = (f.get("valid") is not False)
            ctx = TM_TOOL.context(rep, rnum)
            sk = (m, rnum, rep.get("team1"), rep.get("team2"))
            saved_trk = saved_idx.get(sk) if saved_idx else None

            for name, mod, flags in variants:
                res_d: dict = {}
                swp_d: dict = {}
                trk = _build_round(mod, frames, ctx, scale, icon_frac, spawns, walls, tk,
                                   new_flags=flags, rescued=res_d, swapped=swp_d)
                if gt_frames is not None:
                    _collect_trk_preds(preds_by_cond[name], m, rnum, trk)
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
                if gt_frames is not None:
                    _collect_trk_preds(preds_by_cond["saved"], m, rnum, saved_idx[sk])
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
    localized_results: dict[str, dict] | None = None
    if gt_frames is not None:
        localized_results = {
            name: evaluate_localized(
                gt_frames,
                preds_by_cond[name],
                icon_frac_by_map,
                tol_d=a.gt_tol_d,
                valid_by_key=valid_by_key,
                exclude_invalid=True,
                confirmed_only=a.gt_confirmed_only,
                require_in_valid=True,
            )
            for name in stats
        }
        _print_localized_table(localized_results)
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
        if localized_results is not None:
            out["localized"] = localized_results
        Path(a.json).write_text(json.dumps(out, ensure_ascii=False, indent=2), "utf-8")


if __name__ == "__main__":
    main()
