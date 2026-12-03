"""差分検出（cand - base）の無作為サンプル・目視パネル生成・Precision 集計ツール。

使い方:
  # サンプル抽出 + パネル / コンタクトシート / cases.json / classification.csv 生成
  python tools/precision_sample.py --base-data <A_dir> --cand-data <B_dir> --out <out_dir>

  # 記入済み classification.csv から Precision を集計
  python tools/precision_sample.py --out <out_dir> --aggregate
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import random
import sys
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

VALID_VERDICTS = ("本物", "誤同定", "偽位置", "重複")

DEFAULT_FRAME_ROOTS: dict[str, Path] = {
    "haven": Path(r"C:\Users\Aokki\r4_work\haven\frames"),
    "lotus": Path(r"C:\Users\Aokki\r4_work\lotus\frames"),
    "split": Path(r"C:\Users\Aokki\r4_work\split\frames"),
    "ascent": Path(r"C:\Users\Aokki\det2_work\vod\ascent\frames"),
    "summit": Path(r"C:\Users\Aokki\det2_work\vod\summit\frames"),
    "sunset": Path(r"C:\Users\Aokki\det2_work\vod\sunset\frames"),
}


def _discover_maps(cand_root: Path) -> list[str]:
    return sorted(p.name for p in cand_root.iterdir() if p.is_dir() and (p / "detections.json").exists())


def _index_found(det_path: Path) -> tuple[dict[tuple[int, int, int, str], dict], dict[tuple[int, int], list[dict]], float | None]:
    """detections.json から (round, t_int, team, agent) -> found とフレーム別 found を作る。"""
    if not det_path.exists():
        return {}, {}, None
    data = json.loads(det_path.read_text("utf-8"))
    icon_frac = data.get("icon_frac")
    by_key: dict[tuple[int, int, int, str], dict] = {}
    by_frame: dict[tuple[int, int], list[dict]] = {}
    for fr in data.get("frames") or []:
        rnum = int(fr["round"])
        t_int = int(round(float(fr["t"])))
        found = fr.get("found") or []
        by_frame[(rnum, t_int)] = found
        for item in found:
            k = (rnum, t_int, int(item["team"]), str(item["agent"]))
            if k not in by_key:
                by_key[k] = {**item, "t": float(fr["t"])}
    return by_key, by_frame, icon_frac


def extract_diff_cases(base_root: Path, cand_root: Path) -> list[dict]:
    """(map, round, t, team, agent) が cand にあって base に無い found を抽出してソート順で返す。"""
    cases: list[dict] = []
    for m in _discover_maps(cand_root):
        cand_by_key, cand_by_frame, icon_frac = _index_found(cand_root / m / "detections.json")
        base_by_key, _, _ = _index_found(base_root / m / "detections.json")
        for key in sorted(cand_by_key.keys()):
            if key in base_by_key:
                continue
            rnum, t_int, team, agent = key
            item = cand_by_key[key]
            frame_found = cand_by_frame.get((rnum, t_int), [])
            x, y = float(item["x"]), float(item["y"])
            nearest = []
            for other in frame_found:
                ok = (int(other["team"]), str(other["agent"]))
                if ok == (team, agent):
                    continue
                d = math.hypot(x - float(other["x"]), y - float(other["y"]))
                nearest.append({
                    "team": int(other["team"]),
                    "agent": str(other["agent"]),
                    "score": float(other.get("score", 0.0)),
                    "dist": round(d, 4),
                    "x": float(other["x"]),
                    "y": float(other["y"]),
                })
            nearest.sort(key=lambda z: z["dist"])
            cases.append({
                "map": m,
                "round": rnum,
                "t": t_int,
                "team": team,
                "agent": agent,
                "x": x,
                "y": y,
                "score": float(item.get("score", 0.0)),
                "icon_frac": icon_frac,
                "nearest": nearest[:3],
                "frame_found": [
                    {
                        "team": int(f["team"]),
                        "agent": str(f["agent"]),
                        "x": float(f["x"]),
                        "y": float(f["y"]),
                        "score": float(f.get("score", 0.0)),
                    }
                    for f in frame_found
                ],
            })
    cases.sort(key=lambda c: (c["map"], c["round"], c["t"], c["team"], c["agent"]))
    return cases


def sample_cases(cases: list[dict], n: int = 40, seed: int = 20261203) -> list[dict]:
    """seed 固定で最大 n 件を無作為抽出し、case_000.. の id を付与する。"""
    rng = random.Random(seed)
    k = min(n, len(cases))
    picked = rng.sample(cases, k) if k > 0 else []
    out: list[dict] = []
    for idx, c in enumerate(picked):
        out.append({"id": f"case_{idx:03d}", **c})
    return out


def find_frame_path(map_name: str, round_num: int, t_int: int,
                    frame_roots: dict[str, Path] | None = None) -> Path | None:
    roots = frame_roots if frame_roots is not None else DEFAULT_FRAME_ROOTS
    root = roots.get(map_name.lower())
    if not root:
        return None
    p = root / f"r{round_num:02d}_t{t_int:02d}.png"
    return p if p.exists() else None


def _draw_panel(case: dict, frame_path: Path, out_path: Path) -> bool:
    """(a) 全体フレーム + マーカー、(b) 対象周辺ズーム、(c) 証拠テキストの 1 枚 PNG を描く。"""
    raw = np.fromfile(str(frame_path), dtype=np.uint8)
    img = cv2.imdecode(raw, cv2.IMREAD_COLOR)
    if img is None:
        return False
    h, w = img.shape[:2]

    # (a) 全体ビュー（2x 拡大で見やすくする）
    scale = 2
    full = cv2.resize(img, (w * scale, h * scale), interpolation=cv2.INTER_NEAREST)
    fw, fh = w * scale, h * scale
    for f in case.get("frame_found") or []:
        is_target = (int(f["team"]) == case["team"] and str(f["agent"]) == case["agent"])
        px, py = int(round(f["x"] * fw)), int(round(f["y"] * fh))
        color = (0, 0, 255) if is_target else (0, 220, 0)
        rad = 12 if is_target else 8
        thick = 2 if is_target else 1
        cv2.circle(full, (px, py), rad, color, thick)
        label = f"T{f['team']} {f['agent'][:3]}"
        cv2.putText(full, label, (max(2, px - 18), max(12, py - rad - 3)),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.36, color, 1, cv2.LINE_AA)

    # (b) 対象周辺ズーム（半幅 0.14 の切り抜きを fh x fh へリサイズ）
    cx, cy = int(round(case["x"] * w)), int(round(case["y"] * h))
    half = max(24, int(round(0.14 * max(w, h))))
    x0, y0 = max(0, cx - half), max(0, cy - half)
    x1, y1 = min(w, cx + half), min(h, cy + half)
    crop = img[y0:y1, x0:x1]
    zoom = cv2.resize(crop, (fh, fh), interpolation=cv2.INTER_NEAREST)
    # ズーム画像上にも対象中心と近傍マーカーを描く
    zx = int(round((cx - x0) / max(1, x1 - x0) * fh))
    zy = int(round((cy - y0) / max(1, y1 - y0) * fh))
    cv2.drawMarker(zoom, (zx, zy), (0, 0, 255), cv2.MARKER_CROSS, 24, 2)

    # (c) 証拠テキスト欄（右・下ではなく下部に統一して横幅に収める）
    top = np.hstack([full, zoom])
    tw = top.shape[1]
    txt_h = 120
    txt_panel = np.full((txt_h, tw, 3), 24, dtype=np.uint8)

    n0 = case["nearest"][0] if case.get("nearest") else None
    n1 = case["nearest"][1] if len(case.get("nearest") or []) > 1 else None
    nearest_s = (f"T{n0['team']} {n0['agent']} sc={n0['score']:.2f} d={n0['dist']:.3f}"
                 if n0 else "none")
    second_s = (f" | 2nd: T{n1['team']} {n1['agent']} sc={n1['score']:.2f} d={n1['dist']:.3f}"
                if n1 else "")
    lines = [
        f"{case['id']}  {case['map']} R{case['round']:02d} t={case['t']}s  |  "
        f"Target: T{case['team']} {case['agent']}  score={case['score']:.2f}  "
        f"pos=({case['x']:.3f}, {case['y']:.3f})",
        f"Nearest other found: {nearest_s}{second_s}",
        f"Frame found count: {len(case.get('frame_found') or [])}   (Red=Target, Green=Other found)",
    ]
    for i, ln in enumerate(lines):
        cv2.putText(txt_panel, ln, (14, 30 + i * 32),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.58, (235, 235, 235), 1, cv2.LINE_AA)

    panel = np.vstack([top, txt_panel])
    out_path.parent.mkdir(parents=True, exist_ok=True)
    ok, buf = cv2.imencode(".png", panel)
    if not ok:
        return False
    out_path.write_bytes(buf.tobytes())
    return True


def _build_contact_sheets(panel_items: list[tuple[dict, Path | None]], out_dir: Path, per_sheet: int = 4) -> list[Path]:
    """4 件ごとの 2x2 コンタクトシート PNG を生成する。"""
    sheets: list[Path] = []
    if not panel_items:
        return sheets
    tile_w, tile_h = 640, 420
    for s_idx in range(0, len(panel_items), per_sheet):
        chunk = panel_items[s_idx:s_idx + per_sheet]
        tiles: list[np.ndarray] = []
        for case, p_path in chunk:
            if p_path and p_path.exists():
                im = cv2.imdecode(np.fromfile(str(p_path), dtype=np.uint8), cv2.IMREAD_COLOR)
                if im is not None:
                    tiles.append(cv2.resize(im, (tile_w, tile_h), interpolation=cv2.INTER_AREA))
                    continue
            ph = np.full((tile_h, tile_w, 3), 40, dtype=np.uint8)
            cv2.putText(ph, f"{case['id']} NO FRAME ({case['map']} R{case['round']} t={case['t']})",
                        (24, tile_h // 2), cv2.FONT_HERSHEY_SIMPLEX, 0.65, (200, 200, 200), 1, cv2.LINE_AA)
            tiles.append(ph)
        while len(tiles) < per_sheet:
            tiles.append(np.full((tile_h, tile_w, 3), 20, dtype=np.uint8))
        grid = np.vstack([np.hstack(tiles[0:2]), np.hstack(tiles[2:4])])
        sp = out_dir / f"contact_{s_idx // per_sheet:02d}.png"
        ok, buf = cv2.imencode(".png", grid)
        if ok:
            sp.write_bytes(buf.tobytes())
            sheets.append(sp)
    return sheets


def run_sample(base_root: Path, cand_root: Path, out_dir: Path,
               n: int = 40, seed: int = 20261203,
               frame_roots: dict[str, Path] | None = None,
               force: bool = False) -> dict:
    """差分抽出・サンプル・パネル / コンタクトシート・cases.json・classification.csv を生成する。"""
    csv_path = out_dir / "classification.csv"
    if csv_path.exists() and not force:
        raise FileExistsError(
            f"classification.csv already exists (may contain manual labels): {csv_path}; pass force=True / --force to overwrite"
        )
    out_dir.mkdir(parents=True, exist_ok=True)
    panels_dir = out_dir / "panels"
    panels_dir.mkdir(parents=True, exist_ok=True)

    pop = extract_diff_cases(base_root, cand_root)
    sampled = sample_cases(pop, n=n, seed=seed)

    panel_items: list[tuple[dict, Path | None]] = []
    for c in sampled:
        fpath = find_frame_path(c["map"], c["round"], c["t"], frame_roots=frame_roots)
        p_out = panels_dir / f"{c['id']}.png"
        if fpath is not None and _draw_panel(c, fpath, p_out):
            c["panel"] = str(p_out.relative_to(out_dir)).replace("\\", "/")
            panel_items.append((c, p_out))
        else:
            c["panel"] = None
            panel_items.append((c, None))

    sheets = _build_contact_sheets(panel_items, out_dir, per_sheet=4)

    cases_payload = {
        "population_count": len(pop),
        "sample_count": len(sampled),
        "seed": seed,
        "cases": sampled,
        "contact_sheets": [s.name for s in sheets],
    }
    (out_dir / "cases.json").write_text(json.dumps(cases_payload, ensure_ascii=False, indent=2), "utf-8")

    with (out_dir / "classification.csv").open("w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(["id", "verdict", "note"])
        for c in sampled:
            writer.writerow([c["id"], "", ""])

    return cases_payload


def aggregate_classification(csv_path: Path, json_out: Path | None = None) -> dict:
    """記入済み classification.csv から Precision と内訳を集計する。"""
    counts = {v: 0 for v in VALID_VERDICTS}
    unclassified = 0
    total_rows = 0
    with csv_path.open("r", encoding="utf-8", newline="") as fh:
        reader = csv.DictReader(fh)
        for row in reader:
            total_rows += 1
            v = (row.get("verdict") or "").strip()
            if not v:
                unclassified += 1
                continue
            if v not in counts:
                raise ValueError(f"Unknown verdict {v!r} for id={row.get('id')!r}; expected one of {VALID_VERDICTS}")
            counts[v] += 1

    classified = sum(counts.values())
    precision = (counts["本物"] / classified) if classified > 0 else 0.0
    summary = {
        "total_rows": total_rows,
        "classified": classified,
        "unclassified": unclassified,
        "precision": round(precision, 4),
        "counts": counts,
    }
    if json_out is not None:
        json_out.parent.mkdir(parents=True, exist_ok=True)
        json_out.write_text(json.dumps(summary, ensure_ascii=False, indent=2), "utf-8")
    return summary


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base-data")
    ap.add_argument("--cand-data")
    ap.add_argument("--n", type=int, default=40)
    ap.add_argument("--seed", type=int, default=20261203)
    ap.add_argument("--out", required=True)
    ap.add_argument("--aggregate", action="store_true")
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args()

    out_dir = Path(a.out)
    if a.aggregate:
        csv_path = out_dir / "classification.csv"
        if not csv_path.exists():
            raise SystemExit(f"classification.csv not found: {csv_path}")
        summary = aggregate_classification(csv_path, out_dir / "precision_summary.json")
        (out_dir / "precision.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), "utf-8")
        print(f"Classified: {summary['classified']}/{summary['total_rows']} (unclassified={summary['unclassified']})")
        print(f"Precision: {summary['precision'] * 100:.1f}% ({summary['counts']['本物']}/{summary['classified']})")
        for k, v in summary["counts"].items():
            print(f"  {k}: {v}")
        return

    if not a.base_data or not a.cand_data:
        raise SystemExit("--base-data and --cand-data are required unless --aggregate is specified")

    try:
        res = run_sample(Path(a.base_data), Path(a.cand_data), out_dir, n=a.n, seed=a.seed, force=a.force)
    except FileExistsError as exc:
        raise SystemExit(str(exc))
    n_panels = sum(1 for c in res["cases"] if c["panel"] is not None)
    print(f"Population: {res['population_count']} | Sampled: {res['sample_count']} | Panels: {n_panels} | Sheets: {len(res['contact_sheets'])}")


if __name__ == "__main__":
    main()
