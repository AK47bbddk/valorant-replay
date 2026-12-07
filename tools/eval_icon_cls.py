#!/usr/bin/env python3
"""Evaluate the 30-class icon classifier (ONNXRuntime) - accuracy, roster masking, calibration, latency.

accuracy-stage3b-2. Pure evaluation: nothing here trains or tunes on real data, and the
temperature is read from icon_cls_meta.json (fitted on the synthetic holdout only).
test_sealed is never read.

Sections (each optional, selected by arguments):
  --synthetic-dir  synthetic holdout (generator output)  -> macro/worst class, confusion, strata
  --real-gt        dev130 GT crops (validation only)     -> GT-box accuracy, roster masks, strata,
                   5 pairs, 12x12 confusion, simplified CCOEFF baseline and score fusion
  --neg-bg-dir / --neg-dir  negatives                    -> max logit / probability distribution
  --latency        ONNXRuntime CPU latency (1T/4T, batch 1/10/20) and PyTorch-ONNX error

Example (after the Colab run put icon_cls.onnx / icon_cls_meta.json in the work folder):
  python tools/eval_icon_cls.py --model models/icon_cls.onnx --meta models/icon_cls_meta.json \
      --real-gt <confirmed_gt_dev_full130.json> --icons-dir <icons_minimap> --latency \
      --synthetic-dir <holdout> --neg-bg-dir <backgrounds_train> --out-dir <work>
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Final, Sequence

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))

PATCH: Final[int] = 32
CCOEFF_FACE_PX: Final[int] = 12
FUSION_WEIGHTS: Final[tuple[float, ...]] = (0.3, 0.5, 0.7)  # pre-registered coarse grid (no tuning on dev130)
FIVE_PAIRS: Final[tuple[tuple[str, str], ...]] = (
    ("fade", "chamber"), ("fade", "neon"), ("fade", "yoru"), ("sova", "chamber"), ("astra", "yoru"),
)
DEFAULT_FRAME_ROOTS: Final[dict[str, str]] = {
    "haven": r"C:\Users\Aokki\r4_work\haven\frames",
    "lotus": r"C:\Users\Aokki\r4_work\lotus\frames",
    "split": r"C:\Users\Aokki\r4_work\split\frames",
    "sunset": r"C:\Users\Aokki\det2_work\vod\sunset\frames",
}
FORBIDDEN_MAPS: Final[tuple[str, ...]] = ("ascent", "summit")  # test_sealed
COLAB_FRAMES_PER_MAP: Final[float] = 602.5


def norm_name(name: str) -> str:
    """Same as vreplay.agents._norm (KAY/O, Kayo -> 'kayo')."""
    return re.sub(r"[^a-z0-9]", "", (name or "").lower())


# --------------------------------------------------------------------------- backends
class OnnxBackend:
    """ONNXRuntime CPU session; input (N,3,32,32) float32 RGB [0,1] -> (N,30) logits."""

    def __init__(self, model_path: Path, threads: int = 1) -> None:
        import onnxruntime as ort

        opts = ort.SessionOptions()
        opts.intra_op_num_threads = threads
        opts.inter_op_num_threads = 1
        self.session = ort.InferenceSession(str(model_path), opts, providers=["CPUExecutionProvider"])

    def logits(self, x_uint8: np.ndarray) -> np.ndarray:
        x = np.ascontiguousarray(x_uint8.transpose(0, 3, 1, 2), dtype=np.float32) / 255.0
        return self.session.run(["logits"], {"input": x})[0]


class TorchBackend:
    """State-dict backend; used only to validate this script locally and for ONNX equivalence."""

    def __init__(self, ckpt_path: Path) -> None:
        import torch
        import train_icon_cls as T

        self.torch = torch
        self.model = T.build_model()
        self.model.load_state_dict(torch.load(ckpt_path, map_location="cpu"))
        self.model.eval()
        self._to_tensor = T.to_tensor

    def logits(self, x_uint8: np.ndarray) -> np.ndarray:
        with self.torch.no_grad():
            return self.model(self._to_tensor(x_uint8, "cpu")).numpy()


# --------------------------------------------------------------------------- numeric helpers
def softmax(z: np.ndarray, axis: int = -1) -> np.ndarray:
    z = z - z.max(axis=axis, keepdims=True)
    e = np.exp(z)
    return e / e.sum(axis=axis, keepdims=True)


def masked_probs(logits_row: np.ndarray, allowed: Sequence[int], temperature: float = 1.0) -> np.ndarray:
    """Softmax restricted to the allowed class indices (others get probability 0)."""
    out = np.zeros_like(logits_row, dtype=np.float64)
    idx = np.asarray(list(allowed), dtype=int)
    out[idx] = softmax(logits_row[idx].astype(np.float64) / temperature)
    return out


def ece_nll(probs: np.ndarray, labels: np.ndarray, bins: int = 15) -> dict[str, float]:
    conf = probs.max(1)
    correct = probs.argmax(1) == labels
    edges = np.linspace(0.0, 1.0, bins + 1)
    ece = 0.0
    for lo, hi in zip(edges[:-1], edges[1:]):
        m = (conf > lo) & (conf <= hi)
        if m.any():
            ece += m.mean() * abs(correct[m].mean() - conf[m].mean())
    nll = float(-np.log(np.clip(probs[np.arange(len(labels)), labels], 1e-12, 1.0)).mean())
    return {"ece": float(ece), "nll": nll, "n": int(len(labels))}


def accuracy(pred: np.ndarray, labels: np.ndarray, mask: np.ndarray | None = None) -> dict[str, float | int | None]:
    if mask is not None:
        pred, labels = pred[mask], labels[mask]
    n = int(len(labels))
    return {"n": n, "acc": float((pred == labels).mean()) if n else None}


def confusion(pred: np.ndarray, labels: np.ndarray, classes: Sequence[str]) -> dict[str, object]:
    k = len(classes)
    mat = np.zeros((k, k), dtype=int)
    for t, p in zip(labels, pred):
        mat[t, p] += 1
    return {"classes": list(classes), "matrix": mat.tolist()}


def worst_pairs(pred: np.ndarray, labels: np.ndarray, classes: Sequence[str], top: int = 10) -> list[dict]:
    cnt: Counter = Counter()
    for t, p in zip(labels, pred):
        if t != p:
            cnt[(classes[t], classes[p])] += 1
    return [{"true": a, "pred": b, "count": c} for (a, b), c in cnt.most_common(top)]


def pair_confusions(pred: np.ndarray, labels: np.ndarray, classes: Sequence[str]) -> dict[str, int]:
    """Misclassification count between each of the 5 specified agent pairs (either direction)."""
    idx = {c: i for i, c in enumerate(classes)}
    out: dict[str, int] = {}
    for a, b in FIVE_PAIRS:
        if a not in idx or b not in idx:
            continue
        ia, ib = idx[a], idx[b]
        out[f"{a}<->{b}"] = int(((labels == ia) & (pred == ib)).sum() + ((labels == ib) & (pred == ia)).sum())
    return out


def auc_pos_vs_neg(pos: np.ndarray, neg: np.ndarray) -> float | None:
    """P(score_pos > score_neg) with ties counted half (Mann-Whitney)."""
    if len(pos) == 0 or len(neg) == 0:
        return None
    allv = np.concatenate([pos, neg])
    order = allv.argsort(kind="mergesort")
    ranks = np.empty(len(allv))
    sorted_v = allv[order]
    i = 0
    while i < len(sorted_v):
        j = i
        while j + 1 < len(sorted_v) and sorted_v[j + 1] == sorted_v[i]:
            j += 1
        ranks[order[i : j + 1]] = (i + j) / 2.0 + 1.0
        i = j + 1
    return float((ranks[: len(pos)].sum() - len(pos) * (len(pos) + 1) / 2.0) / (len(pos) * len(neg)))


def percentiles(a: np.ndarray) -> dict[str, float]:
    if len(a) == 0:
        return {}
    qs = [0, 1, 5, 25, 50, 75, 95, 99, 100]
    return {f"p{q}": float(np.percentile(a, q)) for q in qs}


# --------------------------------------------------------------------------- synthetic holdout
def eval_synthetic(backend, meta: dict, data_dir: Path) -> dict[str, object]:
    import csv

    from PIL import Image

    classes = meta["classes"]
    idx = {c: i for i, c in enumerate(classes)}
    rows = list(csv.DictReader((data_dir / "metadata.csv").open("r", encoding="utf-8", newline="")))
    x = np.stack([np.asarray(Image.open(data_dir / "images" / r["filename"]).convert("RGB")) for r in rows])
    y = np.array([idx[norm_name(r["agent"])] for r in rows])
    logits = backend.logits(x)
    pred = logits.argmax(1)
    per_class = {c: accuracy(pred, y, y == i) for i, c in enumerate(classes)}
    accs = [v["acc"] for v in per_class.values() if v["acc"] is not None]
    vis = np.array([float(r["main_visible_ratio"]) for r in rows])
    strata: dict[str, dict] = {}
    for name, mask in {
        "visible<0.25": vis < 0.25, "visible 0.25-0.6": (vis >= 0.25) & (vis < 0.6),
        "visible 0.6-0.99": (vis >= 0.6) & (vis < 0.999), "visible=1": vis >= 0.999,
        "overlap_none": np.array([r["overlap_order"] == "none" for r in rows]),
        "overlap_other_front": np.array([r["overlap_order"] == "other_front" for r in rows]),
        "overlap_main_front": np.array([r["overlap_order"] == "main_front" for r in rows]),
        "death_marker": np.array([r["death_marker"] == "1" for r in rows]),
    }.items():
        strata[name] = accuracy(pred, y, mask)
    for color in sorted({r["ring_color"] for r in rows}):
        strata[f"ring_{color}"] = accuracy(pred, y, np.array([r["ring_color"] == color for r in rows]))
    for d in sorted({int(r["diameter_px"]) for r in rows}):
        strata[f"diam_{d}px"] = accuracy(pred, y, np.array([int(r["diameter_px"]) == d for r in rows]))
    probs_t = softmax(logits / float(meta.get("temperature", 1.0)))
    return {
        "n": int(len(y)), "micro_acc": float((pred == y).mean()), "macro_acc": float(np.mean(accs)),
        "worst_class_acc": float(np.min(accs)),
        "worst_class": min(per_class, key=lambda c: per_class[c]["acc"] if per_class[c]["acc"] is not None else 2),
        "classes_below_85": [c for c, v in per_class.items() if v["acc"] is not None and v["acc"] < 0.85],
        "per_class": per_class, "strata": strata, "worst_pairs": worst_pairs(pred, y, classes),
        "calibration_with_meta_temperature": ece_nll(probs_t, y),
        "calibration_raw_T1": ece_nll(softmax(logits), y),
        "confusion": confusion(pred, y, classes),
    }


# --------------------------------------------------------------------------- real GT crops
def load_real_crops(
    gt_path: Path, frame_roots: dict[str, Path], normalize_diam: float | None = None
) -> list[dict]:
    """32x32 crops centred on GT positions (dev/H43 only; test_sealed maps refused)."""
    import cv2
    from PIL import Image

    gt = json.loads(gt_path.read_text(encoding="utf-8"))
    # Roster is fixed per (match_id, map, team); frame headcount (occlusion, deaths) must not shrink it.
    match_team: dict[tuple[str, str, int], set[str]] = defaultdict(set)
    for fr in gt["frames"]:
        for p in fr["players"]:
            match_team[(str(fr["match_id"]), fr["map"].lower(), int(p["team"]))].add(norm_name(p["agent"]))
    for key, agents in sorted(match_team.items()):
        if len(agents) != 5:
            raise SystemExit(f"Roster for (match, map, team)={key} has {len(agents)} agents, expected 5: {sorted(agents)}")
    cache: dict[Path, Image.Image] = {}
    out: list[dict] = []
    for fr in gt["frames"]:
        m = fr["map"].lower()
        if m in FORBIDDEN_MAPS or fr.get("split", "dev") != "dev":
            raise SystemExit(f"Refusing non-dev / test_sealed frame: {fr['frame_id']} ({m}, {fr.get('split')})")
        root = frame_roots.get(fr.get("subset", "")) or frame_roots.get(m)
        if root is None:
            continue
        orig = fr.get("orig_file")
        path = (root / orig) if orig else (root / f"r{int(fr['round']):02d}_t{int(fr['t']):02d}.png")
        if not path.exists():
            continue
        im = cache.setdefault(path, Image.open(path).convert("RGB"))
        w, h = im.size
        match_key = str(fr["match_id"])
        roster_map = sorted(match_team[(match_key, m, 1)] | match_team[(match_key, m, 2)])
        arr = np.asarray(im) if (normalize_diam is not None and fr.get("icon_frac")) else None
        padded = None
        side = PATCH
        if arr is not None:
            diam = float(fr["icon_frac"]) * h
            side = max(16, int(round(PATCH * (diam / normalize_diam))))
            padded = cv2.copyMakeBorder(arr, side, side, side, side, cv2.BORDER_REPLICATE)
        for pi, p in enumerate(fr["players"]):
            cx, cy = int(round(p["x"] * w)), int(round(p["y"] * h))
            if padded is not None:
                half = side // 2
                patch = padded[cy + side - half : cy + side - half + side, cx + side - half : cx + side - half + side]
                if side != PATCH:
                    interp = cv2.INTER_AREA if side > PATCH else cv2.INTER_LINEAR
                    crop_arr = cv2.resize(patch, (PATCH, PATCH), interpolation=interp)
                else:
                    crop_arr = patch
            else:
                x0, y0 = cx - PATCH // 2, cy - PATCH // 2
                if x0 < 0 or y0 < 0 or x0 + PATCH > w or y0 + PATCH > h:
                    continue
                crop_arr = np.asarray(im.crop((x0, y0, x0 + PATCH, y0 + PATCH)))
            team = int(p["team"])
            roster = match_team[(match_key, m, team)]
            out.append({
                "crop": crop_arr,
                "agent": norm_name(p["agent"]), "team": team, "roster_team": sorted(roster),
                "roster_match": roster_map, "player_idx": pi,
                "state": p.get("visible_state", "clear"), "map": m, "match": f"{fr['match_id']}/{m}",
                "frame_id": fr["frame_id"], "x": round(float(p["x"]), 3), "y": round(float(p["y"]), 3),
            })
    return out


def load_ccoeff_templates(icons_dir: Path, classes: Sequence[str]) -> dict[str, tuple[np.ndarray, np.ndarray]]:
    """Simplified CCOEFF baseline templates: circular face of the minimapPortrait at ~12 px (BGR + mask)."""
    import cv2
    from PIL import Image

    tpl: dict[str, tuple[np.ndarray, np.ndarray]] = {}
    for c in classes:
        cand = [p for p in icons_dir.glob("*.png") if norm_name(p.stem) == c]
        if not cand:
            continue
        rgba = np.asarray(Image.open(cand[0]).convert("RGBA"))
        rgba = cv2.resize(rgba, (CCOEFF_FACE_PX, CCOEFF_FACE_PX), interpolation=cv2.INTER_AREA)
        yy, xx = np.mgrid[:CCOEFF_FACE_PX, :CCOEFF_FACE_PX]
        circle = ((yy - (CCOEFF_FACE_PX - 1) / 2) ** 2 + (xx - (CCOEFF_FACE_PX - 1) / 2) ** 2) <= (CCOEFF_FACE_PX / 2) ** 2
        mask = (circle & (rgba[:, :, 3] >= 128)).astype(np.uint8) * 255
        tpl[c] = (cv2.cvtColor(rgba[:, :, :3], cv2.COLOR_RGB2BGR), mask)
    return tpl


def ccoeff_row(crop_rgb: np.ndarray, templates: dict, classes: Sequence[str]) -> np.ndarray:
    """Max TM_CCOEFF_NORMED over the whole crop per class (0 for classes without a template)."""
    import cv2

    bgr = cv2.cvtColor(crop_rgb, cv2.COLOR_RGB2BGR)
    out = np.zeros(len(classes))
    for i, c in enumerate(classes):
        if c in templates:
            t, m = templates[c]
            res = cv2.matchTemplate(bgr, t, cv2.TM_CCOEFF_NORMED, mask=m)
            out[i] = float(np.nan_to_num(res, nan=0.0, posinf=0.0, neginf=0.0).max())
    return out


def _argmax_in(scores: np.ndarray, allowed: Sequence[int]) -> int:
    idx = np.asarray(list(allowed))
    return int(idx[int(np.argmax(scores[idx]))])


def eval_real(backend, meta: dict, crops: list[dict], templates: dict | None, subset: set | None) -> dict[str, object]:
    classes = meta["classes"]
    idx = {c: i for i, c in enumerate(classes)}
    if subset is not None:
        sample_key = next(iter(subset), None)
        if sample_key is not None and len(sample_key) == 2:
            crops = [c for c in crops if (c["frame_id"], c["player_idx"]) in subset]
        else:
            crops = [c for c in crops if (c["frame_id"], c["x"], c["y"]) in subset]
    crops = [c for c in crops if c["agent"] in idx]
    x = np.stack([c["crop"] for c in crops])
    y = np.array([idx[c["agent"]] for c in crops])
    temperature = float(meta.get("temperature", 1.0))
    logits = backend.logits(x)
    team_allowed = [[idx[a] for a in c["roster_team"] if a in idx] for c in crops]
    match_allowed = [[idx[a] for a in c["roster_match"] if a in idx] for c in crops]
    cc = np.stack([ccoeff_row(c["crop"], templates, classes) for c in crops]) if templates else None

    methods: dict[str, np.ndarray] = {
        "cls_unmasked30": logits.argmax(1),
        "cls_team5": np.array([_argmax_in(l, a) for l, a in zip(logits, team_allowed)]),
        "cls_match10": np.array([_argmax_in(l, a) for l, a in zip(logits, match_allowed)]),
    }
    if cc is not None:
        methods["ccoeff_team5"] = np.array([_argmax_in(s, a) for s, a in zip(cc, team_allowed)])
        methods["ccoeff_match10"] = np.array([_argmax_in(s, a) for s, a in zip(cc, match_allowed)])
        for w in FUSION_WEIGHTS:
            for tag, allowed in (("team5", team_allowed), ("match10", match_allowed)):
                methods[f"fusion_w{w}_{tag}"] = np.array([
                    _argmax_in((1 - w) * np.clip(s, 0, 1) + w * masked_probs(l, a, temperature), a)
                    for s, l, a in zip(cc, logits, allowed)
                ])
    states = np.array([c["state"] for c in crops])
    teams = np.array([c["team"] for c in crops])
    matches = np.array([c["match"] for c in crops])
    strata_masks = {f"state={s}": states == s for s in sorted(set(states))}
    strata_masks |= {f"match={m}": matches == m for m in sorted(set(matches))}
    strata_masks |= {f"team={t}": teams == t for t in sorted(set(teams))}
    strata_masks["overlap(partial+heavy)"] = np.isin(states, ["partial_overlap", "heavy_overlap"])
    report = {
        name: {"overall": accuracy(p, y), **{s: accuracy(p, y, m) for s, m in strata_masks.items()}}
        for name, p in methods.items()
    }
    probs_match = np.stack([masked_probs(l, a, temperature) for l, a in zip(logits, match_allowed)])
    probs_match_raw = np.stack([masked_probs(l, a, 1.0) for l, a in zip(logits, match_allowed)])
    support = Counter(c["agent"] for c in crops)
    p10 = methods["cls_match10"]
    return {
        "n": int(len(y)), "support_per_class": dict(sorted(support.items())),
        "matches": sorted(set(matches.tolist())), "accuracy": report,
        "calibration_match10_meta_T": ece_nll(probs_match, y), "calibration_match10_T1": ece_nll(probs_match_raw, y),
        "five_pair_confusions": {k: pair_confusions(p, y, classes) for k, p in methods.items()
                                 if k in ("cls_match10", "ccoeff_match10", "cls_team5", "ccoeff_team5",
                                          "fusion_w0.5_team5", "fusion_w0.5_match10")},
        "confusion_cls_match10_30x30": confusion(p10, y, classes),
        "confusion_ccoeff_match10_30x30": confusion(methods["ccoeff_match10"], y, classes) if cc is not None else None,
        "worst_pairs_cls_match10": worst_pairs(p10, y, classes),
        "_internal": {"logits": logits, "y": y, "crops": crops, "pred_cls_match10": p10},
    }


# --------------------------------------------------------------------------- negatives
def background_negatives(bg_dir: Path, n: int, seed: int) -> np.ndarray:
    """Random 32x32 floor patches (empty minimap) from background images; one sample per draw."""
    from PIL import Image

    paths = sorted(p for p in bg_dir.iterdir() if p.suffix.lower() in (".png", ".jpg", ".jpeg"))
    banned = [p.name for p in paths if any(t in p.name.lower() for t in (*FORBIDDEN_MAPS, "754742"))]
    if banned:
        raise SystemExit(f"Forbidden backgrounds: {banned}")
    imgs = [np.asarray(Image.open(p).convert("RGB")) for p in paths]
    rng = np.random.default_rng(seed)
    out = []
    for _ in range(n):
        im = imgs[int(rng.integers(0, len(imgs)))]
        h, w = im.shape[:2]
        y0, x0 = int(rng.integers(0, h - PATCH + 1)), int(rng.integers(0, w - PATCH + 1))
        out.append(im[y0 : y0 + PATCH, x0 : x0 + PATCH])
    return np.stack(out)


def eval_negatives(backend, meta: dict, neg: np.ndarray, pos_logits: np.ndarray | None) -> dict[str, object]:
    t = float(meta.get("temperature", 1.0))
    ln = backend.logits(neg)
    res: dict[str, object] = {
        "n": int(len(neg)), "max_logit": percentiles(ln.max(1)),
        "max_prob_T1": percentiles(softmax(ln).max(1)), "max_prob_metaT": percentiles(softmax(ln / t).max(1)),
    }
    if pos_logits is not None:
        res["positives_max_logit"] = percentiles(pos_logits.max(1))
        res["positives_max_prob_metaT"] = percentiles(softmax(pos_logits / t).max(1))
        res["auc_max_prob_pos_vs_neg"] = auc_pos_vs_neg(softmax(pos_logits / t).max(1), softmax(ln / t).max(1))
        res["auc_max_logit_pos_vs_neg"] = auc_pos_vs_neg(pos_logits.max(1), ln.max(1))
    return res


# --------------------------------------------------------------------------- latency
def bench(model_path: Path, threads: int, batch: int, iters: int = 200, warmup: int = 20) -> dict[str, float]:
    be = OnnxBackend(model_path, threads=threads)
    x = np.random.default_rng(0).integers(0, 256, size=(batch, PATCH, PATCH, 3), dtype=np.uint8)
    for _ in range(warmup):
        be.logits(x)
    ts = []
    for _ in range(iters):
        t0 = time.perf_counter()
        be.logits(x)
        ts.append((time.perf_counter() - t0) * 1000.0)
    a = np.asarray(ts)
    return {"mean_ms": float(a.mean()), "p50_ms": float(np.percentile(a, 50)), "p95_ms": float(np.percentile(a, 95))}


def eval_latency(model_path: Path, ckpt: Path | None, sample_x: np.ndarray) -> dict[str, object]:
    table = {f"{t}T_batch{b}": bench(model_path, t, b) for t in (1, 4) for b in (1, 10, 20)}
    per10 = table["1T_batch10"]["mean_ms"]
    res: dict[str, object] = {
        "table": table, "target_ms_per_10_icon_frame": 10.0,
        "meets_target_1T": bool(per10 <= 10.0),
        "colab_map_estimate_s_1T": per10 * COLAB_FRAMES_PER_MAP / 1000.0,
        "frames_per_map": COLAB_FRAMES_PER_MAP,
    }
    if ckpt is not None:
        ref = TorchBackend(ckpt).logits(sample_x)
        got = OnnxBackend(model_path).logits(sample_x)
        err = float(np.abs(ref - got).max())
        res |= {"pytorch_onnx_max_abs_err": err, "equivalence_ok_lt_1e-4": bool(err < 1e-4)}
    else:
        res["pytorch_onnx_max_abs_err"] = None
    return res


# --------------------------------------------------------------------------- failure sheet
def save_failure_sheet(crops: list[dict], pred: np.ndarray, y: np.ndarray, classes: Sequence[str], out: Path) -> int:
    from PIL import Image, ImageDraw

    bad = [i for i in range(len(y)) if pred[i] != y[i]][:60]
    if not bad:
        return 0
    cols, tile = 10, 64
    rows = (len(bad) + cols - 1) // cols
    sheet = Image.new("RGB", (cols * tile, rows * (tile + 12)), (22, 24, 28))
    d = ImageDraw.Draw(sheet)
    for n, i in enumerate(bad):
        cx, cy = (n % cols) * tile, (n // cols) * (tile + 12)
        sheet.paste(Image.fromarray(crops[i]["crop"]).resize((tile, tile), Image.NEAREST), (cx, cy))
        d.text((cx + 1, cy + tile), f"{classes[y[i]][:4]}>{classes[pred[i]][:4]}", fill=(235, 238, 244))
    out.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out)
    return len(bad)


# --------------------------------------------------------------------------- CLI
def _jsonable(o):
    if isinstance(o, dict):
        return {k: _jsonable(v) for k, v in o.items() if k != "_internal"}
    if isinstance(o, (list, tuple)):
        return [_jsonable(v) for v in o]
    if isinstance(o, (np.floating, np.integer)):
        return o.item()
    return o


def build_arg_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Evaluate icon_cls.onnx (validation only).")
    p.add_argument("--model", type=Path, help="icon_cls.onnx (or use --torch-ckpt for local pipeline checks).")
    p.add_argument("--torch-ckpt", type=Path, help="icon_cls.pt state dict (equivalence check / local checks).")
    p.add_argument("--meta", type=Path, required=True, help="icon_cls_meta.json")
    p.add_argument("--synthetic-dir", type=Path)
    p.add_argument("--real-gt", type=Path, help="confirmed_gt_dev_full130.json (v1, frozen).")
    p.add_argument("--frame-root", action="append", default=[], metavar="MAP=DIR")
    p.add_argument("--icons-dir", type=Path, help="minimapPortrait PNGs for the simplified CCOEFF baseline.")
    p.add_argument("--subset-json", type=Path, help='JSON list of {"frame_id","x","y"} or {"frame_id","player_idx"}.')
    p.add_argument("--normalize-diam", type=float, default=None,
                   help="Normalize crop scale from icon_frac*H to target diameter px (e.g. 12.5).")
    p.add_argument("--neg-bg-dir", type=Path, help="Background images for empty-floor negatives.")
    p.add_argument("--neg-dir", type=Path, help="Directory of 32x32 PNG negatives (traps/spike).")
    p.add_argument("--neg-count", type=int, default=2000)
    p.add_argument("--latency", action="store_true")
    p.add_argument("--out-dir", type=Path, default=Path("."))
    p.add_argument("--out-name", type=str, default="eval_3b2_results.json",
                   help="Output JSON filename under --out-dir.")
    p.add_argument("--seed", type=int, default=42)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_arg_parser().parse_args(argv)
    meta = json.loads(args.meta.read_text(encoding="utf-8"))
    if args.model is not None:
        backend = OnnxBackend(args.model)
    elif args.torch_ckpt is not None:
        backend = TorchBackend(args.torch_ckpt)
    else:
        raise SystemExit("--model or --torch-ckpt is required")
    args.out_dir.mkdir(parents=True, exist_ok=True)
    results: dict[str, object] = {"meta_summary": {k: meta.get(k) for k in ("backbone", "params", "seed", "temperature")}}
    pos_logits = None
    if args.synthetic_dir:
        results["synthetic"] = eval_synthetic(backend, meta, args.synthetic_dir)
    if args.real_gt:
        roots = {m: Path(r) for m, r in DEFAULT_FRAME_ROOTS.items()}
        roots |= {kv.split("=", 1)[0]: Path(kv.split("=", 1)[1]) for kv in args.frame_root}
        crops = load_real_crops(args.real_gt, roots, normalize_diam=args.normalize_diam)
        tpl = load_ccoeff_templates(args.icons_dir, meta["classes"]) if args.icons_dir else None
        subset = None
        if args.subset_json:
            items = json.loads(args.subset_json.read_text(encoding="utf-8"))
            if items and "player_idx" in items[0]:
                subset = {(d["frame_id"], int(d["player_idx"])) for d in items}
            else:
                subset = {(d["frame_id"], round(float(d["x"]), 3), round(float(d["y"]), 3)) for d in items}
        real = eval_real(backend, meta, crops, tpl, subset)
        pos_logits = real["_internal"]["logits"]
        sheet_name = ("failure_sheet_real.png" if args.out_name == "eval_3b2_results.json"
                      else f"failure_sheet_{Path(args.out_name).stem}.png")
        n_bad = save_failure_sheet(real["_internal"]["crops"], real["_internal"]["pred_cls_match10"],
                                   real["_internal"]["y"], meta["classes"], args.out_dir / sheet_name)
        real["failure_sheet"] = {"file": sheet_name, "tiles": n_bad}
        results["real_dev130"] = real
    neg_parts = []
    if args.neg_bg_dir:
        neg_parts.append(background_negatives(args.neg_bg_dir, args.neg_count, args.seed))
    if args.neg_dir:
        from PIL import Image

        neg_pngs = sorted(args.neg_dir.glob("*.png"))
        if not neg_pngs:
            raise SystemExit(f"No PNG files found in --neg-dir: {args.neg_dir}")
        neg_parts.append(np.stack([np.asarray(Image.open(p).convert("RGB").resize((PATCH, PATCH))) for p in neg_pngs]))
    if neg_parts:
        results["negatives"] = eval_negatives(backend, meta, np.concatenate(neg_parts), pos_logits)
    if args.latency:
        if args.model is None:
            raise SystemExit("--latency needs --model (ONNX)")
        sample = np.random.default_rng(1).integers(0, 256, size=(64, PATCH, PATCH, 3), dtype=np.uint8)
        results["latency"] = eval_latency(args.model, args.torch_ckpt, sample)
    out = args.out_dir / args.out_name
    out.write_text(json.dumps(_jsonable(results), indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
