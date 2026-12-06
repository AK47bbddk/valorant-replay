# 開発バックログ（自律開発キュー）

このファイルは、`/teamwork` や `/goal` などの自律エージェントが **次に実装すべきタスクを上から順に拾うためのキュー** です。

## 運用ルール（エージェント向け）

1. ステータスが `TODO` のうち、**最も優先度（P0 → P1 → P2）が高いもの** を 1 つ選ぶ。
2. 選択時にステータスを `IN_PROGRESS` に更新する（または実装完了時に `PR_OPEN` へ更新する）。
3. 指示書（`docs/tasks/<id>.md`）がまだ無い場合は `docs/tasks/_TEMPLATE.md` から作成する。
4. ブランチ `task/<id>` を切り、実装・`pytest`・別モデルレビュー（最大 3 周）を行う。
5. レビューで「マージしてよい」が出たら `task/<id>` を `git push` し、`.github/pull_request_template.md` に沿って **GitHub Pull Request を自動作成** する（`main` への直接マージは禁止）。
6. PR 作成後、ステータスを `PR_OPEN`（PR 番号付き）に更新し、**ユーザーのチェックを待たずに次の `TODO` タスクへ進むか、コンテキストの競合を避けるため待機・報告する**。
   - 依存関係がない別タスクは別ブランチで先行着手してよい。
   - 同じファイルを触るタスクは前の PR がマージされるまで待つ。

---

## P0（最優先・直近で実装するタスク）

| ID | 状態 | タイトル | 指示書 | 主な対象ファイル | 完了条件 / 確認方法 |
|---|---|---|---|---|---|
| `agent-dot-accuracy` | `DONE` | ミニマップ・エージェント点検知の高精度化（2段階 MLP+2D CNN ＆ `dot_mask` カバー率改善） | [agent-dot-accuracy.md](tasks/agent-dot-accuracy.md) | `vreplay/agent_dots.py`, `vreplay/minimap.py`, `vreplay/tactics.py`, `vreplay/data/agent_dot_model.npz`, `tools/train_agent_dot.py` | PR #6 マージ済み（P=0.929, R=0.933, F1=0.931） |
| `smoke-detection-accuracy` | `DONE` | 定半径（`R≈9.0px@H=304`）ドームスモーク検知器とクリーンミニマップ構造事前知識による高精度化 | [smoke-detection-accuracy.md](tasks/smoke-detection-accuracy.md) | `vreplay/smoke_detector.py`, `vreplay/data/smoke_model.npz`, `tools/train_smoke_detector.py`, `vreplay/smokes.py`, `tests/test_smokes.py` | PR #7 マージ済み |
| `non-playable-mask-hardening` | `DONE` | 透過＝非プレイ可能領域マスクの強化（全 13 マップ公式アルファ同梱・`register_art_auto`・`playable_region` 厳密パス） | [non-playable-mask-hardening.md](tasks/non-playable-mask-hardening.md) | `tools/build_map_alphas.py`, `vreplay/data/map_alphas.npz`, `vreplay/minimap.py`, `vreplay/tactics.py`, `vreplay/smokes.py`, `tools/eval_all.py` | PR #8 マージ済み |
| `temporal-dot-correction` | `DONE` | 1R @ 2秒間隔の ±2 秒時系列補正（ハンガリアン重なり補完・低閾値スナップ・スモーク単発 FP 抑止） | [temporal-dot-correction.md](tasks/temporal-dot-correction.md) | `vreplay/temporal.py`, `vreplay/agent_dots.py`, `vreplay/tactics.py`, `tools/eval_temporal_gif.py`, `tests/test_temporal.py` | PR #9 マージ済み |

---

## P1（自律改善ループの基盤）

| ID | 状態 | タイトル | 指示書 | 主な対象ファイル | 完了条件 / 確認方法 |
|---|---|---|---|---|---|
| `tracking-measure-r1` | `DONE` | 可視カバー率と Precision 併記の測定基盤（`--visible` / `--causes` / `precision_sample.py`） | [tracking-measure-r1.md](tasks/tracking-measure-r1.md) | `tools/track_coverage.py`, `tools/precision_sample.py`, `tests/test_track_measure_r1.py` | `off_r2` 公称値一致（`det 5728 / any 7254 / whole 0`）、可視カバー率 `vis_det 82.8%(0.5D)/85.3%(1.0D)`・`vis_any 99.4%(0.5D)/99.3%(1.0D)`、`A_r1`→`B_020_only` 差分 86 件から 40 件目視分類で Precision `7.5% (3/40)`（本物 3 / 誤同定 10 / 偽位置 27 / 重複 0）、`task/tracking-measure-r1` コミット済み |
| `pr-preview-artifacts` | `DONE` | PR レビュー用のサンプル出力（HTML/ミニマップ画像要約）自動生成スクリプト | [pr-preview-artifacts.md](tasks/pr-preview-artifacts.md) | `tools/pr_preview.py`, `tests/test_pr_preview.py` | コード diff を読まなくても変更の見た目を PR 上で確認できるサマリーを生成できる。PR #17 マージ済み |

