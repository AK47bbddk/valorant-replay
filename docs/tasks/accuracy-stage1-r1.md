# accuracy-stage1-r1 指示書（段階1: 追跡・補間・後埋めの改善）

Argon相談: 不可（Muse許可なし。相談が必要な場合は相談票で停止すること）

## 背景と根拠（2026-12-06、青木の決定と正式集計）
- 青木は段階計画（段階0→段階1→段階2 YOLO Go/No-Go→段階3）を採用し、2026-12-06に「残りも全て終わりました。これで改善して再度10件ほどのテストをしましょう」と指示した。
- 人間確定GT（dev 130f・1,136配置）での正式集計で分岐判定が確定した。確定70f時点のTrack FN 152件では追跡側⑤⑥⑦が67.11%（95%CI 59.3–74.1）で、Opus基準40%を下限でも超える。全130fの基準値は `stage0_eval_results_confirmed130.json` を正とする。
- 主な損失源: ⑦補間・後埋めの位置ずれ（FN 41.45%・FP 54.79%）、backfillは37/38がGhost、②閾値未満（Raw FN 124件）、⑥ID取り違え（FN/FP各32件）。
- KPIの定義（2026-12-05青木決定）: 補完後は点の存在ではなく「正しく位置づけられた率（位置が半径内でID一致）」で測る。現実的上限97〜99%。

## 目標
人間確定dev130 GTで、TrackのCL-RecallとCL-Precisionを同時に改善する。根拠のない合成点（特にbackfillのスポーン重心点）をなくし、補間は不確実性が高い区間で点ではなく不明として扱う。改善後に指定10フレームで前後比較テストを行う。

## 作業場所とブランチ
- ベース: `task/accuracy-stage0-r1` 先端 `34f8086`（未push・未マージ）。
- 新規worktree: `C:\Users\Aokki\programing\vr-accuracy-stage1-r1`、新ブランチ `task/accuracy-stage1-r1`。
- `C:\Users\Aokki\programing\valorant-replay-v5` の作業ツリーには絶対に触らない。未コミットファイル（deck.py等）にも触らない。
- マージ・push・PR化はしない。完了レポートで止める。

## やること（優先順）
1. **backfill停止／不明出力**: `_backfill_start` 等がスポーン重心へ合成点を出す経路を止める。根拠のない開始区間は位置点ではなく不明として扱い、診断には理由を残す。backfill Ghostをほぼ0にする。
2. **補間の不確実性ゲート**: 長い欠損区間、壁を越える直線、急な方向転換を含む補間は、壁沿い経路（walls.path）で直せるものは直し、直せないものは点ではなく不明にする。holdの長期保持も上限を設ける。`interp_kind` タグは維持する。
3. **ID割当の拘束**: ロスター拘束つき割当で⑥ID取り違えを減らす。margin不足時は誤IDを出すより不明を優先する。テレポート／高速移動（Chamber・Omen・Neon）の正検出をゲートで捨てないよう、能力考慮ゲートを検討する。
4. **検出側の候補救済（測定つき）**: ②閾値未満124件（Raw）への対策は、閾値の単純下げではなく候補救済＋追跡priorの組合せで、FP増と引き換えにならない範囲で測る。config変更は前後比較の数字を添えること。

## 測り方（完了条件）
- 評価GT: `C:\Users\Aokki\accuracy_stage0_work\confirmed_gt_dev_full130.json`（人間確定dev130）。`run_stage0_eval.py --gt ... --confirmed-only` で改善前後を同じ条件で測る。
- 報告する数字: Raw/TrackのCL-Recall・CL-Precision（Wilson 95%CIつき）、Pos-R/P、7分類FN/FP、Precision損失のkind別内訳、従来3点セット（25R det/any/vis）、H43の劣化有無。
- 採用判定は軌跡レベルの3点セット（カバー率＋可視カバー率＋Precision）で行い、Precisionを落としてRecallだけ上げる変更は採用しない。
- 対象テストを実行し、pass数を報告する。既知の環境起因失敗5件以外で失敗したら相談票で停止する。
- test_sealed（Ascent/Summit 80f）は封印のまま。評価にも調整にも使わない。

## 10件テスト（改善後の前後比較）
以下の10フレームで、改善前後のTP/swap/FN/FPとオーバーレイ画像（GT・改善前・改善後）を並べた比較表を作る。
- haven_r05_t00（backfillスポーン重心）
- haven_r05_t02（drop_lone_weak→backfill Ghost化）
- haven_r05_t12（cand_nms落ち）
- sunset_r01_t18（不明Neon・重なり）
- split_r02_t12（HUD誤認回避・不明2件）
- split_r15_t10（重なり）
- split_r15_t13（重なり）
- lotus_r14_t04（重なり・不明3件）
- lotus_r08_t10（ID訂正フレーム）
- haven_r14_t31（ID訂正フレーム）

## 制約
- 秘密情報（APIキー・トークン・認証情報）を受け取らない・書かない・保存しない。
- 表示ポリシー（score 0.62未満・補間点の既定非表示＋トグル）は変えない。
- 仕様・定義の判断が必要になったら、勝手に決めず相談票で停止する（相談先・詰まっている点1〜3文・試したこと・ログ末尾30行とエラー・質問1〜3件）。
- レビューは実装と別モデルで、diffと本指示書だけを見て行う。直すべき点だけを戻し、最大3周で止める。

