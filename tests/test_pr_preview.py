from __future__ import annotations

import json
from pathlib import Path

from PIL import Image

from tools import pr_preview as PP


def _make_samples(root: Path) -> Path:
    d = root / "samples"
    (d / "sub").mkdir(parents=True)
    Image.new("RGB", (40, 30), (255, 0, 0)).save(d / "minimap.png")
    Image.new("RGB", (1200, 800), (0, 128, 255)).save(d / "sub" / "big.jpg")
    (d / "summary.json").write_text(
        json.dumps({"map_name": "summit", "rounds": [1, 2, 3], "team1": "LOUD"}), encoding="utf-8"
    )
    (d / "notes.md").write_text("# メモ\n<b>太字</b> & 本文\n" + "x" * 1000, encoding="utf-8")
    (d / "sub" / "report.html").write_text(
        "<html><head><title>レポート</title><style>.a{}</style></head><body><h1>Summit</h1><p>R01 ATK</p></body></html>",
        encoding="utf-8",
    )
    (d / "ignored.bin").write_bytes(b"\x00\x01")
    return d


def _load(out: Path) -> tuple[str, dict]:
    html_text = (out / "preview.html").read_text(encoding="utf-8")
    manifest = json.loads((out / "preview_manifest.json").read_text(encoding="utf-8"))
    return html_text, manifest


def test_mixed_inputs_generate_html_and_manifest(tmp_path):
    samples = _make_samples(tmp_path)
    out = tmp_path / "out"

    PP.build_preview([samples], out, title="テスト<プレビュー>")
    html_text, manifest = _load(out)

    paths = {f["path"]: f for f in manifest["files"]}
    assert set(paths) == {"minimap.png", "sub/big.jpg", "summary.json", "notes.md", "sub/report.html"}
    assert manifest["counts"] == {"image": 2, "json": 1, "text": 1, "html": 1}
    assert manifest["errors"] == []
    assert all(f.get("size", 0) > 0 for f in manifest["files"])

    # 画像は data URI で埋め込み、manifest には data URI を入れない
    assert html_text.count("data:image/") == 2
    assert "data_uri" not in json.dumps(manifest)
    assert paths["sub/big.jpg"]["summary"]["width"] == 1200

    # JSON 要約にトップレベルキーとリスト件数
    js = paths["summary.json"]["summary"]
    assert js["keys"] == ["map_name", "rounds", "team1"]
    assert js["list_counts"] == {"rounds": 3}
    assert "map_name" in html_text

    # HTML は相対リンクと抜粋（style は除外）
    h = paths["sub/report.html"]
    assert h["summary"]["html_title"] == "レポート"
    assert "Summit" in h["summary"]["excerpt"] and ".a{}" not in h["summary"]["excerpt"]
    assert h["link"] == "../samples/sub/report.html"

    # テキストは 500 文字程度に切り詰め、エスケープされる
    t = paths["notes.md"]["summary"]
    assert len(t["excerpt"]) == PP.TEXT_EXCERPT_CHARS and t["truncated"]
    assert "&lt;b&gt;太字&lt;/b&gt; &amp; 本文" in html_text
    assert "<b>太字</b>" not in html_text
    assert "テスト&lt;プレビュー&gt;" in html_text


def test_missing_path_and_broken_files_do_not_stop(tmp_path):
    samples = _make_samples(tmp_path)
    (samples / "broken.json").write_text("{not json", encoding="utf-8")
    (samples / "fake.png").write_bytes(b"not a png")
    out = tmp_path / "out"

    manifest = PP.build_preview([tmp_path / "nope", samples, tmp_path / "x.exe"], out)
    html_text, saved = _load(out)

    assert saved["errors"][0]["path"].endswith("nope")
    assert len(saved["errors"]) == 2  # 存在しないパスと対象外拡張子
    by = {f["path"]: f for f in manifest["files"]}
    assert "JSON" in by["broken.json"]["error"]
    assert by["fake.png"]["error"]
    assert by["summary.json"].get("error") is None
    assert "入力エラー" in html_text and "broken.json" in html_text


def test_zero_inputs_generate_empty_summary(tmp_path):
    out = tmp_path / "out"

    manifest = PP.build_preview([], out)
    html_text, saved = _load(out)

    assert saved["files"] == [] and saved["counts"] == {} and saved["errors"] == []
    assert saved["generated_at"]
    assert manifest["git"] is None
    assert "対象ファイルはありません" in html_text


def test_git_failure_is_recorded(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)  # git リポジトリ外
    manifest = PP.build_preview([], tmp_path / "out", base="no-such-ref")
    assert manifest["git"]["base"] == "no-such-ref"
    assert manifest["git"]["error"]
    assert manifest["git"]["changed_files"] == []


def test_main_cli(tmp_path, capsys):
    samples = _make_samples(tmp_path)
    out = tmp_path / "cli_out"

    assert PP.main(["--inputs", str(samples / "summary.json"), "--out-dir", str(out), "--title", "CLI"]) == 0

    _, saved = _load(out)
    assert saved["title"] == "CLI"
    assert [f["path"] for f in saved["files"]] == ["summary.json"]
    assert "書き出し" in capsys.readouterr().out
