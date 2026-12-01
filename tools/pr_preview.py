"""PR レビュー用に、サンプル出力（HTML / 画像 / JSON / テキスト）の見た目サマリーを 1 枚の HTML にまとめる。

コード diff を読まなくても「出力がどう見えるか」を PR 上で確認できるようにするためのツール。
out-dir に自己完結の preview.html と機械可読な preview_manifest.json を書き出す。

使い方:
  python tools/pr_preview.py --inputs _work/out_summit _work/report.json --out-dir preview_out
  python tools/pr_preview.py --inputs _work/out_summit --base main --title "playbook v5 の出力確認"

引数:
  --inputs   ファイルまたはディレクトリ（複数可。ディレクトリは再帰走査）
  --out-dir  出力先（既定 preview_out）
  --base     git の比較ベース（任意）。指定すると git diff --name-only / --stat の結果も載せる
  --title    ページタイトル（任意）

対象拡張子: .html .png .gif .jpg .jpeg .json .md .txt
存在しないパス・読めないファイル・壊れた JSON・git 失敗は例外で止めず、エラーとして記録して続行する。
"""
from __future__ import annotations

import argparse
import base64
import html
import io
import json
import os
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

from PIL import Image

KIND_BY_EXT: dict[str, str] = {
    ".html": "html",
    ".png": "image",
    ".gif": "image",
    ".jpg": "image",
    ".jpeg": "image",
    ".json": "json",
    ".md": "text",
    ".txt": "text",
}
MIME_BY_EXT: dict[str, str] = {".png": "image/png", ".gif": "image/gif", ".jpg": "image/jpeg", ".jpeg": "image/jpeg"}

TEXT_EXCERPT_CHARS = 500
HTML_EXCERPT_CHARS = 300
JSON_MAX_KEYS = 30
THUMB_MAX_PX = 640  # 埋め込み画像の最大辺（表示は CSS で 320px に制限）
RAW_EMBED_MAX_BYTES = 1_500_000  # これ以下の GIF はアニメーションのまま埋め込む

DEFAULT_TITLE = "PR プレビュー"


# ---------------------------------------------------------------------------
# 収集
# ---------------------------------------------------------------------------

def collect_artifacts(paths: list[str | Path]) -> tuple[list[tuple[Path, Path]], list[dict[str, str]]]:
    """入力パスから対象ファイルを集める。

    戻り値: ([(ファイル, 相対パスの基準ディレクトリ), ...], [{"path", "error"}, ...])
    ディレクトリは再帰走査して対象拡張子だけ拾う。ファイル指定は拡張子が対象外ならエラー扱い。
    """
    found: list[tuple[Path, Path]] = []
    errors: list[dict[str, str]] = []
    seen: set[Path] = set()

    def add(file: Path, root: Path) -> None:
        key = file.resolve()
        if key not in seen:
            seen.add(key)
            found.append((file, root))

    for raw in paths:
        p = Path(raw)
        try:
            if p.is_dir():
                for f in sorted(p.rglob("*")):
                    if f.is_file() and f.suffix.lower() in KIND_BY_EXT:
                        add(f, p)
            elif p.is_file():
                if p.suffix.lower() in KIND_BY_EXT:
                    add(p, p.parent)
                else:
                    errors.append({"path": str(raw), "error": f"対象外の拡張子: {p.suffix or '(なし)'}"})
            else:
                errors.append({"path": str(raw), "error": "パスが存在しません"})
        except OSError as e:
            errors.append({"path": str(raw), "error": f"走査に失敗: {e}"})
    return found, errors


# ---------------------------------------------------------------------------
# ファイルごとの要約
# ---------------------------------------------------------------------------

def _image_data_uri(path: Path) -> tuple[str, dict[str, Any]]:
    raw = path.read_bytes()
    ext = path.suffix.lower()
    with Image.open(io.BytesIO(raw)) as im:
        width, height = im.size
        info: dict[str, Any] = {"width": width, "height": height, "n_frames": getattr(im, "n_frames", 1)}
        if ext == ".gif" and len(raw) <= RAW_EMBED_MAX_BYTES:
            return f"data:image/gif;base64,{base64.b64encode(raw).decode('ascii')}", info
        if max(width, height) <= THUMB_MAX_PX and ext != ".gif":
            return f"data:{MIME_BY_EXT[ext]};base64,{base64.b64encode(raw).decode('ascii')}", info
        thumb = im.convert("RGBA")
        thumb.thumbnail((THUMB_MAX_PX, THUMB_MAX_PX))
        buf = io.BytesIO()
        thumb.save(buf, format="PNG")
        return f"data:image/png;base64,{base64.b64encode(buf.getvalue()).decode('ascii')}", info