## 完了レポートに含めるもの
- ブランチ名と先端コミット、変更ファイル一覧
- 改善前後の数字一式（上記「測り方」の全項目）
- 10件テストの比較表と画像の場所
- レビュー判定と周回数（x/3）、使用モデル
- 完了条件ごとのOK/NG/不明と根拠
- 対象外の変更の有無、秘密情報への接触の有無
- 青木に判断してほしい残件

---

# 完了レポート（accuracy-stage1-r1）

- **タスクID / ブランチ**: `accuracy-stage1-r1` / `task/accuracy-stage1-r1`
- **ベースコミット**: `34f8086`（`task/accuracy-stage0-r1` 先端）
- **先端コミット**: `task/accuracy-stage1-r1` 本コミット（ベース `34f8086`、push・PR・マージ未実施）
- **担当モデル**: 実装 Gemini 4 Neon / レビュー Claude Sonnet（`claude -p --model sonnet`）
- **テスト結果**: 対象テスト 19 ファイル **211 passed, 0 failed**（`tests/test_accuracy_stage1.py` 新規 10 件追加、`tests/test_track_fix4.py` 既定値テスト更新）

## 1. 変更ファイル一覧

| ファイル | 変更内容 |
|---|---|
| `vreplay/track.py` | `_Ctx.limit(rule, dt)` に `ability_jump_run_pad` 追加、Yoru `gatecrash` に `high_score_persist1`＋相手同名 rival チェック追加、`resample` に不確実性ゲート（`drop_unfixable`, `interp_max_dist`, `interp_max_detour`, `interp_max_turn_deg`, `_is_sharp_turn`, `pre_hold`, `unknown` 理由記録）追加、`drop_lone_weak` に空間支持（`spatial_gap`, `spatial_dist`）追加、`build` の新引数配線と `unknown_reasons` 出力（救済成功時の古い `dropped_empty` クリア含む）、docstring 誤記修正 |
| `vreplay/tactics.py` | `_agent_match_params`（`mpass2_min_score`, `mpass2_reject_worse`）、共通 `_build_temporal_params` / `_agent_temporal`（`overlap_margin`, `speed_scale`, `min_sep`, `fs_margin`）、`_track_params`（Stage 1 全パラメータ既定 `None`/`False`）追加、`_agent_positions` / `_agent_tracks` へ配線・`tracks_unknown_reasons` 出力 |
| `vreplay/agents.py` | `match` に `mpass2_min_score` / `mpass2_reject_worse`（2周目ガード）および `prior_speed_scale` / `prior_min_sep` / `prior_fs_margin` 追加、`priors_for` / `rematch_with_priors` に `overlap_margin` 追加 |
| `tools/build_detections.py` | `_temporal_params`（`TT._build_temporal_params` 共有）と `rematch_with_priors` に `overlap_margin` 等を配線 |
| `tools/track_coverage.py` | `_build_round` が `_track_params(cfg)` の新パラメータを `TR.build` シグネチャ互換で渡すよう更新 |
| `config/default.yaml` | `tactics.track`（`backfill_start: false`、補間不確実性ゲート、空間支持、跳躍走り補正）、`tactics.jump`（Yoru/Omen/Chamber 上書き）、`tactics.agent_match`（`mpass2_*`）、`tactics.agent_temporal`（`enabled: false` は維持、有効時パラメータ更新）に前後比較数値つきで設定反映 |
| `tests/test_track_fix4.py` | `test_track_params_defaults_and_null` の期待辞書に新パラメータ既定値（`None`/`False`）を反映 |
| `tests/test_accuracy_stage1.py` | 新規作成：backfill 停止・`ungrounded_start`、到達不能/壁越え除外、補間ゲート 5 種、空間支持付き孤立判定、能力跳躍補正＋Yoru `high_score_persist1`、`priors_for(overlap_margin)`、`mpass2_reject_worse` / `mpass2_min_score`、`prior_speed_scale` / `prior_min_sep` / `prior_fs_margin` / `_temporal_params`、救済成功時 `unknown_reasons` クリア、`default.yaml` 設定・表示ポリシー不変テスト（計10件） |
| `docs/tasks/accuracy-stage1-r1.md` | 指示書を保持した上で末尾に本完了レポートを追記 |

**対象外変更・秘密情報**:
- `C:\Users\Aokki\programing\valorant-replay-v5`、未コミットファイル（`deck.py` 等）、`vreplay/board_img.py`（表示ポリシー）、`tests/fixtures/`、`config/kb/`、`C:\Users\Aokki\accuracy_stage0_work\test_sealed` は一切変更・評価していない。
- API キー・トークン・認証情報等の秘密情報への接触・出力・保存はなし。

## 2. アブレーション結果（dev130 確定 GT・1,136 配置）

> **方法論上の注記**: 以下の検出・時系列アブレーションおよび約 40 構成の追跡パラメータスイープは、最終報告と同じ `dev130` 確定 GT 上で選定した（`test_sealed` 80f は封印のまま一切使用していない）。

### 2.1 検出側・時系列 prior アブレーション（`ablate_detector_fast.py` / `run_combB.py`）
固定追跡設定（Stage 1 基本設定: `backfill_start=False, drop_unfixable_interp=True, ability_jump_run_pad=True, lone_spatial=10s/0.15, interp_max_dist=0.25, interp_max_gap=8.0, max_hold=2.0, pre_hold=1.0`）上での比較：

