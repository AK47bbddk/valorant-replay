# タスク指示書：PR レビュー用サンプル出力サマリー生成（pr-preview-artifacts）

- **タスクID / ブランチ**: `task/pr-preview-artifacts`
- **作成日**: 2026-12-01
- **参照すべき `PROMPT.md` の節**: なし（既存ツールの流儀に合わせる。`tools/build_playbook_html.py` の argparse・日本語 docstring・PIL/base64 埋め込み、`tools/review_pack.py` の git 呼び出し）

## 背景・目的
PR のレビューでは、コード diff を読むだけでは HTML・ミニマップ画像・GIF・JSON などの出力が「見た目としてどう変わったか」が分からない。
サンプル出力（ファイル／フォルダ）を渡すと、1 枚の自己完結 HTML（`preview.html`）と機械可読な `preview_manifest.json` を作るツールを用意し、PR 上で変更の見た目を確認できるようにする。

## 触ってよいファイル
- `docs/tasks/pr-preview-artifacts.md`（この指示書）
- `tools/pr_preview.py`（新規）
- `tests/test_pr_preview.py`（新規）
- `docs/BACKLOG.md`（`pr-preview-artifacts` 行の指示書リンク列のみ。ステータスは変えない＝PR 作成時に窓口が `PR_OPEN` に更新する）

## 変更内容
1. `tools/pr_preview.py` を新規作成する。
   - CLI（argparse）:
     - `--inputs PATH [PATH ...]`（複数可。ファイルまたはディレクトリ。ディレクトリは再帰走査）
     - `--out-dir`（既定 `preview_out`）
     - `--base`（任意。git の比較ベース。指定時は `git diff --name-only <base>` と `git diff --stat <base>` をサマリーに含める）
     - `--title`（任意）
   - 対象拡張子: `.html .png .gif .jpg .jpeg .json .md .txt`（それ以外はディレクトリ走査時に無視）
   - 出力: `out-dir/preview.html`（外部参照なしの自己完結）と `out-dir/preview_manifest.json`
   - `preview.html`: タイトル・生成日時・git 情報（`--base` 指定時: 変更ファイル一覧と stat）・種別ごとの件数・ファイルごとのカード（相対パス・種別・サイズ）
     - 画像: base64 data URI で埋め込み、CSS で最大幅 320px に制限（大きい画像は PIL で縮小して PNG 化。GIF は小さければアニメーションのまま埋め込む）
     - HTML: 元ファイルへの相対リンク（out-dir 基準）と、タグを除いたテキストの先頭抜粋
     - JSON: トップレベルのキー一覧と、リスト値の件数（トップがリストなら件数と先頭要素のキー）
     - テキスト／Markdown: 先頭 500 文字程度をエスケープして表示
   - `preview_manifest.json`: 生成日時・タイトル・git 情報・種別ごとの件数・ファイル一覧（相対パス・種別・サイズ・要約情報）・エラー一覧
   - 堅牢性: 存在しないパス・読めないファイル・壊れた JSON・git 失敗でも例外で止めず、エラーとして manifest と HTML に記録して続行する。入力 0 件でも空のサマリーを生成する
   - コア関数: `collect_artifacts(paths)`, `summarize_file(path, root)`, `render_html(manifest)`, `build_preview(inputs, out_dir, base=None, title=None)`, `main()`
2. `tests/test_pr_preview.py` を新規作成する（ネットワークなし・`tmp_path` 使用）。
   - JSON / テキスト / HTML / PNG（PIL で生成）の混在入力で `preview.html` と manifest が生成され、画像が data URI で埋め込まれ、JSON 要約にキーが含まれる
   - 存在しないパス・壊れた JSON を混ぜても止まらず、エラーとして記録される
   - 入力 0 件で空サマリーが生成される
   - HTML 埋め込み時に特殊文字がエスケープされる

## 通すテスト
```powershell
python -m pytest -x -q tests/test_pr_preview.py tests/test_perf.py
```

## 受け入れ条件
- [ ] 指定したテストがすべてネットワークなしで通る
- [ ] 空入力・部分失敗時に例外で停止しない
- [ ] 仕様変更がある場合、`PROMPT.md` 該当節および `README.md` を更新済み（今回は新規ツール追加のみで既存仕様の変更なし）
- [ ] 実装と別モデルのレビューで「マージしてよい」判定を取得済み

## 質問・ブロッカー / 相談票（3周で解決しない・仕様判断が必要な場合）
<!-- なし -->

## レビュー結果・修正履歴
<!-- Round 1〜3 の判定と対応内容を記録する -->

## 完了レポート
<!-- 変えたファイル / テスト結果 / 迷ったところ・確認してほしい点 -->