def _summarize_json(path: Path) -> dict[str, Any]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(data, dict):
        keys = list(data.keys())
        list_counts = {k: len(v) for k, v in data.items() if isinstance(v, list)}
        return {"top_type": "object", "keys": keys[:JSON_MAX_KEYS], "n_keys": len(keys), "list_counts": list_counts}
    if isinstance(data, list):
        first_keys = list(data[0].keys())[:JSON_MAX_KEYS] if data and isinstance(data[0], dict) else []
        return {"top_type": "array", "length": len(data), "first_item_keys": first_keys}
    return {"top_type": type(data).__name__, "value": str(data)[:TEXT_EXCERPT_CHARS]}


def _summarize_html(path: Path) -> dict[str, Any]:
    text = path.read_text(encoding="utf-8", errors="replace")
    m = re.search(r"<title[^>]*>(.*?)</title>", text, re.IGNORECASE | re.DOTALL)
    body = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", text, flags=re.IGNORECASE | re.DOTALL)
    plain = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", body))).strip()
    return {"html_title": m.group(1).strip() if m else "", "excerpt": plain[:HTML_EXCERPT_CHARS]}


def _summarize_text(path: Path) -> dict[str, Any]:
    text = path.read_text(encoding="utf-8", errors="replace")
    return {"excerpt": text[:TEXT_EXCERPT_CHARS], "n_chars": len(text), "truncated": len(text) > TEXT_EXCERPT_CHARS}


def summarize_file(path: str | Path, root: str | Path) -> dict[str, Any]:
    """1 ファイルの要約を返す。失敗しても例外を投げず、"error" キーに理由を入れる。

    画像の data URI は manifest に入れず、"data_uri" キーで別に返す（render_html 用）。
    """
    p, r = Path(path), Path(root)
    try:
        rel = p.relative_to(r).as_posix()
    except ValueError:
        rel = p.name
    kind = KIND_BY_EXT.get(p.suffix.lower(), "other")
    entry: dict[str, Any] = {"path": rel, "source": str(p), "kind": kind, "size": None, "summary": {}}
    try:
        entry["size"] = p.stat().st_size
        if kind == "image":
            uri, info = _image_data_uri(p)
            entry["summary"] = info
            entry["data_uri"] = uri
        elif kind == "json":
            entry["summary"] = _summarize_json(p)
        elif kind == "html":
            entry["summary"] = _summarize_html(p)
        elif kind == "text":
            entry["summary"] = _summarize_text(p)
    except json.JSONDecodeError as e:
        entry["error"] = f"JSON の解析に失敗: {e}"
    except Exception as e:  # noqa: BLE001 — 1 ファイルの失敗で全体を止めない
        entry["error"] = f"{type(e).__name__}: {e}"
    return entry


# ---------------------------------------------------------------------------
# git
# ---------------------------------------------------------------------------

def _git(*args: str) -> str:
    return subprocess.run(
        ["git", *args], capture_output=True, text=True, encoding="utf-8", errors="replace", check=True
    ).stdout


def git_info(base: str) -> dict[str, Any]:
    """git diff の変更ファイル一覧と stat。失敗時は "error" に理由を入れる。"""
    try:
        names = [line for line in _git("diff", "--name-only", base).splitlines() if line.strip()]
        stat = _git("diff", "--stat", base)
        return {"base": base, "changed_files": names, "stat": stat}
    except (OSError, subprocess.CalledProcessError) as e:
        detail = getattr(e, "stderr", "") or str(e)
        return {"base": base, "changed_files": [], "stat": "", "error": f"git diff に失敗: {detail.strip()}"}


# ---------------------------------------------------------------------------
# HTML
# ---------------------------------------------------------------------------

