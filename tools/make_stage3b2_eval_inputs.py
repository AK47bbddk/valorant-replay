#!/usr/bin/env python3
"""Build Pre-ID YOLO conf=0.15 matched subset JSON and dev130 ability_other negative crops.

accuracy-stage3b-2. Reads Stage 0/1/2 artifacts only (never reads test_sealed / ascent / summit).
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from collections import defaultdict
from pathlib import Path
from typing import Final

import cv2
import numpy as np
from PIL import Image

REPO_ROOT: Final[Path] = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))
sys.path.insert(0, str(REPO_ROOT / "tools"))

import eval_icon_cls as EV  # noqa: E402

FORBIDDEN_MAPS: Final[tuple[str, ...]] = ("ascent", "summit")
PATCH: Final[int] = 32
DEFAULT_GT: Final[Path] = Path(r"C:\Users\Aokki\accuracy_stage0_work\confirmed_gt_dev_full130.json")
DEFAULT_STAGE1_RUN: Final[Path] = Path(r"C:\Users\Aokki\accuracy_stage1_work\runs\stage1_final")
DEFAULT_YOLO_ONNX: Final[Path] = Path(r"C:\Users\Aokki\accuracy_stage2_work\minimap_yolo_640.onnx")
DEFAULT_MAP_ICONS: Final[Path] = Path(r"C:\Users\Aokki\barrier_v2_data\map_icons")
DEFAULT_ICONS_DIR: Final[Path] = Path(r"C:\Users\Aokki\accuracy_stage3b_work\colab_assets\icons_minimap")
DEFAULT_MODEL: Final[Path] = Path(r"C:\Users\Aokki\accuracy_stage3b_work\models\icon_cls.onnx")
DEFAULT_META: Final[Path] = Path(r"C:\Users\Aokki\accuracy_stage3b_work\models\icon_cls_meta.json")


def guard_dev_frames(frames: list[dict]) -> list[dict]:
    """Validate that only confirmed dev frames are present and reject test_sealed maps."""
    out = []
    for fr in frames:
        if fr.get("is_human_confirmed") is not True:
            continue
        m = str(fr.get("map", "")).lower()
        if m in FORBIDDEN_MAPS or fr.get("split", "dev") != "dev":
            raise SystemExit(f"Refusing non-dev / test_sealed frame: {fr.get('frame_id')} ({m}, {fr.get('split')})")
        out.append(fr)
    return out


def pos_match(gt_pts: list[dict], pred_pts: list[dict], tol: float) -> list[tuple[int, int, float]]:
    """Greedy 1-to-1 distance-sorted position match matching eval_stage2_pos_only.py."""
    used_g: set[int] = set()
    used_p: set[int] = set()
    pairs: list[tuple[int, int, float]] = []
    cands = sorted(
        (math.hypot(float(g["x"]) - float(p["x"]), float(g["y"]) - float(p["y"])), gi, pj)
        for gi, g in enumerate(gt_pts)
        for pj, p in enumerate(pred_pts)
        if math.hypot(float(g["x"]) - float(p["x"]), float(g["y"]) - float(p["y"])) <= tol
    )
    for d, gi, pj in cands:
        if gi in used_g or pj in used_p:
            continue
        used_g.add(gi)
        used_p.add(pj)
        pairs.append((gi, pj, d))
    return pairs


def _build_prod_mask(map_name: str, rep: dict, bg: np.ndarray, map_icons_dir: Path) -> np.ndarray | None:
    from vreplay import minimap as MM

    icon_path = map_icons_dir / f"{map_name}.png"
    tr = (rep.get("tactics") or {}).get("transform")
    if icon_path.exists() and tr:
        art = cv2.imdecode(np.fromfile(str(icon_path), np.uint8), cv2.IMREAD_UNCHANGED)
        if art is not None and art.ndim == 3 and art.shape[2] >= 4:
            mask = MM.warp_art(art[:, :, 3], tr, bg.shape) > 128
            if mask.any():
                return mask
    return MM.map_mask(bg)


def _crop_replicated(arr_rgb: np.ndarray, cx: int, cy: int, size: int = PATCH) -> np.ndarray:
    pad = size
    padded = cv2.copyMakeBorder(arr_rgb, pad, pad, pad, pad, cv2.BORDER_REPLICATE)
    half = size // 2
    return padded[cy + pad - half : cy + pad - half + size, cx + pad - half : cx + pad - half + size]


def generate_inputs(
    gt_path: Path,
    stage1_run: Path,
    yolo_onnx: Path,
    map_icons_dir: Path,
    out_dir: Path,
    *,
    conf_thres: float = 0.15,
    icons_dir: Path | None = None,
    cls_model: Path | None = None,
    cls_meta: Path | None = None,
) -> dict[str, object]:
    """Generate Pre-ID YOLO matched subset JSON and dev130 ability_other negative crops."""
    from vreplay import yolo_onnx as YO

    gt_raw = json.loads(gt_path.read_text(encoding="utf-8"))
    dev_frames = guard_dev_frames(gt_raw["frames"])

    icf_by_map: dict[str, float] = {}
    masks_by_map: dict[str, np.ndarray | None] = {}
    for m in ("haven", "lotus", "split", "sunset"):
        det = json.loads((stage1_run / m / "detections.json").read_text(encoding="utf-8"))
        rep = json.loads((stage1_run / m / "report.json").read_text(encoding="utf-8"))
        bg = cv2.imread(str(stage1_run / m / "background.png"))
        icf_by_map[m] = float(det["icon_frac"])
        masks_by_map[m] = _build_prod_mask(m, rep, bg, map_icons_dir)

    sess = YO.load_session(yolo_onnx)
    if sess is None:
        raise SystemExit(f"Failed to load YOLO ONNX: {yolo_onnx}")

    roots = {m: Path(r) for m, r in EV.DEFAULT_FRAME_ROOTS.items()}
    match_team: dict[tuple[str, str, int], set[str]] = defaultdict(set)
    for fr in dev_frames:
        for p in fr["players"]:
            match_team[(str(fr["match_id"]), fr["map"].lower(), int(p["team"]))].add(EV.norm_name(p["agent"]))

    neg_dir = out_dir / "neg_dev130_yolo_ability_236"
    neg_dir.mkdir(parents=True, exist_ok=True)
    for old_png in neg_dir.glob("*.png"):
        old_png.unlink()

    subset_rows: list[dict] = []
    yolo_center_crops: list[dict] = []
    neg_crops_rgb: list[np.ndarray] = []
    neg_sources: list[dict] = []
    dists_px: list[float] = []
    total_preds = 0
    total_ab = 0
    used_maps: set[str] = set()

    for fr in dev_frames:
        m = fr["map"].lower()
        used_maps.add(m)
        img_path = roots[m] / f"r{int(fr['round']):02d}_t{int(round(float(fr['t']))):02d}.png"
        img_bgr = cv2.imread(str(img_path))
        if img_bgr is None:
            raise FileNotFoundError(img_path)
        h, w = img_bgr.shape[:2]
        img_rgb = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2RGB)
        mask = masks_by_map[m]
        m_u = mask if (mask is not None and mask.shape[:2] == (h, w)) else None
        res = YO.detect_minimap_objects(img_bgr, session=sess, agent_conf=0.10, iou_thres=0.45, mask=m_u)
        preds = [d for d in (res or {}).get("agents", []) if d["conf"] >= conf_thres]
        total_preds += len(preds)
        icf = float(fr.get("icon_frac") or icf_by_map[m])
        pairs = pos_match(fr["players"], preds, 1.0 * icf)

        mk = str(fr["match_id"])
        rmap = sorted(match_team[(mk, m, 1)] | match_team[(mk, m, 2)])
        for gi, pj, dist_norm in pairs:
            g = fr["players"][gi]
            pr = preds[pj]
            d_px = dist_norm * h
            dists_px.append(d_px)
            subset_rows.append({
                "frame_id": fr["frame_id"],
                "player_idx": gi,
                "x": round(float(g["x"]), 3),
                "y": round(float(g["y"]), 3),
                "pred_x": round(float(pr["x"]), 4),
                "pred_y": round(float(pr["y"]), 4),
                "yolo_conf": round(float(pr["conf"]), 4),
                "dist_px": round(float(d_px), 3),
                "agent": EV.norm_name(g["agent"]),
                "team": int(g["team"]),
                "visible_state": g.get("visible_state", "clear"),
            })
            ycx, ycy = int(round(pr["x"] * w)), int(round(pr["y"] * h))
            yolo_center_crops.append({
                "crop": _crop_replicated(img_rgb, ycx, ycy, PATCH),
                "agent": EV.norm_name(g["agent"]),
                "team": int(g["team"]),
                "roster_team": sorted(match_team[(mk, m, int(g["team"]))]),
                "roster_match": rmap,
                "player_idx": gi,
                "state": g.get("visible_state", "clear"),
                "map": m,
                "match": f"{mk}/{m}",
                "frame_id": fr["frame_id"],
                "x": round(float(g["x"]), 3),
                "y": round(float(g["y"]), 3),
            })

        for ab in (res or {}).get("abilities", []):
            total_ab += 1
            cx, cy = int(round(ab["x"] * w)), int(round(ab["y"] * h))
            if cx - PATCH // 2 < 0 or cy - PATCH // 2 < 0 or cx + PATCH // 2 > w or cy + PATCH // 2 > h:
                continue
            min_d = min((math.hypot(ab["x"] - g["x"], ab["y"] - g["y"]) for g in fr["players"]), default=999.0)
            if min_d > 1.5 * icf:
                crop = img_rgb[cy - PATCH // 2 : cy + PATCH // 2, cx - PATCH // 2 : cx + PATCH // 2]
                fname = f"neg_ab_{len(neg_crops_rgb):04d}_{fr['frame_id']}.png"
                Image.fromarray(crop).save(neg_dir / fname)
                neg_crops_rgb.append(crop)
                neg_sources.append({
                    "file": fname,
                    "frame_id": fr["frame_id"],
                    "map": m,
                    "conf": round(float(ab["conf"]), 4),
                    "min_gt_dist_d": round(float(min_d / icf), 3),
                })

    out_dir.mkdir(parents=True, exist_ok=True)
    subset_path = out_dir / "preid_yolo_c15_1011_subset.json"
    subset_path.write_text(json.dumps(subset_rows, indent=2, ensure_ascii=False), encoding="utf-8")

    meta_out: dict[str, object] = {
        "conf_thres": conf_thres,
        "tol_d": 1.0,
        "gt_total": sum(len(f["players"]) for f in dev_frames),
        "yolo_total_preds": total_preds,
        "matched_count": len(subset_rows),
        "pos_recall": len(subset_rows) / sum(len(f["players"]) for f in dev_frames),
        "pos_precision": len(subset_rows) / total_preds if total_preds else 0.0,
        "dist_px": {
            "mean": float(np.mean(dists_px)),
            "p50": float(np.percentile(dists_px, 50)),
            "p95": float(np.percentile(dists_px, 95)),
        },
        "maps": sorted(used_maps),
        "forbidden_found": [m for m in used_maps if m in FORBIDDEN_MAPS],
    }

    if icons_dir and cls_model and cls_meta and icons_dir.exists() and cls_model.exists() and cls_meta.exists():
        meta_json = json.loads(cls_meta.read_text(encoding="utf-8"))
        backend = EV.OnnxBackend(cls_model)
        tpl = EV.load_ccoeff_templates(icons_dir, meta_json["classes"])
        yc_eval = EV.eval_real(backend, meta_json, yolo_center_crops, tpl, None)
        meta_out["yolo_pred_center_reference"] = {
            k: {s: v[s] for s in ("overall", "state=clear", "overlap(partial+heavy)") if s in v}
            for k, v in yc_eval["accuracy"].items()
        }
        # Compare simplified CCOEFF max scores on dev130 positives vs ability_other negatives.
        pos_crops = EV.load_real_crops(gt_path, roots)
        pos_cc_max = np.array([EV.ccoeff_row(c["crop"], tpl, meta_json["classes"]).max() for c in pos_crops])
        neg_cc_max = np.array([EV.ccoeff_row(c, tpl, meta_json["classes"]).max() for c in neg_crops_rgb])
        thr_sweep = {
            f"{t:.2f}": {
                "pos_pass_rate": float((pos_cc_max >= t).mean()),
                "neg_reject_rate": float((neg_cc_max < t).mean()),
            }
            for t in (0.15, 0.20, 0.25, 0.30, 0.35)
        }
        ccoeff_gate = {
            "pos_ccoeff_max": EV.percentiles(pos_cc_max),
            "neg_ability_ccoeff_max": EV.percentiles(neg_cc_max),
            "min_tmpl_threshold_sweep": thr_sweep,
        }
    else:
        ccoeff_gate = None

    meta_path = out_dir / "preid_yolo_c15_1011_meta.json"
    meta_path.write_text(json.dumps(EV._jsonable(meta_out), indent=2, ensure_ascii=False), encoding="utf-8")

    neg_manifest = {
        "source": "dev130 YOLO ability_other detections (>1.5D from any GT player, in-bounds 32x32)",
        "maps": sorted(used_maps),
        "forbidden_found": [m for m in used_maps if m in FORBIDDEN_MAPS],
        "total_yolo_abilities": total_ab,
        "saved_count": len(neg_crops_rgb),
        "ccoeff_gate_check": ccoeff_gate,
        "samples": neg_sources,
    }
    (neg_dir / "manifest.json").write_text(json.dumps(EV._jsonable(neg_manifest), indent=2, ensure_ascii=False), encoding="utf-8")
    return {"subset_path": str(subset_path), "matched": len(subset_rows), "preds": total_preds, "neg_saved": len(neg_crops_rgb)}


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Build Pre-ID YOLO subset and dev130 negative crops for stage 3b-2.")
    p.add_argument("--gt", type=Path, default=DEFAULT_GT)
    p.add_argument("--stage1-run", type=Path, default=DEFAULT_STAGE1_RUN)
    p.add_argument("--yolo-onnx", type=Path, default=DEFAULT_YOLO_ONNX)
    p.add_argument("--map-icons", type=Path, default=DEFAULT_MAP_ICONS)
    p.add_argument("--icons-dir", type=Path, default=DEFAULT_ICONS_DIR)
    p.add_argument("--model", type=Path, default=DEFAULT_MODEL)
    p.add_argument("--meta", type=Path, default=DEFAULT_META)
    p.add_argument("--out-dir", type=Path, required=True)
    p.add_argument("--conf", type=float, default=0.15)
    args = p.parse_args(argv)
    res = generate_inputs(
        args.gt, args.stage1_run, args.yolo_onnx, args.map_icons, args.out_dir,
        conf_thres=args.conf, icons_dir=args.icons_dir, cls_model=args.model, cls_meta=args.meta,
    )
    print(json.dumps(res, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