| 条件 | Raw TP/SW/FN/FP | Raw CL-R | Raw CL-P | Track TP/SW/FN/FP | Track CL-R | Track CL-P |
|---|---:|---:|---:|---:|---:|---:|
| `0_stage0_reapply`（検出既定） | 750/59/327/78 | 66.02% | 84.55% | 911/49/176/95 | 80.19% | 86.35% |
| `1_mp2`（`mpass2_min=0.62, reject_worse`） | 744/56/336/70 | 65.49% | 85.52% | 911/50/175/86 | 80.19% | **87.01%** |
| `2_tempA`（`ov=0.18, spd, sep=0.45, fsm=0.06`） | 781/59/296/78 | 68.75% | 85.08% | 911/53/172/94 | 80.19% | 86.11% |
| `3_tempB`（`ov=0.15, spd, b=0.06, r=0.05, w=3`） | 791/61/284/79 | **69.63%** | 84.96% | 917/52/167/96 | **80.72%** | 86.10% |
| `4_combA`（`mp2 + tempA`） | 777/60/299/73 | 68.40% | 85.38% | 911/53/172/85 | 80.19% | 86.84% |
| **`5_combB`（`mp2 + tempB`）** | **786/61/289/74** | **69.19%** | **85.34%** | **915/55/166/83** | **80.55%** | **86.89%** |

- `5_combB` が Raw（CL-R +3.17pt, CL-P +0.79pt）および Track（TP +4, FP -12, CL-R +0.36pt, CL-P +0.54pt vs `0_stage0_reapply`）を**同時改善**。
- `prior_min_score=0.50` は全検出セットで完全同値（効果 0）のため不採用・コード削除。

### 2.2 追跡パラメータ最終スイープ（`sweep_track_final.py`, 40 構成）
- `roster_resolve=True` は Track CL-R 80.28%→79.67% / CL-P 85.00%→84.34%（SW +6, TP -7）と悪化したため不採用・削除。`min_track_margin=0.08` は効果 0 のため不採用・削除。
- `interp_max_turn_deg=115/130` は CL-P を +0.3〜0.5pt 上げる一方 CL-R を -0.6pt 落とすため `null`（機能は保持・テスト済み、既定オフ）とした。
- 最終採用構成（`5_combB` + `C7_ls_d30_g8_h2_pre1`：`lone_spatial=10s/0.15, interp_max_dist=0.30, interp_max_gap=8.0, interp_max_detour=1.8, max_hold=2.0, pre_hold=1.0, ability_jump_run_pad=True` + Yoru/Omen/Chamber jump 上書き）：
  **Track TP=917, SW=55, FN=164, FP=84 | CL-R=80.72% | CL-P=86.84% | Pos-R=85.56% | Pos-P=92.05%**。

## 3. 最終評価結果（改善前後比較：`eval_baseline.json` vs `eval_stage1_final.json`）

評価条件：`run_stage1_eval.py --gt confirmed_gt_dev_full130.json --confirmed-only`（dev 130f / 1,136 配置）。

### 3.1 dev130 KPI（Raw / Track、Wilson 95%CI）

| レベル | 指標 | 改善前（段階0基準） | 改善後（段階1） | 差分 |
|---|---|---:|---:|---:|
| **Track** | TP / SW / FN / FP (`n_pred`) | 904 / 45 / 187 / 161 (`1110`) | **917 / 55 / 164 / 84 (`1056`)** | TP +13, SW +10, FN -23, FP -77 |
| **Track** | **CL-Recall** (Wilson 95%CI) | 79.58% [77.14–81.82] (±2.34pt) | **80.72%** [78.33–82.91] (±2.29pt) | **+1.14pt**（注：95%CI 重複内） |
| **Track** | **CL-Precision** (Wilson 95%CI) | 81.44% [79.05–83.62] (±2.29pt) | **86.84%** [84.66–88.74] (±2.04pt) | **+5.40pt**（CI 非重複で有意改善） |
| **Track** | Pos-Recall / Pos-Precision | 83.54% / 85.50% | **85.56% / 92.05%** | **+2.02pt / +6.55pt** |
| **Raw** | TP / SW / FN / FP (`n_pred`) | 750 / 59 / 327 / 78 (`887`) | **786 / 61 / 289 / 74 (`921`)** | TP +36, SW +2, FN -38, FP -4 |
| **Raw** | **CL-Recall** (Wilson 95%CI) | 66.02% [63.22–68.72] (±2.75pt) | **69.19%** [66.44–71.81] (±2.68pt) | **+3.17pt** |
| **Raw** | **CL-Precision** (Wilson 95%CI) | 84.55% [82.03–86.78] (±2.38pt) | **85.34%** [82.91–87.48] (±2.28pt) | **+0.79pt** |
| **Raw** | Pos-Recall / Pos-Precision | 71.21% / 91.21% | **74.56% / 91.97%** | **+3.35pt / +0.76pt** |

- Track CL-Recall の `+1.14pt`（79.58% → 80.72%）は Wilson 95%CI（`±2.3pt`）の範囲内であるが、Track CL-Precision の `+5.40pt`（81.44% → 86.84%）および Pos-Precision `+6.55pt`（85.50% → 92.05%）は CI を大きく超えて改善した。

### 3.2 dev130 7分類 FN/FP 内訳

