# タスク指示書：batch の並列化と顔照合の作り置き（Masters 解析の高速化）

- **タスクID / ブランチ**: `task/batch-parallel-20261208`
- **作成日**: 2026-12-08
- **参照すべき `PROMPT.md` の節**: `batch` の説明（`--shard`・`--ids-file` の行）

## 背景・目的
Masters London の Tier1 解析（`tools/tier1.py run` → `vreplay batch`）が 1 マップ約 20〜25 分かかり、
11/6 の Champions（1 マップ 5〜9 分）より大きく遅い。調べた結果：

- `vreplay batch` は 1 マップずつ順に解析する作り（`pipeline.map_workers` は日別の `vreplay run` だけが使う）。
  次の試合の動画も、今の試合が終わるまで取りに行かない。Colab ハイメモリ（8 コア・51GB）でも RAM 6/51GB・GPU 2/15GB しか使っていない。
- 解析中の CPU は user 37%・sys 42%・idle 21%（sys が大きい）。
- エージェント照合（`agents.match`）の 8 割が顔照合 `_face_score`（40 フレームで 5,123 回）。呼ぶたびにテンプレートの縮小と円マスク
  （`_circle_mask` 15,369 回）を作り直している。
- 2 コア（ハイメモリなし）で回していたのも遅さの一因（11/6 は 8 コア）。

精度（検知の仕様・既定値）は変えずに速くする。

## 触ってよいファイル
- `vreplay/batch.py`・`vreplay/__main__.py`・`tools/tier1.py`
- `vreplay/agents.py`（`_circle_mask`・`_face_score`・`match` の中の `fscore` だけ）
- `config/default.yaml`（`batch:` 節の追加だけ。既存の値は変えない）
- `tests/test_batch_parallel.py`（新規）
- `README.md`・`PROMPT.md`（batch の説明）

## 変更内容
1. `batch.run(..., map_workers=None, cv2_threads=None)`。`map_workers` が 2 以上（引数 → `batch.map_workers` の順）なら
   新しい `_run_parallel` で、試合をまたいで最大 N マップを同時に解析する。1（既定）なら今までのコードをそのまま通る。
   - 試合ページの読み込み・スキップ判定（report.json の video_ok）・VOD 無しの失敗・DB 書き込み・通知はメインスレッドだけ。
   - 動画の取得は `video.download_workers` 本で、解析中＋`max(取得本数, N) + pipeline.prefetch_maps` マップ先まで。
   - HUD スキャンの同時本数 `pipeline.scan_slots`・OCR の数 `pipeline.ocr_pool`（0 なら N+1）は日別の run と同じ決め方。
   - 各マップの処理（`analyze_video`・report.json・動画の削除）は 1 マップずつのときと同じ。ログに `[チーム-チーム マップ]` を付ける。
2. `cv2_threads`（引数 → `batch.cv2_threads`）が指定されたときだけ `cv2.setNumThreads`。既定 null で変えない。
3. CLI：`vreplay batch --map-workers N --cv2-threads N`、`tools/tier1.py run --map-workers N --cv2-threads N`（batch へ渡す）。
4. `agents._circle_mask` を `lru_cache` で作り置き（書き換え不可の配列を返す。呼び出し側は読むだけ）。
5. `agents._face_score(..., tcache=None)`：渡されたら、同じテンプレートの大きさ d の縮小版（と灰色版）を使い回す。
   `match` の `fscore` はエージェントごとの dict を渡す（1 回の照合の中だけ）。値は渡さないときと同じ。

## 通すテスト
```powershell
python -m pytest -x -q tests/test_batch_parallel.py tests/test_batch.py
python -m pytest -x -q
```

## 受け入れ条件
- [x] 既定（`batch.map_workers: 1`）では今までと同じコードを通る
- [x] 並列でも report.json の中身が 1 マップずつのときと同じ（作成時刻を除く）・失敗は failed になり次回拾い直す・動画は消える
- [x] `_face_score` の作り置きありなしで値が同じ。既存テストの全ケース（`match` 108 回）で、旧 `_face_score`/`_circle_mask` に戻したときと結果が完全一致
- [x] 全テスト passed（ネットワークなし）
- [ ] Colab 実データで確認（push 後）：`tools/agents_eval.py` の評価ダンプで P/R・wrong_id・ghost が main と完全一致、1 マップあたりの時間
- [x] 実装と別モデルのレビューで「マージしてよい」判定（Round 2）

## 質問・ブロッカー / 相談票
相談先の希望: 青木
件名: batch 並列化ブランチのマージ・push の可否と、並列数の既定値
詰まっていること: 実データ（Colab）での一致確認と時間の計測は、ブランチを push しないと Colab から取れない。
試したこと: ローカルで全テスト・新旧 `match` の突き合わせ（108 回一致）・顔照合の速度（同じ入力で 26% 短縮）。
聞きたいこと:
1. ブランチ `task/batch-parallel-20261208` を push して Colab で検証してよいか（マージはその後に判断）。
2. 並列数の既定値（`batch.map_workers`）を 1 のままにして tier1 の実行時に `--map-workers 3` を付けるか、既定を 3 に上げるか。
3. `--cv2-threads` は実測で決めたい（2・4・未指定を比べる）。測ってよいか。

## レビュー結果・修正履歴
- Round 1（別モデル：Sonnet、diff と指示書だけ）：直してからマージ。
  - 必須1 並列版の DB 取り込み（ingest_report）が try の外 → 失敗で全体が止まる：try に入れ、失敗は failed＋mark_failed にして次へ。
  - 必須2 work() の ensure_pot_server・base_report が try の外 → 全体が止まる・動画が残る：work() 全体を try で包んで必ず (rep, err) を返す。取得が終わっていれば動画も消す。
  - 必須3 Ctrl-C などで with の shutdown(wait=True) が全マップを待つ：finally で shutdown(wait=False, cancel_futures=True)。
    まだ始まっていないマップは取り消す（解析中の最大 N マップは終わるまで続く）。
  - 任意で対応：PO トークンのサーバーの起動を Lock で 1 本ずつ（6）／ジョブ 0 件なら設定を変えずに戻る（8）／_SCAN_SLOT を finally で元に戻す（9）／
    失敗の連続は終わった順に数える旨と、試合ページを最初にまとめて読む旨を docstring に（4・5）／
    テスト追加：取得の窓（取得 1 本・先回り 0・同時 2・6 マップ）、report.json による skip、取り込み失敗、PO トークン失敗、VOD 無し・試合ページ失敗（7）。
- Round 2（同）：マージしてよい（必須なし）。任意のうち、取り込み失敗時に rollback してから failed を記録する点を反映。
  残した任意：解析に入らずに終わったマップの先回り動画が work_dir に残りうる（最大 ahead 本・次回同名で再利用）／試合ページを最初にまとめて読む（--limit で区切る前提）／OCR プールの数は戻さない（batch はプロセスの最後）。

## 完了レポート
- 変えたファイル：vreplay/batch.py・vreplay/agents.py・vreplay/__main__.py・tools/tier1.py・config/default.yaml（batch 節の追加のみ）・README.md・PROMPT.md・tests/test_batch_parallel.py（新規）
- テスト：全テスト passed（724 passed・4 skipped）。既存テストの match 108 回で旧 _face_score/_circle_mask と完全一致。顔照合は同じ入力で 26% 短縮。
- 確認してほしい点：push して Colab で実データの一致（agents_eval のダンプ）と 1 マップあたりの時間を測ること、並列数の既定値、--cv2-threads の値。
