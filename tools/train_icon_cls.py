#!/usr/bin/env python3
"""Train the lightweight 32x32 agent-icon classifier (30 classes) on synthetic data only.

accuracy-stage3b-2. Designed to run on Colab (T4) but also runs on CPU:

  python tools/train_icon_cls.py --smoke-test                       # dummy data, 1 epoch, seconds
  python tools/train_icon_cls.py --assets-dir <assets> --out-dir <out> --seed 42

Contract of the exported ONNX (consumed by tools/eval_icon_cls.py and, later, vreplay):
  input  "input"  (N,3,32,32) float32 RGB scaled to [0,1]  (mean/std normalisation is INSIDE the net)
  output "logits" (N,30)      float32 raw logits, class order = icon_cls_meta.json["classes"]

Data policy (Neon leak review): 100% synthetic training data. Real dev130/H43 crops and the
test_sealed maps (ascent/summit) are never read here. The generator manifest is checked and
training aborts if it lists a forbidden background.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import re
import sys
import tempfile
import time
from pathlib import Path
from typing import Final

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))

PATCH: Final[int] = 32
NUM_CLASSES: Final[int] = 30
TARGET_DIAM_PX: Final[float] = 12.5
MIN_VISIBLE_RATIO: Final[float] = 0.25  # drop (near-)fully covered main icons from training
MEAN: Final[tuple[float, float, float]] = (0.45, 0.42, 0.40)
STD: Final[tuple[float, float, float]] = (0.20, 0.20, 0.21)
ERASE_PROB: Final[float] = 0.4
ERASE_AREA: Final[tuple[float, float]] = (0.02, 0.12)
OPSET: Final[int] = 17
DEFAULT_WIDTHS: Final[tuple[int, int, int, int]] = (24, 48, 96, 192)


def norm_name(name: str) -> str:
    """Same normalisation as vreplay.agents._norm (KAY/O, Kayo, kayo.png -> 'kayo')."""
    return re.sub(r"[^a-z0-9]", "", (name or "").lower())


# --------------------------------------------------------------------------- data
def load_synthetic(
    data_dir: Path, classes: list[str], min_visible: float = MIN_VISIBLE_RATIO
) -> tuple[np.ndarray, np.ndarray, dict[str, int]]:
    """Load generator output -> (uint8 N,32,32,3 RGB, int64 labels, stats). Drops main_visible_ratio < min_visible."""
    from PIL import Image

    cls_index = {c: i for i, c in enumerate(classes)}
    images: list[np.ndarray] = []
    labels: list[int] = []
    stats = {"rows": 0, "dropped_low_visibility": 0}
    with (data_dir / "metadata.csv").open("r", encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            stats["rows"] += 1
            if float(row.get("main_visible_ratio", 1.0)) < min_visible:
                stats["dropped_low_visibility"] += 1
                continue
            key = norm_name(row["agent"])
            if key not in cls_index:
                raise ValueError(f"Unknown class in metadata: {row['agent']!r} -> {key!r}")
            with Image.open(data_dir / "images" / row["filename"]) as im:
                images.append(np.asarray(im.convert("RGB"), dtype=np.uint8))
            labels.append(cls_index[key])
    if not images:
        raise ValueError(f"No usable samples in {data_dir}")
    return np.stack(images), np.asarray(labels, dtype=np.int64), stats


def check_manifest(manifest_path: Path) -> dict[str, object]:
    """Abort when the generator manifest shows a forbidden (test_sealed) background."""
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if manifest.get("forbidden_found"):
        raise SystemExit(f"Forbidden backgrounds in manifest: {manifest['forbidden_found']}")
    tokens = {t.lower() for t in manifest.get("forbidden_tokens", [])}
    if not {"ascent", "summit"} <= tokens:
        raise SystemExit("Manifest does not guard ascent/summit; regenerate with the 3b-2 generator.")
    names = [b["name"].lower() for b in manifest["backgrounds"]]
    if any(t in n for n in names for t in ("ascent", "summit", "754742")):
        raise SystemExit(f"test_sealed background present in manifest: {names}")
    return manifest


# --------------------------------------------------------------------------- model
def build_model(widths: tuple[int, int, int, int] = DEFAULT_WIDTHS, num_classes: int = NUM_CLASSES):
    """Small ResNet-style CNN for 32x32 input (stem at full resolution, three stride-2 stages)."""
    import torch
    from torch import nn

    class Block(nn.Module):
        def __init__(self, cin: int, cout: int, stride: int) -> None:
            super().__init__()
            self.c1 = nn.Conv2d(cin, cout, 3, stride, 1, bias=False)
            self.b1 = nn.BatchNorm2d(cout)
            self.c2 = nn.Conv2d(cout, cout, 3, 1, 1, bias=False)
            self.b2 = nn.BatchNorm2d(cout)
            self.short = (
                nn.Sequential(nn.Conv2d(cin, cout, 1, stride, bias=False), nn.BatchNorm2d(cout))
                if stride != 1 or cin != cout
                else nn.Identity()
            )

        def forward(self, x):
            y = torch.relu(self.b1(self.c1(x)))
            y = self.b2(self.c2(y))
            return torch.relu(y + self.short(x))

    class IconNet(nn.Module):
        """Input RGB in [0,1]; normalisation is part of the graph so ONNX consumers feed plain [0,1]."""

        def __init__(self) -> None:
            super().__init__()
            self.register_buffer("mean", torch.tensor(MEAN).view(1, 3, 1, 1))
            self.register_buffer("std", torch.tensor(STD).view(1, 3, 1, 1))
            w0, w1, w2, w3 = widths
            self.stem = nn.Sequential(
                nn.Conv2d(3, w0, 3, 1, 1, bias=False), nn.BatchNorm2d(w0), nn.ReLU(inplace=True)
            )
            self.stages = nn.Sequential(Block(w0, w1, 2), Block(w1, w2, 2), Block(w2, w3, 2))
            self.drop = nn.Dropout(0.1)
            self.fc = nn.Linear(w3, num_classes)

        def forward(self, x):
            x = (x - self.mean) / self.std
            x = self.stages(self.stem(x))
            x = x.mean(dim=(2, 3))
            return self.fc(self.drop(x))

    return IconNet()


def count_params(model) -> int:
    return int(sum(p.numel() for p in model.parameters()))


def to_tensor(x_uint8: np.ndarray, device):
    """uint8 (N,32,32,3) RGB -> float32 (N,3,32,32) in [0,1]."""
    import torch

    t = torch.from_numpy(np.ascontiguousarray(x_uint8)).to(device)
    return t.permute(0, 3, 1, 2).float().div_(255.0)


def random_erase(x, generator, prob: float = ERASE_PROB, area: tuple[float, float] = ERASE_AREA):
    """Batch Random Erasing (the main augmentation). No flips, no hue rotation."""
    import torch

    b, _, h, w = x.shape
    dev = x.device
    apply = torch.rand(b, generator=generator, device=dev) < prob
    s = torch.empty(b, device=dev).uniform_(*area, generator=generator) * h * w
    log_r = torch.empty(b, device=dev).uniform_(math.log(0.3), math.log(3.3), generator=generator)
    r = torch.exp(log_r)
    eh = torch.sqrt(s * r).clamp(2, h - 1)
    ew = torch.sqrt(s / r).clamp(2, w - 1)
    top = torch.rand(b, device=dev, generator=generator) * (h - eh)
    left = torch.rand(b, device=dev, generator=generator) * (w - ew)
    ys = torch.arange(h, device=dev).view(1, h, 1)
    xs = torch.arange(w, device=dev).view(1, 1, w)
    mask = (
        (ys >= top.view(b, 1, 1)) & (ys < (top + eh).view(b, 1, 1))
        & (xs >= left.view(b, 1, 1)) & (xs < (left + ew).view(b, 1, 1))
        & apply.view(b, 1, 1)
    ).unsqueeze(1)
    noise = torch.rand(x.shape, device=dev, generator=generator)
    return torch.where(mask, noise, x)


# --------------------------------------------------------------------------- train / eval
def train(model, x_tr, y_tr, epochs: int, batch_size: int, lr: float, seed: int, device, log) -> list[dict]:
    import torch
    from torch import nn

    gen = torch.Generator(device=device).manual_seed(seed)
    opt = torch.optim.AdamW(model.parameters(), lr=lr, weight_decay=5e-4)
    steps = max(1, epochs * math.ceil(len(x_tr) / batch_size))
    sched = torch.optim.lr_scheduler.OneCycleLR(opt, max_lr=lr, total_steps=steps, pct_start=0.15)
    loss_fn = nn.CrossEntropyLoss(label_smoothing=0.05)
    xs = to_tensor(x_tr, device)
    ys = torch.from_numpy(y_tr).to(device)
    history: list[dict] = []
    for epoch in range(epochs):
        model.train()
        t0 = time.time()
        perm = torch.randperm(len(xs), generator=gen, device=device)
        total, correct, loss_sum = 0, 0, 0.0
        for i in range(0, len(xs), batch_size):
            idx = perm[i : i + batch_size]
            xb = random_erase(xs[idx], gen)
            yb = ys[idx]
            logits = model(xb)
            loss = loss_fn(logits, yb)
            opt.zero_grad(set_to_none=True)
            loss.backward()
            opt.step()
            sched.step()
            total += len(idx)
            correct += int((logits.argmax(1) == yb).sum())
            loss_sum += float(loss.detach()) * len(idx)
        rec = {"epoch": epoch + 1, "loss": loss_sum / total, "train_acc": correct / total,
               "sec": round(time.time() - t0, 2)}
        history.append(rec)
        log(f"epoch {rec['epoch']:3d}/{epochs} loss={rec['loss']:.4f} acc={rec['train_acc']:.4f} ({rec['sec']}s)")
    return history


def predict_logits(model, x_uint8: np.ndarray, device, batch_size: int = 1024) -> np.ndarray:
    import torch

    model.eval()
    out = []
    with torch.no_grad():
        for i in range(0, len(x_uint8), batch_size):
            out.append(model(to_tensor(x_uint8[i : i + batch_size], device)).float().cpu().numpy())
    return np.concatenate(out)


def holdout_metrics(logits: np.ndarray, labels: np.ndarray, classes: list[str]) -> dict[str, object]:
    pred = logits.argmax(1)
    per_class = {}
    for i, c in enumerate(classes):
        m = labels == i
        per_class[c] = {"n": int(m.sum()), "acc": float((pred[m] == i).mean()) if m.any() else None}
    accs = [v["acc"] for v in per_class.values() if v["acc"] is not None]
    return {
        "n": int(len(labels)),
        "micro_acc": float((pred == labels).mean()),
        "macro_acc": float(np.mean(accs)),
        "worst_class_acc": float(np.min(accs)),
        "worst_class": min(per_class, key=lambda c: per_class[c]["acc"] if per_class[c]["acc"] is not None else 2),
        "per_class": per_class,
    }


def fit_temperature(logits: np.ndarray, labels: np.ndarray) -> tuple[float, dict[str, float]]:
    """Grid + refine NLL minimisation of a single temperature on SYNTHETIC holdout logits."""

    def nll(t: float) -> float:
        z = logits / t
        z = z - z.max(1, keepdims=True)
        logp = z - np.log(np.exp(z).sum(1, keepdims=True))
        return float(-logp[np.arange(len(labels)), labels].mean())

    grid = np.linspace(0.3, 5.0, 95)
    best = float(grid[int(np.argmin([nll(t) for t in grid]))])
    fine = np.linspace(max(0.1, best - 0.1), min(5.0, best + 0.1), 41)
    best = float(fine[int(np.argmin([nll(t) for t in fine]))])
    return round(best, 3), {"nll_before": nll(1.0), "nll_after": nll(best)}


# --------------------------------------------------------------------------- export
def export_onnx(model, path: Path, device) -> dict[str, object]:
    """Export with dynamic batch axis; returns {'ok', 'sha256', 'size_bytes', 'error'?}."""
    import torch

    model.eval()
    dummy = torch.rand(2, 3, PATCH, PATCH, device=device)
    kwargs = dict(
        input_names=["input"], output_names=["logits"],
        dynamic_axes={"input": {0: "batch"}, "logits": {0: "batch"}},
        opset_version=OPSET, do_constant_folding=True,
    )
    try:
        try:
            torch.onnx.export(model, dummy, str(path), dynamo=False, **kwargs)  # legacy exporter (stable)
        except TypeError:  # torch < 2.5 has no `dynamo` argument and the legacy exporter is the default
            torch.onnx.export(model, dummy, str(path), **kwargs)
    except Exception as exc:  # noqa: BLE001 - report any exporter failure (e.g. onnx not installed)
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
    data = path.read_bytes()
    return {"ok": True, "sha256": hashlib.sha256(data).hexdigest(), "size_bytes": len(data)}


def onnx_vs_torch(model, onnx_path: Path, x_uint8: np.ndarray, device) -> float | None:
    """Max |torch - onnxruntime| over a sample; None when onnxruntime is unavailable."""
    try:
        import onnxruntime as ort
    except ImportError:
        return None
    sess = ort.InferenceSession(str(onnx_path), providers=["CPUExecutionProvider"])
    x = to_tensor(x_uint8, device)
    ref = predict_logits(model, x_uint8, device)
    got = sess.run(["logits"], {"input": x.cpu().numpy().astype(np.float32)})[0]
    return float(np.abs(ref - got).max())


# --------------------------------------------------------------------------- orchestration
def make_dummy_dataset(per_class: int, seed: int) -> tuple[np.ndarray, np.ndarray]:
    """Class-coloured noisy blobs: enough structure for a 1-epoch smoke run, no assets needed."""
    rng = np.random.default_rng(seed)
    base = rng.integers(30, 225, size=(NUM_CLASSES, 3))
    xs, ys = [], []
    for c in range(NUM_CLASSES):
        for _ in range(per_class):
            img = np.clip(base[c] + rng.normal(0, 18, size=(PATCH, PATCH, 3)), 0, 255)
            xs.append(img.astype(np.uint8))
            ys.append(c)
    return np.stack(xs), np.asarray(ys, dtype=np.int64)


def pick_device(name: str):
    import torch

    if name == "auto":
        return torch.device("cuda" if torch.cuda.is_available() else "cpu")
    return torch.device(name)


def seed_everything(seed: int) -> None:
    import random

    import torch

    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)
    torch.cuda.manual_seed_all(seed)


def run_smoke_test(seed: int, device_name: str) -> int:
    """Dummy data -> 1 epoch -> holdout/temperature -> optional ONNX export. Must finish in seconds."""
    import torch

    seed_everything(seed)
    device = pick_device(device_name)
    x_tr, y_tr = make_dummy_dataset(per_class=12, seed=seed)
    x_va, y_va = make_dummy_dataset(per_class=4, seed=seed + 1)
    classes = [f"class{i:02d}" for i in range(NUM_CLASSES)]
    model = build_model().to(device)
    print(f"[smoke] device={device} params={count_params(model)} train={len(x_tr)} val={len(x_va)}")
    hist = train(model, x_tr, y_tr, epochs=1, batch_size=64, lr=2e-3, seed=seed, device=device, log=print)
    assert math.isfinite(hist[0]["loss"]), "non-finite loss"
    logits = predict_logits(model, x_va, device)
    assert logits.shape == (len(x_va), NUM_CLASSES)
    metrics = holdout_metrics(logits, y_va, classes)
    temp, nll = fit_temperature(logits, y_va)
    print(f"[smoke] holdout micro_acc={metrics['micro_acc']:.3f} temperature={temp} nll={nll}")
    with tempfile.TemporaryDirectory(prefix="icon_cls_smoke_") as tmp:
        info = export_onnx(model.cpu(), Path(tmp) / "icon_cls.onnx", torch.device("cpu"))
        if info["ok"]:
            err = onnx_vs_torch(model.cpu(), Path(tmp) / "icon_cls.onnx", x_va[:16], torch.device("cpu"))
            print(f"[smoke] onnx export ok size={info['size_bytes']}B max_abs_err={err}")
        else:
            print(f"[smoke] onnx export SKIPPED (not a smoke failure): {info['error']}")
    print("SMOKE TEST PASSED")
    return 0


def run_training(args: argparse.Namespace) -> int:
    import torch

    seed_everything(args.seed)
    device = pick_device(args.device)
    out_dir: Path = args.out_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    icons_dir = args.assets_dir / "icons_minimap"
    bg_dir = args.assets_dir / "backgrounds_train"
    classes = sorted(norm_name(p.stem) for p in icons_dir.glob("*.png"))
    if len(classes) != NUM_CLASSES:
        raise SystemExit(f"Expected {NUM_CLASSES} icons in {icons_dir}, found {len(classes)}")

    import gen_icon_dataset as GEN

    ring = GEN.parse_ring_colors(GEN.DEFAULT_RING_COLORS)
    gens = {}
    for tag, per_class, seed in (("train", args.per_class, args.seed), ("holdout", args.holdout_per_class, args.seed + 1000)):
        d = out_dir / f"synth_{tag}"
        GEN.generate_dataset(icons_dir, bg_dir, d, per_class=per_class, seed=seed, ring_colors=ring,
                             min_diameter=args.min_diameter, max_diameter=args.max_diameter,
                             yellow_ring_prob=args.yellow_ring_prob)
        gens[tag] = d
        check_manifest(d / "manifest.json")
    x_tr, y_tr, st_tr = load_synthetic(gens["train"], classes)
    x_va, y_va, st_va = load_synthetic(gens["holdout"], classes, min_visible=0.0)
    print(f"train={len(x_tr)} (dropped {st_tr['dropped_low_visibility']} low-visibility) holdout={len(x_va)}")

    model = build_model().to(device)
    log_lines: list[str] = []

    def log(msg: str) -> None:
        print(msg, flush=True)
        log_lines.append(msg)

    log(f"device={device} params={count_params(model)} seed={args.seed}")
    history = train(model, x_tr, y_tr, args.epochs, args.batch_size, args.lr, args.seed, device, log)
    logits = predict_logits(model, x_va, device)
    metrics = holdout_metrics(logits, y_va, classes)
    temperature, nll = fit_temperature(logits, y_va)
    log(f"holdout macro={metrics['macro_acc']:.4f} worst={metrics['worst_class_acc']:.4f} "
        f"({metrics['worst_class']}) temperature={temperature}")

    model_cpu = model.cpu()
    torch.save(model_cpu.state_dict(), out_dir / "icon_cls.pt")
    onnx_path = out_dir / "icon_cls.onnx"
    info = export_onnx(model_cpu, onnx_path, torch.device("cpu"))
    err = None
    if info["ok"]:
        err = onnx_vs_torch(model_cpu, onnx_path, x_va[:512], torch.device("cpu"))
        log(f"onnx size={info['size_bytes']} sha256={info['sha256']} max_abs_err={err}")
    elif args.allow_no_onnx:
        log(f"WARNING onnx export skipped (--allow-no-onnx, local pipeline check only): {info['error']}")
    else:
        raise SystemExit(f"ONNX export failed: {info['error']}")
    manifest = json.loads((gens["train"] / "manifest.json").read_text(encoding="utf-8"))
    meta = {
        "classes": classes, "input_size": PATCH, "color_space": "RGB", "input_range": "0-1",
        "mean": list(MEAN), "std": list(STD), "normalization_in_model": True,
        "target_diam_px": TARGET_DIAM_PX, "temperature": temperature,
        "backbone": "icon_resnet_s", "widths": list(DEFAULT_WIDTHS), "params": count_params(model_cpu),
        "seed": args.seed, "opset": OPSET, "onnx": info, "onnx_torch_max_abs_err": err,
        "train": {"per_class": args.per_class, "epochs": args.epochs, "batch_size": args.batch_size,
                  "lr": args.lr, "min_visible_ratio": MIN_VISIBLE_RATIO, "samples": int(len(x_tr)),
                  **st_tr, "generator_params": manifest["params"],
                  "backgrounds": [b["name"] for b in manifest["backgrounds"]],
                  "forbidden_found": manifest["forbidden_found"]},
        "synthetic_holdout": {k: v for k, v in metrics.items() if k != "per_class"} | {"nll": nll},
    }
    (out_dir / "icon_cls_meta.json").write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")
    (out_dir / "train_log.json").write_text(
        json.dumps({"history": history, "holdout_per_class": metrics["per_class"], "lines": log_lines},
                   indent=2, ensure_ascii=False), encoding="utf-8")
    log(f"DONE -> {out_dir}")
    return 0


def build_arg_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Train the 30-class 32x32 icon classifier (synthetic only).")
    p.add_argument("--smoke-test", action="store_true", help="Dummy data, 1 epoch, finishes in seconds.")
    p.add_argument("--assets-dir", type=Path, help="Dir with icons_minimap/ and backgrounds_train/.")
    p.add_argument("--out-dir", type=Path, help="Output dir for onnx/meta/log.")
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--per-class", type=int, default=2000)
    p.add_argument("--holdout-per-class", type=int, default=200)
    p.add_argument("--epochs", type=int, default=30)
    p.add_argument("--batch-size", type=int, default=256)
    p.add_argument("--lr", type=float, default=3e-3)
    p.add_argument("--min-diameter", type=int, default=10)
    p.add_argument("--max-diameter", type=int, default=15)
    p.add_argument("--yellow-ring-prob", type=float, default=0.05)
    p.add_argument("--device", default="auto", help="auto|cpu|cuda")
    p.add_argument("--allow-no-onnx", action="store_true",
                   help="Continue when ONNX export is impossible (local pipeline check only; never for the real run).")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_arg_parser().parse_args(argv)
    if args.smoke_test:
        return run_smoke_test(args.seed, "cpu" if args.device == "auto" else args.device)
    if args.assets_dir is None or args.out_dir is None:
        raise SystemExit("--assets-dir and --out-dir are required (or use --smoke-test)")
    return run_training(args)


if __name__ == "__main__":
    raise SystemExit(main())