CSS = """
body{font-family:system-ui,-apple-system,"Segoe UI","Hiragino Sans","Yu Gothic",sans-serif;margin:24px;background:#0f172a;color:#e2e8f0}
h1{margin:0 0 4px}h2{margin:24px 0 8px;border-bottom:1px solid #334155;padding-bottom:4px}
.meta{color:#94a3b8;font-size:13px}
.counts span{display:inline-block;margin:0 8px 8px 0;padding:4px 10px;border-radius:999px;background:#1e293b}
.grid{display:flex;flex-wrap:wrap;gap:12px}
.card{background:#1e293b;border-radius:8px;padding:12px;width:340px;box-sizing:border-box;overflow:hidden}
.card.err{border:1px solid #ef4444}
.card .path{font-family:monospace;font-size:12px;word-break:break-all;color:#f8fafc}
.card .info{color:#94a3b8;font-size:12px;margin:4px 0}
.card img{max-width:320px;width:100%;height:auto;display:block;margin-top:6px;background:#000}
pre{white-space:pre-wrap;word-break:break-word;font-size:12px;background:#0b1220;padding:8px;border-radius:6px;max-height:260px;overflow:auto}
.error{color:#fca5a5}
a{color:#7dd3fc}
"""


def _fmt_size(size: int | None) -> str:
    if size is None:
        return "-"
    if size < 1024:
        return f"{size} B"
    if size < 1024 * 1024:
        return f"{size / 1024:.1f} KB"
    return f"{size / 1024 / 1024:.2f} MB"


def _card_body(entry: dict[str, Any]) -> str:
    e = html.escape
    s = entry.get("summary") or {}
    kind = entry["kind"]
    if kind == "image" and entry.get("data_uri"):
        dims = f"{s.get('width')}×{s.get('height')}"
        frames = f" / {s['n_frames']} frames" if s.get("n_frames", 1) > 1 else ""
        return f'<div class="info">{e(dims + frames)}</div><img src="{e(entry["data_uri"])}" alt="{e(entry["path"])}">'
    if kind == "json":
        if s.get("top_type") == "object":
            lists = ", ".join(f"{k}: {n} 件" for k, n in s.get("list_counts", {}).items()) or "なし"
            return (f'<div class="info">キー {s.get("n_keys", 0)} 個</div>'
                    f"<pre>{e(', '.join(map(str, s.get('keys', []))))}</pre>"
                    f'<div class="info">リスト件数: {e(lists)}</div>')
        if s.get("top_type") == "array":
            keys = ", ".join(map(str, s.get("first_item_keys", []))) or "-"
            return f'<div class="info">配列 {s.get("length", 0)} 件 / 先頭要素のキー: {e(keys)}</div>'
        return f"<pre>{e(str(s.get('value', '')))}</pre>" if s else ""
    if kind == "html":
        link = entry.get("link", "")
        title = f'<div class="info">title: {e(s.get("html_title", ""))}</div>' if s.get("html_title") else ""
        anchor = f'<a href="{e(link)}">開く</a>' if link else ""
        return f"{anchor}{title}<pre>{e(s.get('excerpt', ''))}</pre>" if s or anchor else ""
    if kind == "text" and s:
        more = " …（以下省略）" if s.get("truncated") else ""
        return f"<pre>{e(s.get('excerpt', ''))}{e(more)}</pre>"
    return ""


def _render_card(entry: dict[str, Any]) -> str:
    e = html.escape
    err = entry.get("error")
    err_html = f'<div class="error">エラー: {e(err)}</div>' if err else ""
    return (f'<div class="card{" err" if err else ""}">'
            f'<div class="path">{e(entry["path"])}</div>'
            f'<div class="info">{e(entry["kind"])} / {e(_fmt_size(entry.get("size")))}</div>'
            f"{err_html}{_card_body(entry)}</div>")


def _render_git(git: dict[str, Any] | None) -> str:
    if not git:
        return ""
    e = html.escape
    parts = [f"<h2>git 差分（base: {e(git.get('base', ''))}）</h2>"]
    if git.get("error"):
        parts.append(f'<div class="error">{e(git["error"])}</div>')
    files = git.get("changed_files", [])
    parts.append(f"<div>変更ファイル {len(files)} 件</div>")
    if files:
        parts.append("<pre>" + e("\n".join(files)) + "</pre>")
    if git.get("stat"):
        parts.append("<pre>" + e(git["stat"]) + "</pre>")
    return "".join(parts)


