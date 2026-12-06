"""本番相当（1 周目 + 2 周目 priors_for 照合）で detections.json を生成するツール。

将来のフレーム画像取得時に、本番 `vreplay/tactics.py::_agent_tracks` と同じ照合設定
（`tactics.agent_match` および `tactics.agent_temporal`）で 1 周目＋2 周目照合を実行し、
`tools/track_coverage.py` / `tools/track_measure.py` 互換の `detections.json` を出力する。
形式拡張として、各検出に第 2 候補スコア（`second_score`）、各フレームに未割当てドット
（`unassigned`）を保存する。

注意（本番 `_agent_tracks` との差）:
  本番 `vreplay/tactics.py::_agent_tracks` は各フレームの `AG.match` 呼び出しに
  HUD 由来の生存人数 `alive`（`alive_fn`）と開幕位置マスク `team_masks`（`opening_fn`）
  を渡すが、本ツールはミニマップ画像と `report.json` のみを入力とするため `alive` と
  `team_masks` を渡していない。

使い方:
  python tools/build_detections.py <frames_manifest.json> <report.json> --out <detections.json>
      [--background background.png] [--config config/default.yaml]
      [--temporal] [--icon-frac 0.058]
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import cv2
import numpy as np
import yaml

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools import track_measure as TM_TOOL  # noqa: E402
from vreplay import agents as AG           # noqa: E402
from vreplay import tactics as TT          # noqa: E402


def _temporal_params(cfg: dict, force_temporal: bool = False) -> dict | None:
    """config の tactics.agent_temporal を返す。force_temporal=True なら enabled=false でも展開する。"""
    tp = TT._agent_temporal(cfg)
    if tp is not None or not force_temporal:
        return tp
    raw = (cfg.get("tactics") or {}).get("agent_temporal") or {}
    return {
        "window": float(raw.get("window", 2.5)),
        "strong": float(raw.get("strong", 0.66)),
        "match": {
            "prior_bonus": float(raw.get("bonus", 0.08)),
            "prior_move": float(raw.get("max_move", 0.08)),
            "prior_relax": float(raw.get("relax", 0.06)),
            "prior_search": bool(raw.get("search", True)),
        },
    }


def _enrich_found(found: list[dict]) -> list[dict]:
    """下流互換キー（team, agent, x, y, score）を保ちつつ second_score 等の診断情報を付与する。

    `margin` が 0.0（フォールバック検出等）または欠けている場合は `second_score` を付けない。
    """
    out: list[dict] = []
    for e in found or []:
        item = dict(e)
        margin = item.get("margin")
        if "score" in item and margin is not None and float(margin) > 0.0:
            item["second_score"] = round(float(item["score"]) - float(margin), 2)
        out.append(item)
    return out


def _compact_unassigned(debug: list[dict]) -> list[dict]:
    """AG.match の debug 出力から未割当てドットの診断情報を抽出する。"""
    out: list[dict] = []
    for d in debug or []:
        out.append({
            "x": d.get("x"),
            "y": d.get("y"),
            "color": d.get("color"),
            "agent": d.get("agent"),
            "score": d.get("score"),
            "second": d.get("second"),
            "second_agent": d.get("second_agent"),
            "ring": d.get("ring"),
            "reason": d.get("reason"),
        })
    return out


def generate_detections(
    frames_by_round: dict[int, list[tuple[float, np.ndarray]]],
    agent_teams: dict[int, list[str]],
    color_team: dict[str, int] | callable,
    icons: dict[str, np.ndarray],
    cfg: dict | None = None,
    *,
    icon_frac: float = TT.ICON_FRAC,
    background: np.ndarray | None = None,
    mask: np.ndarray | None = None,
    neg_icons: dict[str, np.ndarray] | None = None,
    deaths_by_round: dict[int, dict[tuple[int, str], float]] | None = None,
    force_temporal: bool = False,
    filter_invalid: bool = False,
    spawns: dict | None = None,
    spawn_window: float = 8.0,
) -> dict:
    """各ラウンドのミニマップ画像列に対して 1 周目＋2 周目 priors_for 照合を行い、
    拡張 detections.json 形式の辞書を返す。
    """
    cfg = cfg or {}
    am = TT._agent_match_params(cfg)
    tk = TT._track_params(cfg)
    tp = _temporal_params(cfg, force_temporal=force_temporal)
    ct_fn = color_team if callable(color_team) else (lambda _n, _c=color_team: _c)
    if neg_icons is None and am.get("neg_diff") is not None:
        neg_icons = AG.load_neg_icons()

    out_frames: list[dict] = []
    for rnum in sorted(frames_by_round):
        items = sorted(frames_by_round[rnum], key=lambda x: float(x[0]))
        if not items:
            continue
        ct = ct_fn(rnum)
        deaths_n = (deaths_by_round or {}).get(rnum)

        def run_one(mm: np.ndarray, t: float, prior: list[dict] | None = None) -> tuple[list[dict], list[dict]]:
            dbg: list[dict] = []
            kw = {"prior": prior, **tp["match"]} if (prior and tp is not None) else {}
            m_use = mask if mask is not None and mask.shape[:2] == mm.shape[:2] else None
            b_use = background if background is not None and background.shape[:2] == mm.shape[:2] else None
            found = AG.match(
                mm, icons, agent_teams, ct, icon_frac=icon_frac,
                mask=m_use, background=b_use, neg_icons=neg_icons, debug=dbg,
                elapsed=float(t), spawns=spawns, spawn_window=float(spawn_window),
                **am, **kw,
            )
            found = AG.drop_dead(found, t, deaths_n, tk["death_grace"])
            return found, dbg

        times = [float(t) for t, _ in items]
        valids = [TT.is_valid_minimap_frame(mm, mask) for _, mm in items]
        pass1 = [
            ([], []) if (filter_invalid and not v) else run_one(mm, float(t))
            for (t, mm), v in zip(items, valids)
        ]
        results = [f for f, _ in pass1]
        debugs = [d for _, d in pass1]

        if tp is not None and len(items) > 1:
            def rematch_cb(k: int, pr: list[dict]) -> list[dict]:
                if filter_invalid and not valids[k]:
                    return []
                f2, d2 = run_one(items[k][1], times[k], prior=pr)
                debugs[k] = d2
                return f2

            results = AG.rematch_with_priors(
                times, results, rematch_cb,
                window=tp["window"], strong=tp["strong"],
            )

        for t, found, dbg, v in zip(times, results, debugs, valids):
            out_frames.append({
                "round": int(rnum),
                "t": round(t, 2),
                "valid": bool(v),
                "found": _enrich_found(found),
                "unassigned": _compact_unassigned(dbg),
            })

    return {
        "icon_frac": float(icon_frac),
        "temporal": tp is not None,
        "frames": out_frames,
    }


def _color_team_from_report(rep: dict) -> callable:
    """report.json の tactics.rounds[r].side1 からラウンドごとの色→チーム対応を返す。"""
    rounds_tac = (rep.get("tactics") or {}).get("rounds") or {}

    def fn(rnum: int) -> dict[str, int]:
        rt = rounds_tac.get(str(rnum)) or {}
        side1 = TT._canon(rt.get("side1"))
        if side1 == TT.ATTACK:
            return {"warm": 1, "cool": 2}
        if side1 == TT.DEFENSE:
            return {"cool": 1, "warm": 2}
        return {"warm": 1, "cool": 2}

    return fn


def main() -> None:
    ap = argparse.ArgumentParser(description="フレーム画像から 2 周目照合付き detections.json を生成する")
    ap.add_argument("manifest", help="[{round, t, image}] の JSON ファイル")
    ap.add_argument("report", help="report.json のパス")
    ap.add_argument("--out", required=True, help="出力先 detections.json")
    ap.add_argument("--background", help="background.png のパス")
    ap.add_argument("--map-icon", help="公式マップ画像（RGBA PNG）のパス")
    ap.add_argument("--config", default=str(ROOT / "config" / "default.yaml"))
    ap.add_argument("--temporal", action="store_true", help="config で false でも 2 周目照合を有効化する")
    ap.add_argument("--filter-invalid", action="store_true", help="無効ミニマップフレームの照合をスキップする")
    ap.add_argument("--icon-frac", type=float, default=TT.ICON_FRAC)
    a = ap.parse_args()

    manifest = json.loads(Path(a.manifest).read_text("utf-8"))
    rep = json.loads(Path(a.report).read_text("utf-8"))
    cfg = yaml.safe_load(Path(a.config).read_text("utf-8")) or {}

    agent_teams: dict[int, list[str]] = {1: [], 2: []}
    for p in rep.get("players") or []:
        tm = int(p["team"])
        if tm in agent_teams:
            agent_teams[tm].append(p["agent"])

    all_agents = [ag for ags in agent_teams.values() for ag in ags]
    icons = AG.load_icons(cfg, all_agents)
    bg = cv2.imread(a.background, cv2.IMREAD_COLOR) if a.background else None

    frames_by_round: dict[int, list[tuple[float, np.ndarray]]] = {}
    deaths_by_round: dict[int, dict[tuple[int, str], float]] = {}
    for item in manifest:
        rnum = int(item["round"])
        img = cv2.imread(str(item["image"]), cv2.IMREAD_COLOR)
        if img is None:
            raise FileNotFoundError(f"フレーム画像を読み込めません: {item['image']}")
        frames_by_round.setdefault(rnum, []).append((float(item["t"]), img))
        if rnum not in deaths_by_round:
            deaths_by_round[rnum] = TM_TOOL.context(rep, rnum)["deaths"]

    mask = None
    shape = bg.shape if bg is not None else next(
        (v[0][1].shape for v in frames_by_round.values() if v), None
    )
    T = (rep.get("tactics") or {}).get("transform")
    if a.map_icon and T and shape is not None:
        p_icon = Path(a.map_icon)
        if p_icon.exists():
            art = cv2.imdecode(np.fromfile(str(p_icon), np.uint8), cv2.IMREAD_UNCHANGED)
            if art is not None and art.ndim == 3 and art.shape[2] >= 4:
                from vreplay import minimap as MM
                mask = MM.warp_art(art[:, :, 3], T, shape) > 128
    if mask is None and bg is not None:
        from vreplay import minimap as MM
        mask = MM.map_mask(bg)

    placed = (rep.get("tactics") or {}).get("callouts_placed")
    spawns = TT._spawns_of(placed) or None
    spawn_window = float((cfg.get("tactics") or {}).get("spawn_window_seconds", 8.0))
    out = generate_detections(
        frames_by_round, agent_teams, _color_team_from_report(rep), icons, cfg,
        icon_frac=a.icon_frac, background=bg, mask=mask, deaths_by_round=deaths_by_round,
        force_temporal=a.temporal, filter_invalid=a.filter_invalid,
        spawns=spawns, spawn_window=spawn_window,
    )
    out_path = Path(a.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(out, ensure_ascii=False, indent=2), "utf-8")


if __name__ == "__main__":
    main()
