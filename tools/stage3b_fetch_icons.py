"""段階3b疑似データ用: valorant-api から全エージェントのアイコン素材を取得・検証する。
minimapPortrait（64x64、ミニマップ用）と displayIcon（現行テンプレート照合が使用）の両方。
ファイル名は正規化（KAY/O -> kayo.png）。"""
from __future__ import annotations

import argparse
import json
import re
import statistics
from pathlib import Path
from urllib.request import urlopen

from PIL import Image

API = "https://valorant-api.com/v1/agents?isPlayableCharacter=true"
DEFAULT_OUT_DIR = Path("_work/stage3b_1/icons")


def norm(s: str) -> str:
    """Normalize an agent display name into a lowercase alphanumeric stem."""
    return re.sub(r"[^a-z0-9]", "", s.lower())


def verify_icon_dir(icon_dir: Path) -> dict[str, object]:
    """Verify PNG icons in icon_dir offline and return size/alpha/opacity statistics."""
    files = sorted(icon_dir.glob("*.png"))
    sizes: dict[tuple[int, int], int] = {}
    with_alpha = 0
    opaque_fracs: list[float] = []
    per_file: list[dict[str, object]] = []

    for f in files:
        with Image.open(f) as im:
            size = (im.width, im.height)
            mode = im.mode
            sizes[size] = sizes.get(size, 0) + 1
            has_alpha = mode in ("RGBA", "LA") or "transparency" in im.info
            opaque_frac: float | None = None
            if has_alpha:
                with_alpha += 1
                a = im.convert("RGBA").getchannel("A")
                hist = a.histogram()
                opaque_frac = sum(hist[128:]) / (im.width * im.height)
                opaque_fracs.append(opaque_frac)
            per_file.append(
                {
                    "file": f.name,
                    "size": size,
                    "mode": mode,
                    "has_alpha": has_alpha,
                    "opaque_frac": opaque_frac,
                }
            )

    return {
        "count": len(files),
        "sizes": sizes,
        "with_alpha": with_alpha,
        "opaque_min": min(opaque_fracs) if opaque_fracs else None,
        "opaque_max": max(opaque_fracs) if opaque_fracs else None,
        "opaque_mean": statistics.mean(opaque_fracs) if opaque_fracs else None,
        "opaque_median": statistics.median(opaque_fracs) if opaque_fracs else None,
        "per_file": per_file,
    }


def _print_verification(label: str, stats: dict[str, object]) -> None:
    count = stats["count"]
    sizes = stats["sizes"]
    with_alpha = stats["with_alpha"]
    if stats["opaque_min"] is not None:
        print(
            f"{label}: {count} files, sizes={sizes}, with_alpha={with_alpha}, "
            f"opaque_frac min={stats['opaque_min']:.4f} max={stats['opaque_max']:.4f} "
            f"mean={stats['opaque_mean']:.4f} median={stats['opaque_median']:.4f}"
        )
        with_op = [r for r in stats["per_file"] if r["opaque_frac"] is not None]
        low = sorted(with_op, key=lambda r: r["opaque_frac"])[:3]
        high = sorted(with_op, key=lambda r: r["opaque_frac"], reverse=True)[:3]
        print(
            "  lowest opaque: "
            + ", ".join(f"{r['file']}={r['opaque_frac']:.4f}" for r in low)
        )
        print(
            "  highest opaque: "
            + ", ".join(f"{r['file']}={r['opaque_frac']:.4f}" for r in high)
        )
    else:
        print(f"{label}: {count} files, sizes={sizes}, with_alpha={with_alpha} (no alpha)")


def _download_verified_png(url: str, dest: Path) -> None:
    """Download a PNG into a temporary file, verify its integrity, and rename atomically."""
    tmp = dest.with_suffix(".png.part")
    try:
        with urlopen(url, timeout=30) as r:
            tmp.write_bytes(r.read())
        with Image.open(tmp) as im:
            im.verify()
        tmp.replace(dest)
    except Exception:
        if tmp.exists():
            tmp.unlink()
        raise


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Fetch and verify minimapPortrait and displayIcon from valorant-api."
    )
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=DEFAULT_OUT_DIR,
        help=f"Output root directory (default: {DEFAULT_OUT_DIR}).",
    )
    args = parser.parse_args(argv)
    out_dir: Path = args.out_dir
    out_dir.mkdir(parents=True, exist_ok=True)

    with urlopen(API, timeout=30) as r:
        agents = json.load(r)["data"]
    print(f"agents: {len(agents)}")

    rows = []
    for a in agents:
        name = a["displayName"]
        fn = norm(name) + ".png"
        row = {"name": name, "file": fn}
        for key, sub in [("minimapPortrait", "icons_minimap"), ("displayIcon", "icons_display")]:
            url = a.get(key)
            if not url:
                row[sub] = None
                continue
            p = out_dir / sub / fn
            p.parent.mkdir(parents=True, exist_ok=True)
            need_dl = not p.exists()
            if not need_dl:
                try:
                    with Image.open(p) as im:
                        im.verify()
                except Exception:
                    p.unlink()
                    need_dl = True
            if need_dl:
                _download_verified_png(url, p)
            row[sub] = str(p.relative_to(out_dir))
        rows.append(row)

    (out_dir / "agents.json").write_text(
        json.dumps(rows, ensure_ascii=False, indent=1), "utf-8"
    )

    for sub in ["icons_minimap", "icons_display"]:
        stats = verify_icon_dir(out_dir / sub)
        _print_verification(sub, stats)

    missing_mm = [r["name"] for r in rows if not r["icons_minimap"]]
    missing_di = [r["name"] for r in rows if not r["icons_display"]]
    print("missing minimapPortrait:", missing_mm or "none")
    print("missing displayIcon:", missing_di or "none")
    print("names:", ", ".join(r["name"] for r in rows))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