def render_html(manifest: dict[str, Any]) -> str:
    """manifest（画像は data_uri 付き）から自己完結 HTML を作る。"""
    e = html.escape
    files = manifest.get("files", [])
    errors = manifest.get("errors", [])
    counts = manifest.get("counts", {})
    counts_html = "".join(f"<span>{e(k)}: {n}</span>" for k, n in sorted(counts.items())) or "<span>0 件</span>"
    err_html = ""
    if errors:
        items = "".join(f"<li><code>{e(x['path'])}</code> — {e(x['error'])}</li>" for x in errors)
        err_html = f'<h2>入力エラー（{len(errors)} 件）</h2><ul class="error">{items}</ul>'
    cards = "".join(_render_card(f) for f in files) or '<div class="meta">対象ファイルはありません。</div>'
    title = e(manifest.get("title") or DEFAULT_TITLE)
    return (f'<!DOCTYPE html><html lang="ja"><head><meta charset="utf-8"><title>{title}</title>'
            f"<style>{CSS}</style></head><body>"
            f"<h1>{title}</h1>"
            f'<div class="meta">生成日時: {e(manifest.get("generated_at", ""))} / ファイル {len(files)} 件</div>'
            f"{_render_git(manifest.get('git'))}"
            f'<h2>種別ごとの件数</h2><div class="counts">{counts_html}</div>'
            f"{err_html}"
            f'<h2>ファイル</h2><div class="grid">{cards}</div>'
            "</body></html>")


# ---------------------------------------------------------------------------
# 組み立て
# ---------------------------------------------------------------------------

def build_preview(
    inputs: list[str | Path] | None,
    out_dir: str | Path,
    base: str | None = None,
    title: str | None = None,
) -> dict[str, Any]:
    """preview.html と preview_manifest.json を out_dir に書き、manifest（data_uri なし）を返す。"""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    found, errors = collect_artifacts(list(inputs or []))

    entries: list[dict[str, Any]] = []
    for path, root in found:
        entry = summarize_file(path, root)
        if entry["kind"] == "html":
            try:
                entry["link"] = Path(os.path.relpath(path.resolve(), out.resolve())).as_posix()
            except ValueError:  # Windows で別ドライブ
                entry["link"] = path.resolve().as_uri()
        entries.append(entry)

    counts: dict[str, int] = {}
    for entry in entries:
        counts[entry["kind"]] = counts.get(entry["kind"], 0) + 1

    manifest: dict[str, Any] = {
        "title": title or DEFAULT_TITLE,
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "inputs": [str(p) for p in (inputs or [])],
        "git": git_info(base) if base else None,
        "counts": counts,
        "files": entries,
        "errors": errors,
    }
    (out / "preview.html").write_text(render_html(manifest), encoding="utf-8")

    public = {**manifest, "files": [{k: v for k, v in f.items() if k != "data_uri"} for f in entries]}
    (out / "preview_manifest.json").write_text(json.dumps(public, ensure_ascii=False, indent=2), encoding="utf-8")
    return public


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="PR レビュー用のサンプル出力サマリー（preview.html / preview_manifest.json）を生成")
    ap.add_argument("--inputs", nargs="*", default=[], help="ファイルまたはディレクトリ（複数可・ディレクトリは再帰走査）")
    ap.add_argument("--out-dir", default="preview_out", help="出力先ディレクトリ（既定 preview_out）")
    ap.add_argument("--base", default=None, help="git の比較ベース（例: main）。指定時は変更ファイル一覧と stat を載せる")
    ap.add_argument("--title", default=None, help="ページタイトル")
    args = ap.parse_args(argv)

    manifest = build_preview(args.inputs, args.out_dir, base=args.base, title=args.title)
    out = Path(args.out_dir)
    n_err = len(manifest["errors"]) + sum(1 for f in manifest["files"] if f.get("error"))
    print(f"書き出し: {out / 'preview.html'} / {out / 'preview_manifest.json'}"
          f"（ファイル {len(manifest['files'])} 件・エラー {n_err} 件）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