---

## P2（精度・機能改善バックログ）

| ID | 状態 | タイトル | 指示書 | 主な対象ファイル | 完了条件 / 確認方法 |
|---|---|---|---|---|---|
| `accuracy-stage1-r1` | `マージ待ち` | 精度改善プログラム 段階1（追跡・補間・後埋めの改善、5秒格子確認・文書同期済み） | [accuracy-stage1-r1.md](tasks/accuracy-stage1-r1.md) | `vreplay/track.py`, `vreplay/tactics.py`, `vreplay/agents.py`, `tools/build_detections.py`, `tools/track_coverage.py`, `config/default.yaml`, `tests/test_accuracy_stage1.py`, `tests/test_track_fix4.py`, `PROMPT.md`, `README.md`, `docs/tasks/accuracy-stage1-r1.md`, `docs/BACKLOG.md` | 1s dev130（Track CL-R 79.58%→80.72%, CL-P 81.44%→86.84%, backfill Ghost 53→0）、5s dev130 確認（現行 `interp_max_gap=8.0` 維持: 5s CL-R 67.34% / CL-P 87.33%, 候補A/Bは CL-P -0.31pt・補間 Ghost率 40.0% で不採用）、H43 非劣化、対象19ファイル 211 passed / 全テスト 634 passed（既知16 failed 一致）、Sonnet レビュー 2/3「マージしてよい」、`PROMPT.md`/`README.md` 同期済み、`task/accuracy-stage1-r1` コミット済み（push・PR・マージ未実施） |
| `accuracy-stage0-r1` | `DONE` | 精度改善プログラム 段階0（新KPI測定基盤＋GT拡大下書き・確認パッケージ＋7分類原因監査＋YOLO PoC棚卸し・実測・凍結） | [accuracy-stage0-r1.md](tasks/accuracy-stage0-r1.md) | `tools/track_coverage.py`, `tests/test_accuracy_stage0.py`, `docs/tasks/accuracy-stage0-r1.md`, `docs/BACKLOG.md` | 新KPI（CL-Recall/CL-Prec＋Wilson 95%CI）実装、25R(`det 77.92%/any 96.69%/whole 0`)・H43確定43f/320配置(`Raw CL-R 79.38%±4.42pt, CL-P 95.13%`, `25R重複5f Track CL-R 83.33%`)・Vision下書き計210f(`dev 130f/1099配置`＋`test_sealed 80f/726配置`, `is_human_confirmed: false`厳密分離)＋確認HTML生成（不足分・要確認数を明記）、7分類MECE監査100%・後埋め損失内訳・分岐材料整理、`vr-merge-a` `minimap-yolo-poc` 凍結完了（ローカルタグ `archive/minimap-yolo-poc-20261205`→`223d9ab`、ブランチ削除、push なし）。対象 49 passed / 全体 624 passed（既知16 failed 一致）、Sonnet レビュー 2/3「マージしてよい」、`task/accuracy-stage0-r1` コミット済み（push・PR・マージ未実施） |
| `det-quality-r2` | `DONE` | 検知品質改善プログラム第2段（測定前提整備・全エージェント見本整備・カットアウェイ除外・`_backfill_start` 修正・静止模様除外・`interp_kind` タグ付け・表示面の方針実装） | [det-quality-r2.md](tasks/det-quality-r2.md) | `vreplay/tactics.py`, `vreplay/track.py`, `vreplay/board_img.py`, `vreplay/playbook_v5.py`, `tools/track_coverage.py`, `tools/build_detections.py`, 表示対象ファイル, `tests/test_det_quality_r2.py`, `docs/tasks/det-quality-r2.md`, `docs/BACKLOG.md` | 項目0（本番同形ハーネス＋30/30見本）・案1（VOD安全ガード）・案4（`interp_kind`測定、`backfill` V60 Ghost 88.24% / 案2+3適用時 76.47%）・項目5（5ファイル既定非表示＋トグル/引数復元＋Space用データ/仕様書）完了（Space は 2026-12-05 適用済み、ラベル30件不変を検証）。案2・案3は実測＋目視（27/27偽位置ドリフト、Raw 49/50=98.0%真FP、Sunset Omen FP 5→0、H43 ID P +2.09pt、V60 Track P +1.74pt）完了後に一時差し戻しとなったが、2026-12-05に青木が基準読み替え（位置基準で判定し any の小幅減を許容）を承認して採用・再適用済み（再測定で prop2 / prop3_d04 を完全再現し生成軌跡も一致、Sonnet 指摘2点も反映）。対象 165 passed / 全体 618 passed（既知16 failed 一致）、再適用分の Sonnet レビュー1周目「マージしてよい」、`task/det-quality-r2` コミット済み（push・PR・マージ未実施） |
| `det-quality-r3-static-guard` | `TODO` | 静止模様除外（det-quality-r2 案3）の焼き付き対策ガード: 同ラウンド・同キャラの高確信点近傍は static 除外の対象外にする | [det-quality-r2.md](tasks/det-quality-r2.md) §案3 | `vreplay/agents.py`, `vreplay/tactics.py`, `tests/test_det_quality_r2.py` | 案3の `saved_match` 26/78件（背景中央値に焼き付いた定位置守りの取りこぼし）を回復しつつ、Sunset Omen FP 5→0 と位置 Precision 改善（H43 ID P 95.13% / V60 Track P 88.53%）を維持すること。採用判定は軌跡レベル3点セット＋位置基準（2026-12-05の青木の読み替え基準） |
| `opening-smoke-refine` | `DONE` | スモーク検知結果を使った初動分類（Fake / Split / Default）の精度改善 | [opening-smoke-refine.md](tasks/opening-smoke-refine.md) | `vreplay/opening_playbook.py`, `tests/test_opening_playbook.py` | `smoke-detection` マージ後、`eval_all` で初動分類スコアが向上すること（対象を openings.py へ付け替えて PR #20 で完了） |
| `tracking-coverage-r4` | `DONE` | 対象3ユニットの VOD からフレームを再抽出し `build_detections.py --temporal` で detections を再生成して実測する | [tracking-coverage-r4.md](tasks/tracking-coverage-r4.md) | `docs/tasks/tracking-coverage-r4.md`, `docs/BACKLOG.md` | 3ユニット全て再生成・差し替え完了（コード変更なし）。全体の最終値 `det 69.3%->75.3% / any 92.6%->95.8% / whole 115->32`（再生成3ユニット時点では det 75.1% / any 95.4%。2026-12-03の青木決定で split のみ原本へ戻し、haven / lotus は再生成版のまま。split の最終値は det 69.9% / any 93.0% / whole 32 で、正体は R15 攻撃 Neon）。誤同定3件・83秒は `any` 基準で100%回収（`det` 基準では 60/83秒: haven R14 Yoru +32s, lotus R5 Neon any+32s/det+14s, lotus R8 Neon any+19s/det+14s）、split R15 Neonは再生成でも+5sのみで検知器側課題の裏付け。対象5 passed / 全体592 passed, 1 skipped, 5 failed（既知5件のみ、`C:\content`退避後に再実行） |
| `playbook-v5-smoke-summary` | `DONE` | プレイブック（v5 / Notion）への初動スモーク傾向サマリー追加 | [playbook-v5-smoke-summary.md](tasks/playbook-v5-smoke-summary.md) | `vreplay/playbook_v5.py`, `vreplay/notion_playbook.py` | 既存テストが通り、スモークの有無で出力が壊れないこと。PR #18 マージ済み |
| `tracking-coverage-r3` | `DONE` | 測定側の前段照合を本番相当（2周目 priors_for 照合）に揃える | [tracking-coverage-r3.md](tasks/tracking-coverage-r3.md) | `tools/build_detections.py`, `tests/test_track_coverage_r3.py` | 前提確認で分岐 B（既存データに画像・第2候補・未割当点なし）と確定。再ラベル付けはせず、将来の本番相当生成ツール `tools/build_detections.py`（`second_score`・`unassigned` 拡張含む）とテストを実装し、選択肢 A/B/C を相談票に記録（対象 78 passed / 全体 591 passed, 既知 5 failed） |
| `openings-structure-r2` | `DONE` | 初動分類の判定構造改善（Haven 遅ラッシュの同期性判定・Ascent Mid/B の動的帰属） | [openings-structure-r2.md](tasks/openings-structure-r2.md) | `vreplay/openings.py`, `tests/test_openings.py` | PR #21 で完了（121/156 = 77.6%、default 115件）。`openings_eval` と `pytest` で確認 |
| `tracking-detector-r1` | `DONE` | 検知器診断・改善 r1（Split 再生成再現度と Neon 検知漏れの切り分け・修正） | [tracking-detector-r1.md](tasks/tracking-detector-r1.md) | `config/default.yaml` | `thr=0.58`, `cand_nms=0.55` で 3 ユニット再生成同士の参考比（対 `r4` 旧パラメータ）`det 75.1%→76.1%`, `any 95.4%→96.3%`, `whole 32→0`（同一フレーム比較はスクリーニング `det 764→818`, `any 92.4%→96.0%`、Haven `det +5.0pt`, Lotus `any +2.9pt`；live 原本混在比 `det 75.3%→76.1%`, `any 95.8%→96.3%`・`task/tracking-detector-r1` コミット済み） |
| `tracking-detector-r2` | `DONE` | 検知器改善 r2（`neg` フィルタの Omen 誤却下対策と Neon 等の密集・候補未生成救済） | [tracking-detector-r2.md](tasks/tracking-detector-r2.md) | `config/default.yaml`, `vreplay/agents.py`, `tests/test_track_fix5.py` | `neg_diff 0.15→0.20` 採用（6 マップ 25R `--temporal` 再生成比 `det 76.7%→77.1%`, `any 97.3%→97.6%`, `whole 0`、Split R15 Omen `any 12→32`；対 live 基準 `det 75.3%→77.1%`, `any 95.8%→97.6%`, `whole 32→0`）。`neg_roster_gate=True` は Ascent R14 `any -12` で不採用（既定 `False`）、Neon 密集 `gray` 緩和も効果なしで不採用（`task/tracking-detector-r2` コミット済み） |
| `openings-formation-r3` | `DONE` | 攻撃の序盤配置（人数配分 5-0 等）の算出と 5-0 ラッシュ経路の追加 | [openings-formation-r3.md](tasks/openings-formation-r3.md) | `vreplay/openings.py`, `tests/test_openings.py` | PR #22 で完了（127/156 = 81.4%、default 111/131 で main と同数）。`openings_eval` と `pytest` で確認 |
| `tracking-coverage-r2` | `DONE` | 追跡カバー率の改善 r2（丸ごと欠けの診断＋可能な範囲の回収） | [tracking-coverage-r2.md](tasks/tracking-coverage-r2.md) | `docs/tasks/tracking-coverage-r2.md` | 25ラウンドの丸ごと欠け（4件・115選手×秒）を診断完了：純粋未検知1件(32s)・前段誤同定+未検知複合2件(51s)・前段誤同定1件(32s)、`track.py`回収可能分0件、`det 69.3%/any 92.6%`維持、検知器/照合器側タスクを切り分け済み |
| `tracking-coverage-r1` | `DONE` | 追跡カバー率の改善（同定の救済・スポーン側の所属固定・開始側の後方補完） | [tracking-coverage-r1.md](tasks/tracking-coverage-r1.md) | `vreplay/track.py`, `tools/track_coverage.py`, `tests/test_track_coverage_r1.py` | PR #23 で完了（25ラウンド限定測定で補完後 85.8%→92.6%、開始側の空白は解消。最終目標 95%／99.5% へは検知器側の後続課題が残る） |
| `openings-split-phase` | `DONE` | `split` の `openings` からの除外（`classify_attack` 廃止・評価集計除外） | [openings-split-phase.md](tasks/openings-split-phase.md) | `vreplay/openings.py`, `tools/openings_eval.py`, `tests/test_openings.py` | 測定 128/154=83.1%（基準線一致）・`pytest` 通過・レビュー結果（マージ可） |

---

## 完了済み（直近のアーカイブ）

| ID | 状態 | タイトル | PR / コミット |
|---|---|---|---|
| `backlog-pr-ci` | `DONE` | バックログ・PR 運用・CI 基盤の整備 | PR #2 (`bd2d887`) |
| `smoke-detection` | `DONE` | ミニマップからのスモーク位置検知と初動分類への連携 | PR #3 (`f00cd1f`) |
| `eval-all` | `DONE` | ブラインドデータセット統合評価ツール `tools/eval_all.py` の整備 | PR #4 (`960192e`) |
| `playable-minimap-region` | `DONE` | ミニマップ存在判定・プレイ可能床マスク導入による誤検知抑止とブラインド評価改善 | PR #5 (`2217e61`) |