| 分類 | Raw FN 前→後 | Raw FP 前→後 | Track FN 前→後 | Track FP 前→後 |
|---|---:|---:|---:|---:|
| ① 候補なし | 84 (21.76%) → 74 (21.14%) | 33 (24.09%) → 31 (22.96%) | 20 (8.62%) → 24 (10.96%) | 22 (10.68%) → 19 (13.67%) |
| ② 閾値未満 | 196 (50.78%) → 167 (47.71%) | 15 (10.95%) → 13 (9.63%) | 53 (22.84%) → 81 (36.99%) | 6 (2.91%) → 7 (5.04%) |
| ③ NMS落ち | 29 (7.51%) → 28 (8.00%) | 13 (9.49%) → 16 (11.85%) | 6 (2.59%) → 12 (5.48%) | 8 (3.88%) → 11 (7.91%) |
| ④ 静止模様除外 | 4 (1.04%) → 4 (1.14%) | 17 (12.41%) → 14 (10.37%) | 0 (0.00%) → 2 (0.91%) | 6 (2.91%) → 10 (7.19%) |
| ⑤ 追跡ゲート／prior | 0 → 0 | 0 → 0 | 15 (6.47%) → 11 (5.02%) | 0 → 0 |
| ⑥ ID取り違え | 73 (18.91%) → 77 (22.00%) | 59 (43.07%) → 61 (45.19%) | 41 (17.67%) → 56 (25.57%) | 42 (20.39%) → 46 (33.09%) |
| ⑦ 補間・後埋め位置ずれ | 0 → 0 | 0 → 0 | 97 (41.81%) → **33 (15.07%)** | 122 (59.22%) → **46 (33.09%)** |
| **合計** | **386 → 350** | **137 → 135** | **232 → 219** | **206 → 139** |

- 追跡側要因（⑤+⑥+⑦）の Track FN 占有率：`153/232 (65.95%) → 100/219 (45.66%)`（-20.29pt）。残る Track FN の最大要因は検出側①+②（`105/219 = 47.95%`）と⑥ID取り違え（`56/219 = 25.57%`）である。

### 3.3 Track Precision 損失の kind 別内訳（tol=1.0D / tol=1.5D）

| kind | 改善前 (1.0D: 件数 / TP / SW / Ghost) | 改善後 (1.0D: 件数 / TP / SW / Ghost) | 改善後 Ghost率 (1.0D / 1.5D) |
|---|---:|---:|---:|
| `det` | 816 / 732 / 41 / 43 | 862 / 769 / 46 / 47 | 5.45% / 4.41% |
| `interp:backfill` | 54 / 1 / 0 / **53** | **0 / 0 / 0 / 0** | **0.00%**（完全撤廃） |
| `interp:hold` | 59 / 36 / 0 / 23 | 49 / 28 / 4 / 17 | 34.69% / 20.41% |
| `interp:interp_between` | 180 / 134 / 4 / 42 | 143 / 118 / 5 / 20 | 13.99% / 9.09% |
| `tp` | 1 / 1 / 0 / 0 | 2 / 2 / 0 / 0 | 0.00% / 0.00% |
| **合計（Pos / CL 損失pt）** | 1110 / 904 / 45 / 161 (14.50pt / 18.56pt) | **1056 / 917 / 55 / 84 (7.95pt / 13.16pt)** | 1.5D: Pos 5.78pt / CL 10.61pt |

- `unknown_reasons` 出力件数（dev/25R集計）：`ungrounded_start: 231`, `hold_exceeded: 185`, `long_gap: 77`, `wall_blocked: 69`, `high_displacement: 1`。

### 3.4 従来3点セット（25R, `denom=7433`）および H43（確定 43f / 320 配置）

| 指標 | 改善前 | 改善後 | 差分・判定 |
|---|---:|---:|---|
| 25R `det_pct` / `any_pct` | 77.92% / 96.69% | **80.26% / 92.00%** | `det` **+2.34pt**（`any` 減は根拠なき backfill・長期補間停止による期待どおりの低下） |
| 25R `whole` / `miss_start` / `miss_mid` / `miss_end` | 0 / 0 / 101 / 145 | 32 / 231 / 187 / 145 | 不明出力化（231件は `ungrounded_start`、+86件 `miss_mid` は `long_gap`/`wall_blocked`/`hold_exceeded`、`whole` 32件は `no_valid_chain` 等で開始〜終了まで不成立、`miss_end` 145は既存定義と合致し不変） |
| 25R `vis_0.5` (det / any) | 83.79% / 98.68% | **85.96% / 96.26%** | `vis_0.5_det` **+2.17pt** |
| 25R `vis_1.0` (det / any) | 86.05% / 98.79% | **87.90% / 96.94%** | `vis_1.0_det` **+1.85pt** |
| **H43 Raw** (320配置) | TP=254, SW=1, FN=65, FP=12 (CL-R 79.38%, CL-P 95.13%) | **TP=254, SW=1, FN=65, FP=12 (CL-R 79.38%, CL-P 95.13%)** | **劣化なし（完全一致）** |
| **H43 Trk5f** (42配置) | TP=35, SW=0, FN=7, FP=5 (CL-R 83.33%, CL-P 87.50%) | **TP=35, SW=0, FN=7, FP=0 (CL-R 83.33%, CL-P 100.00%)** | **FP 5→0（CL-P +12.50pt）** |

## 4. 10件テスト前後比較表と画像

