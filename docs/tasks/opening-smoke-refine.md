# タスク指示書：初動分類 openings.py の精度改善（opening-smoke-refine 付け替え）

## 経緯と青木の決定（2026-12-01）

- BACKLOG P2 `opening-smoke-refine` の当初指定は「vreplay/opening_playbook.py の初動分類を tools/eval_all.py で測り、スモーク検知結果で改善する」だった。
- 実コード確認の結果、当初指定は測定不能と判明した。eval_all.py は検知（エージェント／スモーク）の評価専用で初動分類のスコアを出すコードが無く、opening_playbook.py の分類には正解ラベルが無い。
- 2026-12-01、青木が対象付け替えを決定した。対象は `vreplay/openings.py`（軌跡ベース初動分類 v2）、評価は `tools/openings_eval.py`、評価データは `C:\Users\Aokki\barrier_v2_data`（243ラウンド、攻撃ラベル156件）。
- openings.py はスモーク入力を持たないため、スモーク連携は今回の範囲外。軌跡ベース分類そのものの改善に集中する。

## ベースライン（2026-12-01 実測、C:\Users\Aokki\osr_eval_base.json）

- 攻撃一致率（全体）: v2 = 112/156（71.8%）、v1 = 127/156（81.4%）
- 類型別 v2: default 104/135、rush 5/15、split 0/3、wait 3/3
- 混同（v2）: default->rush 8件、default->wait 1件、rush->default 10件、split->default 2件、split->rush 1件
- 参考: v1 は類型レベルでは全件 default 予測（rush/split/wait の類型正解は0件）で、81.4% は default の完全一致で稼いでいる。v2 は類型が合っていても完全一致文字列（エリア等）が外れて default で 126件中104件しか一致していない点も大きい。
- 防衛の数値形式再現: v2 = 21/43（今回の完了条件には含めないが、悪化させないこと）

## 完了条件

1. tools/openings_eval.py の攻撃一致率（全体）が旧v1の 81.4%（127/156）を超えること。最低ラインは現行v2の 71.8% 超。
2. 全テストが通ること（従来 559 passed が基準）。
3. 不一致ケースの内訳（類型別・マップ別の前後比較）を報告すること。

## 進め方・制約

- 評価コマンド: `python tools/openings_eval.py --data C:/Users/Aokki/barrier_v2_data --out <json>`。改善前後を同じ条件で比較する。
- **評価側（tools/openings_eval.py のスコア計算・正規化、ラベルデータ）は変更禁止**。比較の物差しを動かさない。
- 変更範囲は vreplay/openings.py とそのテスト（tests/）を基本とする。それ以外のファイルが必要になったら止めて報告する。
- 過学習注意: 156件の個別ケースに合わせ込む分岐（マップ名・ラウンド番号・特定文字列での分岐など）は禁止。分類ロジックとして筋の通る改善（特徴量・閾値・エリア決定方法・類型判定順序など）に限る。
- パラメータ探索をする場合は openings_eval の --param 仕組みを使い、変更したパラメータと根拠を報告する。
- docs/BACKLOG.md は触らない（並行ブランチが編集中）。

## 終わりの条件

- 81.4% 超: PR 作成（本文に前後比較の全体＋類型別、マップ別、変更内容、テスト結果）。
- 71.8% 超〜81.4% 以下: PR を作ってよいが、本文に「v1未達」を明記する。
- 71.8% 以下: PR を作らず、試したことと数字を報告して止まる。
