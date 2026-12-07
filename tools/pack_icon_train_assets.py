#!/usr/bin/env python3
"""Assemble the Colab training package (icons + leak-free backgrounds + tools) with a proof manifest.

accuracy-stage3b-2. Background candidates are *filtered*, never trusted: any file whose name
contains a forbidden token (ascent / summit / 754742 = test_sealed) is rejected and listed in
assets_manifest.json under "rejected", so the exclusion is provable from the package itself.

  python tools/pack_icon_train_assets.py --icons-dir <icons_minimap> \
      --bg-source <dev uv_base dir> --bg-source <extra backgrounds dir> \
      --out-dir <work>/colab_assets --zip <work>/stage3b2_colab_package.zip
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
import zipfile
from pathlib import Path
from typing import Sequence

sys.path.insert(0, str(Path(__file__).resolve().parent))

import gen_icon_dataset as GEN  # noqa: E402

# Dev maps + non-test extra matches only (Neon review). Everything else is rejected by name.
ALLOWED_NAME_TOKENS: tuple[str, ...] = ("haven", "lotus", "split", "sunset", "abyss")
TOOLS_IN_PACKAGE: tuple[str, ...] = ("gen_icon_dataset.py", "train_icon_cls.py", "eval_icon_cls.py")
IMG_EXTS = {".png", ".jpg", ".jpeg"}


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def select_backgrounds(
    sources: Sequence[Path],
    forbidden: Sequence[str] = GEN.DEFAULT_FORBIDDEN_BG_TOKENS,
    allowed: Sequence[str] = ALLOWED_NAME_TOKENS,
) -> tuple[list[Path], list[dict[str, str]]]:
    """Split candidate images into (accepted, rejected-with-reason). Accepted names must hit an allowed map token."""
    accepted: list[Path] = []
    rejected: list[dict[str, str]] = []
    for src in sources:
        files = sorted(p for p in src.iterdir() if p.suffix.lower() in IMG_EXTS) if src.is_dir() else [src]
        for p in files:
            lname = p.name.lower()
            if GEN.find_forbidden_backgrounds([p.name], forbidden):
                rejected.append({"name": p.name, "reason": "forbidden test_sealed token"})
            elif not any(t in lname for t in allowed):
                rejected.append({"name": p.name, "reason": "not a dev map / non-test extra"})
            else:
                accepted.append(p)
    names = [p.name for p in accepted]
    if len(set(names)) != len(names):
        raise SystemExit(f"Duplicate background file names: {names}")
    return accepted, rejected


def pack(icons_dir: Path, bg_sources: Sequence[Path], out_dir: Path, zip_path: Path | None) -> dict[str, object]:
    accepted, rejected = select_backgrounds(bg_sources)
    if not accepted:
        raise SystemExit("No acceptable backgrounds.")
    icons = sorted(icons_dir.glob("*.png"))
    if len(icons) != 30:
        raise SystemExit(f"Expected 30 icons in {icons_dir}, found {len(icons)}")
    if out_dir.exists():
        shutil.rmtree(out_dir)
    (out_dir / "icons_minimap").mkdir(parents=True)
    (out_dir / "backgrounds_train").mkdir()
    (out_dir / "tools").mkdir()
    for p in icons:
        shutil.copy2(p, out_dir / "icons_minimap" / p.name)
    for p in accepted:
        shutil.copy2(p, out_dir / "backgrounds_train" / p.name)
    for t in TOOLS_IN_PACKAGE:
        shutil.copy2(Path(__file__).resolve().parent / t, out_dir / "tools" / t)

    manifest = {
        "forbidden_tokens": list(GEN.DEFAULT_FORBIDDEN_BG_TOKENS),
        "allowed_name_tokens": list(ALLOWED_NAME_TOKENS),
        "backgrounds": [{"name": p.name, "sha256": _sha256(p)} for p in accepted],
        "rejected": rejected,
        "forbidden_present_in_package": GEN.find_forbidden_backgrounds(
            [p.name for p in accepted], GEN.DEFAULT_FORBIDDEN_BG_TOKENS
        ),
        "icons": [{"name": p.name, "sha256": _sha256(p)} for p in icons],
        "real_gt_included": False,
    }
    (out_dir / "assets_manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    if zip_path is not None:
        zip_path.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
            for f in sorted(out_dir.rglob("*")):
                if f.is_file():
                    zf.write(f, f.relative_to(out_dir).as_posix())
        manifest["zip_sha256"] = _sha256(zip_path)
        manifest["zip_bytes"] = zip_path.stat().st_size
    return manifest


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Build the leak-free Colab training package.")
    p.add_argument("--icons-dir", type=Path, required=True)
    p.add_argument("--bg-source", type=Path, action="append", required=True,
                   help="Directory (or file) of candidate backgrounds; repeatable.")
    p.add_argument("--out-dir", type=Path, required=True)
    p.add_argument("--zip", type=Path, default=None)
    args = p.parse_args(argv)
    m = pack(args.icons_dir, args.bg_source, args.out_dir, args.zip)
    print(f"accepted={[b['name'] for b in m['backgrounds']]}")
    print(f"rejected={m['rejected']}")
    print(f"forbidden_present_in_package={m['forbidden_present_in_package']}")
    if "zip_sha256" in m:
        print(f"zip sha256={m['zip_sha256']} bytes={m['zip_bytes']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