画像保存先: `C:\Users\Aokki\accuracy_stage1_work\ten_frames\`（各フレーム `GT | Before | After` 3面PNG および一覧画像 `ten_frames_grid.png`）。

| frame_id | GT | Before (TP/SW/FN/FP) | After (TP/SW/FN/FP) | 差分 (dTP/dSW/dFN/dFP) | 出力PNG / 主な変化・`unknown_reasons` |
|---|---:|---:|---:|---:|---|
| `haven_r05_t00` | 10 | 5 / 0 / 5 / 5 | 6 / 2 / 2 / 0 | +1 / +2 / -3 / -5 | `haven_r05_t00.png`（backfill Ghost 5→0、`1:Sova`/`1:Chamber`→`ungrounded_start`） |
| `haven_r05_t02` | 10 | 8 / 0 / 2 / 2 | 8 / 0 / 2 / 1 | 0 / 0 / 0 / -1 | `haven_r05_t02.png`（backfill Ghost 1→0、`2:Sova`→`wall_blocked`） |
| `haven_r05_t12` | 10 | 10 / 0 / 0 / 0 | 10 / 0 / 0 / 0 | 0 / 0 / 0 / 0 | `haven_r05_t12.png`（10/10 完全一致維持） |
| `sunset_r01_t18` | 9 | 4 / 2 / 3 / 4 | 5 / 2 / 2 / 3 | +1 / 0 / -1 / -1 | `sunset_r01_t18.png`（TP +1, FN -1, FP -1） |
| `split_r02_t12` | 8 | 0 / 5 / 3 / 4 | 0 / 5 / 3 / 4 | 0 / 0 / 0 / 0 | `split_r02_t12.png`（`1:Raze`→`hold_exceeded`、密集クラスタ5件ID入替残存） |
| `split_r15_t10` | 10 | 7 / 0 / 3 / 2 | 6 / 1 / 3 / 1 | -1 / +1 / 0 / -1 | `split_r15_t10.png`（`2:Neon`→`hold_exceeded`, `2:Omen`→`wall_blocked`） |
| `split_r15_t13` | 10 | 7 / 0 / 3 / 1 | 6 / 1 / 3 / 2 | -1 / +1 / 0 / +1 | `split_r15_t13.png`（`2:Neon`→`hold_exceeded`） |
| `lotus_r14_t04` | 7 | 4 / 1 / 2 / 5 | 4 / 1 / 2 / 4 | 0 / 0 / 0 / -1 | `lotus_r14_t04.png`（backfill Ghost 1→0、`1:Neon`→`ungrounded_start`） |
| `lotus_r08_t10` | 7 | 6 / 0 / 1 / 3 | 7 / 0 / 0 / 2 | +1 / 0 / -1 / -1 | `lotus_r08_t10.png`（TP 6→7, FN 1→0, FP 3→2） |
| `haven_r14_t31` | 10 | 9 / 0 / 1 / 1 | 6 / 1 / 3 / 1 | -3 / +1 / +2 / 0 | `haven_r14_t31.png`（`2:Neon`/`1:Viper` が `max_hold=2.0` により `hold_exceeded`） |
| **10件合計** | **91** | **60 / 8 / 23 / 27** | **58 / 13 / 20 / 18** | **-2 / +5 / -3 / -9** | 一覧: `ten_frames_grid.png` / 集計: `ten_frames_results.json` |

## 5. レビュー結果

- **1周目（Claude Sonnet）**: 判定「直してからマージ」。指摘 3 件（`test_mpass2_guards_in_agent_match`＋`prior_*`テスト強化、指示書本文保持、完了条件3の正直化・SW増とCI/選定バイアス注記）および「できれば直すこと」3 件（`_is_sharp_turn` 抽出、`unknown_reasons` 救済時クリア＋`present` set 化、`_build_temporal_params` 共通化）をすべて修正・反映（対象テスト 211 passed）。
- **2周目（Claude Sonnet）**: 判定 **「マージしてよい」**（必ず直すこと: なし）。「できれば直すこと」の `test_default_yaml_*` での `jump_rules` 規則単位マージ検証・`test_rescue_missing_clears_stale_unknown_reasons` の `finalize` 空返却検証・25R `whole`/`miss_mid`/`miss_end` 補足および §7 の 25R カバー率残件追記を反映済み（周回数 **2/3**）。

## 6. 完了条件チェック

| 完了条件 | 判定 | 根拠 |
|---|---|---|
| 1. backfill停止／不明出力・backfill Ghost ほぼ0 | **OK** | `backfill_start: false`、dev130 `interp:backfill` Ghost `53/54 → 0/0`、`ungrounded_start` 記録 |
| 2. 補間不確実性ゲート・`interp_kind` 維持 | **OK** | `drop_unfixable_interp`, `interp_max_gap/dist/detour`, `max_hold/pre_hold` 実装・測定、`interp:hold` Ghost `23→17`, `interp:interp_between` Ghost `42→20` |
| 3. ID割当拘束・能力考慮跳躍ゲート | **一部NG（部分達成）** | `mpass2_min_score/reject_worse`（Track CL-P +0.66pt）と `ability_jump_run_pad`＋jump上書き（CL-R +0.27pt, CL-P +0.20pt）は改善したが、ロスター拘束（`roster_resolve`）は悪化のため不採用となり、最終 Track ⑥ID取り違え（FN `41→56`, FP `42→46`）・SW（dev130 `45→55`、10件 `8→13`）は増加した |
| 4. 検出側の候補救済（測定つき・FP悪化なし） | **OK** | `5_combB` で Raw CL-R 66.02%→69.19%, CL-P 84.55%→85.34%、Track も TP +4・FP -12 |
| 5. dev130 GT で CL-R・CL-P 同時改善（Precision犠牲なし） | **OK** | Track CL-R `79.58%→80.72%` (+1.14pt、Wilson 95%CI重複内), CL-P `81.44%→86.84%` (+5.40pt、CI非重複) |
| 6. 報告数値・H43 劣化なし・test_sealed 封印 | **OK** | 全指標算出済み。H43 Raw 不変・Trk5f CL-P `87.50%→100.00%`。`test_sealed` GT は一切未使用 |
| 7. 対象テスト全件 pass | **OK** | 対象19ファイル **211 passed, 0 failed** |
| 8. 10件テスト比較表・画像作成 | **OK** | `ten_frames/` に10画像 + `ten_frames_grid.png` + JSON 生成 |
| 9. 別モデルレビュー（最大3周） | **OK（2/3周目）** | Claude Sonnet（`claude -p --model sonnet`）1周目「直してからマージ」→修正→2周目「**マージしてよい**」（必ず直すことなし） |
| 10. 表示ポリシー不変・制約遵守 | **OK** | `board_img.py` 無変更・テスト検証済み、秘密情報・対象外変更なし |

## 7. 青木に判断してほしい残件

1. **ID取り違え（SW）増加への方針（dev130 `45→55`、10件テスト `8→13`）**: Track CL-Precision（`81.44%→86.84%`）と Pos-Precision（`85.50%→92.05%`）は大きく改善した一方、`5_combB` の候補救済＋`drop_unfixable` 等で ⑥ID取り違え・SW は増えた（特に `split_r02_t12` のような密集重なりや `haven_r05_t00`）。段階1の目標（CL-R/CL-P 同時改善）は満たした上で、SW 解消を段階2（YOLO 等）に送るか、追加の ID 抑止を入れるか判断を仰ぎたい。
2. **本番 `agent_temporal.enabled` の既定値**: 本タスクでは既定 `enabled: false` を維持し、評価ハーネス（`force_temporal=True`）相当で `5_combB` の効果（Raw CL-R +3.17pt, Track TP +4 / FP -12）を確認した。2周目照合による実行時間増加（約1.5〜2倍）を許容して本番でも `enabled: true` にするか判断を仰ぎたい。
3. **`max_hold: 2.0` および 25R カバー率（`any_pct` / `whole`）のトレードオフ**: dev130 全体では Precision を上げる（86.67%→86.84%）一方、`haven_r14_t31`（ラウンド末）のように直前検出から 3 秒経った正解点を `hold_exceeded` とするケースや、25R の `any_pct` 低下（96.69%→92.00%、`whole` 0→32、`vis_1.0_any` 98.79%→96.94%）が見られる（`det` 自体は 77.92%→80.26% と改善）。根拠なき合成点の排除を優先した現在の設定を維持するか、`max_hold=3.0` や `rescue_missing` 条件緩和を検討するか判断を仰ぎたい。
4. **段階2（YOLO PoC）への移行判断**: 段階1完了後の dev130 Track FN 219 件の内訳は、検出側 ①+② が **47.95%（105件）**、⑥ID取り違えが **25.57%（56件）** に移った。テンプレート照合の限界域（密集重なり・低スコア検出）を段階2の YOLO 検出器で解消する Go/No-Go 判断を仰ぎたい。
5. **`PROMPT.md` / `README.md` の同期**: 本ブランチでは指示書と評価に集中し `PROMPT.md` / `README.md` は未更新（段階2判定と合わせて青木承認後に反映予定）。

---

## 8. 5秒格子確認とマージ前仕上げ（2026-12-06 追記）

マージ前確認事項（Opus・Neon 指摘の 5 秒格子確認、全テスト照合、文書同期）を実施した。再現スクリプト・全生結果は `C:\Users\Aokki\accuracy_stage1_work\eval_grid5s.py` / `eval_grid5s_results.json` に保存（`test_sealed` は一切未使用）。

### 8.1 5秒格子での前後比較（dev130 確定 GT・1,136 配置）

本番追跡と同じ 5 秒間隔（`every=5.0`、`start = phase` で全 5 位相 `phase=0..4` を独立実行・統合した全 130f / 1,136 配置）で、現行（`interp_max_gap=8.0`）、候補A（`12.0`）、候補B（`effective = max(interp_max_gap, 2*every + 2.0)`、`every=5` で `12.0`）を比較した（参考として段階0基準の 5 秒格子実測も併記）。

#### (a) 5秒格子・5相統合（130f / 1,136 配置、`stage1_final` 検出、25R 5s 従来指標は全5相合算 `denom=7,433`）

| 指標 | 参考: 段階0基準 (`5s`) | **現行 (`interp_max_gap=8.0`)** | 候補A (`interp_max_gap=12.0`) | 候補B (`max(8.0, 2*every+2.0)`) |
|---|---:|---:|---:|---:|
| 実効 `interp_max_gap` (`every=5.0`) | 12.0s (`backfill=true`) | **8.0s** | 12.0s | 12.0s |
| **TP / SW / FN / FP** (`n_pred`) | 738 / 50 / 348 / 148 (`936`) | **765 / 51 / 320 / 60 (`876`)** | 771 / 49 / 316 / 66 (`886`) | 771 / 49 / 316 / 66 (`886`) |
| **Track CL-Recall** (Wilson 95%CI) | 64.96% [62.14–67.68] | **67.34% [64.56–70.01]** | 67.87% [65.10–70.52] | 67.87% [65.10–70.52] |
| **Track CL-Precision** (Wilson 95%CI) | 78.85% [76.11–81.34] | **87.33% [84.96–89.37]** | 87.02% [84.65–89.07] | 87.02% [84.65–89.07] |
| **Pos-Recall / Pos-Precision** | 69.37% / 84.19% | **71.83% / 93.15%** | 72.18% / 92.55% | 72.18% / 92.55% |
| **⑦補間・後埋め FN / FP** | 71/398 (17.84%) / 92/198 (46.46%) | **0/371 (0.00%) / 0/111 (0.00%)** | 3/365 (0.82%) / 4/115 (3.48%) | 3/365 (0.82%) / 4/115 (3.48%) |
| **補間点 Ghost率 (`1.0D` / `1.5D`)** | 85.85% (`91/106`) / 83.02% (`88/106`) | **0.00% (`0/0`) / 0.00% (`0/0`)** | 40.00% (`4/10`) / 20.00% (`2/10`) | 40.00% (`4/10`) / 20.00% (`2/10`) |
| 25R 5s `det_pct` / `any_pct` | — | **80.68% / 80.69%** | 80.68% / 81.69% | 80.68% / 81.69% |
| 25R 5s `whole` / `start` / `mid` / `end` | — | **157 / 516 / 373 / 389** | 157 / 516 / 299 / 389 | 157 / 516 / 299 / 389 |
| 25R 5s `vis_0.5` (`det` / `any`) | — | **86.23% / 86.24%** | 86.23% / 87.14% | 86.23% / 87.14% |
| 25R 5s `vis_1.0` (`det` / `any`) | — | **88.08% / 88.09%** | 88.08% / 88.73% | 88.08% / 88.73% |

#### (b) 補足スライス（Phase-0 単独 `t%5==0` および 本番相当 `agent_temporal=OFF` (`1_mp2`)）

| スライス | 現行 (`8.0s`) | 候補A / B (`12.0s`) | 差分・補間内訳 |
|---|---|---|---|
| **Phase-0 単独**（`t%5==0`, 28f / 252配置, `stage1_final`） | TP=161 SW=13 FN=78 FP=15 (`CL-R 63.89% / CL-P 85.19%`), ⑦ FN/FP=0/0, 25R `det 79.59%/any 79.59%`, `vis1.0 86.72%/86.72%` | TP=162 SW=13 FN=77 FP=16 (`CL-R 64.29% / CL-P 84.82%`), ⑦ FN/FP=0/1, Ghost `50.00% (1/2)`, 25R `det 79.59%/any 80.52%`, `vis1.0 86.72%/87.43%` | CL-R +0.40pt / **CL-P -0.37pt** |
| **本番相当 `agent_temporal=OFF`**（`1_mp2` 5相統合 130f） | TP=724 SW=49 FN=363 FP=52 (`CL-R 63.73% / CL-P 87.76%`, Pos-P 93.70%) | TP=731 SW=49 FN=356 FP=56 (`CL-R 64.35% / CL-P 87.44%`, Pos-P 93.30%), Ghost `36.36% (4/11)` | CL-R +0.62pt / **CL-P -0.32pt** |

- 候補A/B で 5 秒格子に追加される `interp_between` 10 点（5相統合）は **TP 6 / Ghost 4（`1.0D` Ghost 率 40.00%、`1.5D` でも 20.00%）** であり、うち 2 点は `2.52D`（`haven_r05_t17` T1:Neon）・`2.68D`（`haven_r05_t09` T2:Sova）の大幅位置ずれであった。

#### 採用候補と根拠
- **採用**: **現行（`interp_max_gap=8.0` 維持）**。候補A（`12.0`）および候補B（格子連動ガード）は**不採用**。
- **根拠**:
  1. 候補A/B は 5 秒格子で CL-Recall を `+0.53pt`（TP +6）上げる一方、**Track CL-Precision を `-0.31pt`（87.33% → 87.02%）、Pos-Precision を `-0.60pt`（93.15% → 92.55%）低下**させ、FP を `60 → 66 (+6)`・⑦ FN/FP を `0/0 → 3/4` に悪化させる（Ghost率 40.00%）。この傾向は Phase-0 単独（CL-P `-0.37pt`）・本番相当 `agent_temporal=OFF`（CL-P `-0.32pt`）でも一貫している。
  2. 指示書・本タスクの採用基準「**Precision を落として Recall だけ上げる変更は採用しない**」に照らし、Precision を損なう `12.0s` 化は採らない。
  3. 5 秒格子でも現行（`8.0s`）は段階0基準（`backfill=true, max_gap=12.0`）に対して **CL-R +2.38pt（64.96% → 67.34%）、CL-P +8.48pt（78.85% → 87.33%、CI非重複）、⑦ FN/FP 71/92 → 0/0** と大幅改善している。25R の既定表示対象 `det` も不変（`80.68%`）である。
  4. 以上よりコード・`config/default.yaml` の追加変更は行わない。

### 8.2 1秒格子の再測定結果（劣化有無）

| 指標 | **現行 (`interp_max_gap=8.0`)** | 候補A (`12.0`) | 候補B (`max(8.0, 2*1+2.0)=8.0`) |
|---|---:|---:|---:|
| TP / SW / FN / FP (`n_pred`) | **917 / 55 / 164 / 84 (`1056`)** | 918 / 54 / 164 / 85 (`1057`) | 917 / 55 / 164 / 84 (`1056`) |
| Track CL-Recall (Wilson 95%CI) | **80.72%** [78.33–82.91] | 80.81% [78.42–82.99] | 80.72% [78.33–82.91] |
| Track CL-Precision (Wilson 95%CI) | **86.84%** [84.66–88.74] | 86.85% [84.68–88.75] | 86.84% [84.66–88.74] |
| Pos-Recall / Pos-Precision | **85.56% / 92.05%** | 85.56% / 91.96% | 85.56% / 92.05% |
| 補間点 Ghost率 (`1.0D` / `1.5D`) | **19.27%** (`37/192`) / **11.98%** (`23/192`) | 19.69% (`38/193`) / 11.92% (`23/193`) | 19.27% (`37/192`) / 11.98% (`23/192`) |
| 25R 1s `det_pct` / `any_pct` | **80.26% / 92.00%** (`whole=32`) | 80.26% / 92.26% (`whole=32`) | 80.26% / 92.00% (`whole=32`) |

- 現行 `interp_max_gap=8.0` 維持（および参考の候補B）で既存 1 秒格子結果（CL-R **80.72%** / CL-P **86.84%**）が完全維持され、**劣化なし**。

### 8.3 全テスト結果（pass 数と既知失敗との照合）

- **対象テスト（19ファイル）**: **211 passed, 0 failed**（`test_accuracy_stage1.py` 10件 + `test_track_fix4.py` 等すべて通過）。
- **全テスト (`python -m pytest -q --tb=line`)**: **`634 passed, 16 failed, 1 skipped`（387.81s）**。
  - ベースライン（`stage0` `34f8086`: `624 passed, 16 failed, 1 skipped`）と比較して **pass 数 +10 件（`test_accuracy_stage1.py` 10 件分）、新規失敗 0 件、失敗 16 件の集合は完全一致**。
  - **失敗 16 件の内訳切り分け**:
    1. **既知の Windows 環境依存 5 件**:
       - `tests/test_e2e_video.py::test_analyze_video_on_real_hud`（実動画/Drive 前提の `check_drive` `SystemExit`）
       - `tests/test_layout.py::test_riot_scores_not_mixed_with_seed`（`assert 2 >= 3`）
       - `tests/test_light_import.py::test_upsert_only_runs_with_workflow_packages_only`（Windows Python `zoneinfo` / `importlib.resources` 起因）
       - `tests/test_warehouse_drive.py::test_drive_db_is_written_back_atomically`（`/content/drive` 判定非該当による `_SyncedConnection` アサーション不一致）
       - `tests/test_warehouse_drive.py::test_broken_db_is_moved_aside_and_rebuilt`（Windows ファイルロック `PermissionError: [WinError 32]`）
    2. **既存環境フォルダ `C:\content\drive` 残存による `vreplay/config.py:check_drive` (`SystemExit`) 起因 11 件**:
       - `tests/test_batch.py` ×2（`test_batch_processes_once_then_skips`, `test_batch_removes_all_video_parts`）
       - `tests/test_outputs.py` ×4（`test_pipeline_no_video`, `test_pipeline_upsert_only`, `test_pipeline_parallel_maps_over_several_days`, `test_failed_map_is_retried_without_force`）
       - `tests/test_tier1.py` ×1（`test_batch_ids_and_dry_run`）
       - `tests/test_video_cache.py` ×4（`test_resolve_cookies`, `test_fetch_saves_to_cache`, `test_low_resolution_retries_other_method`, `test_low_resolution_fails_map`）
       - （注：`C:\content` は 2026-12-04 作成の既存環境ディレクトリであり `stage0` 時点と同一条件。段階1の変更起因の失敗は 0 件）

### 8.4 文書同期の変更箇所

- `PROMPT.md`: 「マップのメタ・じゃんけん・追跡・スクリム（v2）」の追跡節に、`backfill_start: false` 既定変更、`pre_hold: 1.0` / `ungrounded_start`、補間不確実性ゲート（`drop_unfixable_interp: true`、`interp_max_gap: 8.0`、`interp_max_dist: 0.30`、`interp_max_detour: 1.8`、`max_hold: 2.0`）、`rt["tracks_unknown_reasons"]`、空間支持付き孤立判定（`lone_spatial_gap/dist`）、`ability_jump_run_pad` + `tactics.jump` 上書き、`mpass2_*`、および `agent_temporal.enabled: false` 維持を反映（§7.5 の未更新残件を解消）。
- `README.md`: 「ミニマップの追跡（位置と動き）」に、`backfill_start` 既定 `false` 変更および不確実補間区間・長期保持の不明出力化を反映。
- `docs/BACKLOG.md`: `P2` テーブル先頭に `accuracy-stage1-r1` 行（状態：`マージ待ち`）を追記。
- `docs/tasks/accuracy-stage1-r1.md`: 本 §8（5秒格子確認・1秒格子再測定・全テスト照合・文書同期・仕上げ報告）を追記。

### 8.5 ブランチ先端コミットとレビュー要否

- **ブランチ / コミット**: `task/accuracy-stage1-r1`（親コミット `9c06e55` の上に本ドキュメント同期コミットを追加。push・PR・マージは未実施）。
- **追加レビュー要否**: **不要（窓口判断でマージ進行可）** — `9c06e55` 時点で Claude Sonnet レビュー 2/3「マージしてよい」を取得済みであり、本仕上げではコードおよび `config/default.yaml` を一切変更せず、5秒格子検証レポートの追記と仕様同期文書（`PROMPT.md` / `README.md` / `docs/BACKLOG.md` / 本指示書）のみを更新しているため。
