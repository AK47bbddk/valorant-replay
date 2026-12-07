# accuracy-enable-check: test_sealed有効化判定と見間違え対策

Argon相談: 不可（Muse許可なし）

## 背景
青木が2026-12-07に `test_sealed` のGT確定を完了した（提出ファイル `gt_confirmed_test.json`、79フレーム・756配置、全件人間確定。80フレーム中1件が含まれていないので、欠けたフレームを特定して報告すること）。
`main` 先端 `72ba295`（段階3aマージ済み、既定OFF: `yolo_enabled` / `keep_unidentified` / `roster_snap`）。
dev確定130での現在地: 5秒格子CL-R 81.16% / CL-P 91.38%（段階1は 67.34% / 87.33%）。

青木の目視メモ（確定作業中）:
- ハーバーやオーメンがチェンバーのTP（テレポート先アンカー）に反応している。ずっと固定の場所にいるので、そこでチェックできるのではないか。
- 固まっているところ（密集・重なり）での検知は人間の目でも見えない時があるので、そこは許容。
- 見間違えの組み合わせを直してほしい: フェイド↔チェンバー、フェイド↔ネオン、フェイド↔ヨル、ソバ↔チェンバー、アストラ↔ヨル。

## やること

### A. 有効化判定（既存JSONで確定する）
1. 既存の `partA_sealed_eval.json` / `partA_timing.json` から、段階1構成（現行本番既定）と段階3a構成（`yolo_enabled` + `keep_unidentified` + `roster_snap` 有効）の5秒格子CL-R/CL-P、`whole`、処理時間を読み取る。1秒格子も参考で出す。
2. 事前登録基準で判定する: 5秒格子CL-Rが段階1比+5pt以上、CL-P低下0.5pt以内、`whole`悪化なし、1マップ10分以内。通過なら「有効化可」、未達なら理由を数字で示す。基準の後付け緩和はしない。
3. 既定値の変更自体はしない（有効化の実行は青木の承認後）。欠けた1フレームを特定して報告する。

### B. 見間違え対策（dev確定130で測定、test_sealedは使わない）
1. 既存の `partB1_pair_analysis.json` を引き継ぎ、指定5ペア（Fade-Chamber、Fade-Neon、Fade-Yoru、Sova-Chamber、Astra-Yoru）のSW/FP件数、顔照合スコアの分布と混同の原因を確定する。
2. 既存の `partB2_tp_anchor.json` を引き継ぎ、チェンバーTPアンカーへの反応（固定位置に繰り返し出る誤検知）の実態を確定する。静止模様除外・設置物除外の既存ガードで落とせるか測り、落とす場合は本物の検出を落とさないことをあわせて測る。
3. 対策候補（ペア特化の照合補正、スコア差の要求、時系列投票など）を測定つきで試し、軌跡3点セット（カバー率＋可視カバー率＋Precisionサンプル実測）で採用可否を判定する。段階3b（アイコン分類器）が並行進行中なので、分類器で解ける見込みのものは無理に直さず、その旨を記録する。

## 制約
- 本番既定は変えない。新規対策も既定OFFのフラグで入れる。
- GT自体は書き換えない。`test_sealed` はAの判定以外に使わない。
- ブランチは既存の `task/accuracy-enable-check`（`main` `72ba295`）で作業する。マージ・push・PR化はしない。
- `valorant-replay-v5` ツリーと未コミットファイル（`deck.py` 等）および段階3bのworktreeに触らない。
- 長時間の単一プロセスを無言で回さない。各評価は15分以内を目安に分割する。
- 秘密情報を受け取らない・書かない・保存しない。

---

# 完了レポート（accuracy-enable-check）

- **タスクID / ブランチ**: `accuracy-enable-check` / `task/accuracy-enable-check`（`main` `72ba295` ベース）
- **Part A 判定結論**: **有効化可** — 事前登録 4 基準（5秒格子 CL-R `+5pt` 以上・CL-P 低下 `0.5pt` 以内・`whole` 悪化なし・1マップ10分以内）を本番相当系列（`prod_temporal_off`：`+11.25pt` / `+1.28pt` / `whole 61→56` / 4T `4分34.5秒`・2T `8分07.8秒`）および `dev130` 比較条件系列（`dev130_parity_temporal_on`：`+8.06pt` / `+1.12pt` / `whole 63→56`）の**双方で全項目達成**した。本番既定（`yolo_enabled: false` / `keep_unidentified: false` / `soft_rim_color: false` / `roster_snap: false` / `spike_guard: false`）は制約どおり変更せず据え置き、有効化実行は青木の承認待ち。
- **欠けた 1 フレームの特定**: **`ascent_r02_t30`**（`map="ascent"`, `round=2`, `t=30`, `match_id="754742"`, `draft_players=9`, `alive_cnt={1:5, 2:3}`）。下書き（80f）に存在し確定版（79f / 756配置）から脱落している 1 フレーム。
- **Part B 対策採否結論**: Part B.2（TP アンカー・固定位置誤検知ガード）および Part B.3（5 ペア見間違え対策）の対策候補を `dev130`（1s/5s）・`H43`・`25R`・36 件の本物静止 GT で測定した結果、軌跡 3 点セット全項目を満たし 5 秒格子実運用でも効果を持つ対策は無かったため、**新規コード変更はすべて不採用**とし、コード・`config/default.yaml`（既定 OFF）は無変更で維持した。指定 5 ペアの 66.7%（5s: `12/18`、1s: `14/19`）は CCOEFF 顔スコアの逆転（`ccoeff_score_inverted_3b_icon`）に起因し、TP アンカー誤検知も顔類似度・パッチ変動だけでは本物静止選手と分離しきれないため、双方を **段階 3b（アイコン分類器）および YOLO `ability_other`（TP アンカー学習データ拡充）の主解決領域** として明記した。
- **変更・追加ファイル（本リポジトリ内）**:
  - `docs/tasks/accuracy-enable-check.md`（本指示書＋完了レポートのみ。他のリポジトリファイルは不採用判定に伴い変更なし）
- **制約・データ分離遵守**:
  - `test_sealed`（`partA_sealed_eval.json` / `partA_timing.json`）は Part A 判定に既存 JSON をそのまま引き継いで使用し、再実行および Part B の分析・チューニングには一切使用していない。
  - 本番既定フラグ（`yolo_enabled`, `keep_unidentified`, `soft_rim_color`, `roster_snap`, `spike_guard`）はすべて `false` のまま無変更。
  - `gt_confirmed_test.json`, `confirmed_gt_dev_full130.json`, `valorant-replay-v5`, `vr-accuracy-stage3b-1`, `vreplay/deck.py`, `tests/fixtures/`, `config/kb/` には一切触れていない。秘密情報の読取・記述・保存なし。マージ・push・PR 作成は未実施。
- **作業用成果物（`C:\Users\Aokki\accuracy_enable_check_work\`）**:
  - 既存引き継ぎ: `partA_sealed_eval.json`, `partA_timing.json`, `partB1_pair_analysis.json`, `partB2_tp_anchor.json`, `eval_partA_sealed.py`, `eval_partA_timing.py`, `analyze_partB1_pairs.py`, `analyze_partB2_tp_anchor.py`, `print_partA.py`, `print_partB1.py`, `print_partB2.py`
  - 本再開で追加した分析・検証スクリプト／結果: `diag_b2_fps_tps.py`, `eval_partB2_fast.py`, `partB2_fast_results.json`, `diag_b2_detail.py`, `eval_partB3_c_track.py`, `partB3_c_results.json`, `eval_partB3_ab_fast.py`, `partB3_ab_raw_results.json`, `eval_partB_candidates_check.py`, `partB_candidates_check.json`, `check_b2d_5s_realism.py`, `review_r1_out.txt`

---

## 1. Part A：`test_sealed` 有効化判定（既存 JSON で確定）

### 1.1 欠けた 1 フレームの特定

`partA_sealed_eval.json`（`gt_info`）により、`draft_gt_test.json`（80 フレーム）と `gt_confirmed_test.json`（`exported_at="2026-12-07T08:36:50.267Z"`, `confirmed_frames=79`, `total_placements=756`, `total_frames_header=80`）の差分 1 件を特定した：

| 項目 | 値 |
|---|---|
| `frame_id` | **`ascent_r02_t30`** |
| `map` / `round` / `t` | `ascent` / `2` / `30` |
| `match_id` | `754742` |
| `alive_cnt` / `draft_players` | `{1: 5, 2: 3}` / `9`（`draft_uncertain_or_hidden=0`） |
| `ascent_r02` 確認済み時刻 | `[8, 11, 12, 13, 25, 27, 28, 29, 31]`（下書き `[8, 11, 12, 13, 25, 27, 28, 29, 30, 31]`） |
| 対象ラウンド一覧（9 ラウンド） | `ascent` r2/r5/r8/r14/r19、`summit` r2/r5/r8/r14 |
| `sheet_path` | `C:\Users\Aokki\accuracy_stage0_work\test_sealed\sheets_test\ascent_r02_t30.png` |

### 1.2 `test_sealed` 前後比較（段階 1 本番既定 vs 段階 3a 推奨プリセット）

既存 `partA_sealed_eval.json` には、現行本番（`agent_temporal.enabled=false`）と同条件の **`prod_temporal_off`** と、`dev130` 評価（`force_temporal=True`）と同条件の **`dev130_parity_temporal_on`** の 2 系列が記録されている（`test_sealed` 79f / 756 配置、25R カバレッジ `denom=2,795`〔`ascent`+`summit` 9R〕）。

| 系列 / 構成 | 5s 5相 TP/SW/FN/FP (`n_pred`) | 5s 5相 CL-R (95%CI) | 5s 5相 CL-P (95%CI) | 5s 5相 `whole` (det/vis1.0) | 5s Ph0 CL-R / CL-P | 1s Track *(参考)* CL-R / CL-P (`whole`) | Raw ID *(参考)* CL-R / CL-P (All-Pos R/P) |
|---|---|---|---|---:|---:|---:|---:|
| **`prod_temporal_off` / `stage1_default`** | 547/9/200/15 (571) | 72.35% [69.06–75.42] | 95.80% [93.82–97.16] | 61 (80.75% / 89.54%) | 69.59% / 97.54% | 87.96% / 96.24% (32) | 73.15% / 94.53% (74.34 / 96.07) |
| **`prod_temporal_off` / `stage3a_preset`** | **632/14/110/5** (651) | **83.60%** [80.79–86.07] | **97.08%** [95.49–98.12] | **56** (89.62% / 96.13%) | **78.95%** / 96.43% | **91.40%** / 95.57% (**0**) | **82.94% / 97.06%** (88.89 / 98.53) |
| *差分 (`prod_temporal_off`)* | TP +85, SW +5, FP -10 | **+11.25pt** | **+1.28pt** | **-5** (+8.87pt / +6.59pt) | +9.36pt / -1.11pt | **+3.44pt** / -0.67pt (**-32**) | +9.79pt / +2.53pt |
| **`dev130_parity_temporal_on` / `stage1_default`** | 574/10/172/15 (599) | 75.93% [72.75–78.84] | 95.83% [93.91–97.16] | 63 (83.61% / 91.18%) | 72.51% / 97.64% | 88.36% / 95.98% (32) | 77.51% / 94.52% (78.97 / 96.29) |
| **`dev130_parity_temporal_on` / `stage3a_preset`** | **635/15/106/5** (655) | **83.99%** [81.21–86.44] | **96.95%** [95.33–98.01] | **56** (89.98% / 96.27%) | **79.53%** / 95.77% | **92.33%** / 95.49% (**0**) | **84.92% / 96.25%** (86.77 / 98.13) |
| *差分 (`dev130_parity_temporal_on`)* | TP +61, SW +5, FP -10 | **+8.06pt** | **+1.12pt** | **-7** (+6.37pt / +5.09pt) | +7.02pt / -1.87pt | **+3.97pt** / -0.49pt (**-32**) | +7.41pt / +1.73pt |

- **マップ別内訳（5s 5相、`prod_temporal_off`）**:
  - `ascent`（39f / 371 配置）：`72.51% / 94.39%`（269/6/96/10）→ **`84.37% / 96.60%`**（313/8/50/3, `+11.86pt / +2.21pt`）
  - `summit`（40f / 385 配置）：`72.21% / 97.20%`（278/3/104/5）→ **`82.86% / 97.55%`**（319/6/60/2, `+10.65pt / +0.35pt`）
- **マップ別内訳（5s 5相、`dev130_parity_temporal_on`）**:
  - `ascent`：`74.39% / 94.20%`（276/6/89/11）→ **`84.37% / 96.31%`**（313/9/49/3）
  - `summit`：`77.40% / 97.39%`（298/4/83/4）→ **`83.64% / 97.58%`**（322/6/57/2）
- **検定・9R クラスタブートストラップ（`B=5000`）**:
  - `prod_temporal_off` 5s 5相 McNemar：`n10=4 / n01=89 (net +85)`, **`p_exact = 6.167e-22`**；9R ペアブートストラップ 95%CI `ΔCL-R [+8.38, +13.77]`、`ΔCL-P [-0.52, +3.52]`（1s Track：`n10=9 / n01=35 (+26), p_exact = 1.060e-4`）。
  - `dev130_parity_temporal_on` 5s 5相 McNemar：`n10=2 / n01=63 (net +61)`, **`p_exact = 1.163e-16`**；9R ペアブートストラップ 95%CI `ΔCL-R [+4.90, +11.14]`、`ΔCL-P [-0.86, +3.31]`（1s Track：`n10=6 / n01=36 (+30), p_exact = 2.829e-6`）。
- **スナップ件数（`stage3a_preset`）**:
  - `prod_temporal_off`：`1s` `snapped=72 / unid_rem=35`、`5s` `snapped=57 / unid_rem=50`
  - `dev130_parity_temporal_on`：`1s` `snapped=57 / unid_rem=34`、`5s` `snapped=42 / unid_rem=49`
- **処理時間比較（`partA_timing.json`、79f 非キャッシュ ONNX 実推論＋9R 追跡、Colab 1 マップ＝固有平均 `602.5` フレーム＋25R 5s 追跡換算）**:
  - `AG.match`（79f）：`stage1_default` 1T 平均 `1308.16 ms/f`・4T 実効 `442.90 ms/f`（`34.99s`）・2T 実効 `797.21 ms/f`（`62.98s`） vs `stage3a_preset` 1T 平均 `1333.94 ms/f`・4T 実効 `452.34 ms/f`（`35.74s`）・2T 実効 `806.44 ms/f`（`63.71s`）。
  - `TR.build`：5s 45回計 `5.669s`（`125.98 ms/r`）→ `3.462s`（`76.92 ms/r`）、1s 9回計 `3.371s` → `2.523s`。
  - **1 マップ合計換算（Colab）**：4T **`270.0s (4m30.0s) → 274.5s (4m34.5s)`**（`+4.5s`）、2T **`483.5s (8m03.5s) → 487.8s (8m07.8s)`**（`+4.3s`）。いずれも 1 マップ 10 分（`600s`）上限内。

### 1.3 事前登録基準への合否判定

| 事前登録基準 | 基準値 | `prod_temporal_off` (本番相当) | `dev130_parity_temporal_on` | 判定 |
|---|---|---:|---:|---|
| **5秒格子 CL-R 改善** | 段階 1 比 **+5.0pt 以上** | **+11.25pt** (`72.35% → 83.60%`) | **+8.06pt** (`75.93% → 83.99%`) | **PASS** ✅ |
| **5秒格子 CL-P 低下** | **0.50pt 以内** | **+1.28pt** (`95.80% → 97.08%`, 低下なし) | **+1.12pt** (`95.83% → 96.95%`, 低下なし) | **PASS** ✅ |
| **`whole` 悪化なし** | 段階 1 比悪化なし | `61 → 56` (`-5`, Ph0 `7→7`, 1s `32→0`) | `63 → 56` (`-7`, Ph0 `7→7`, 1s `32→0`) | **PASS** ✅ |
| **1 マップ処理時間** | **10 分（600s）以内** | 4T `274.5s` (4m34.5s) / 2T `487.8s` (8m07.8s) | *(同経路)* | **PASS** ✅ |
| **総合判定** | 全項目達成 | **有効化可** | **有効化可** | **有効化可** |

- **留意点の明記**: 5 秒格子では TP 大幅増（+85 件）かつ FP 減（15→5）である一方、SW（ID 取り違え）が `9→14 (+5)`、参考 1 秒格子では CL-R `+3.44pt` に対して CL-P が `96.24% → 95.57% (-0.67pt)`（SW `6→11`, FP `20→21`）と微減している。このため「有効化可」を確定した上で、Part B で見間違え・誤検知の低減可否を調査した（既定値変更は青木の承認後）。

---

## 2. Part B.1：指定 5 ペアの混同実態と原因確定（`dev130`）

`partB1_pair_analysis.json`（`dev130` 130f / 1,136 配置、段階 3a プリセット）より：

### 2.1 SW・FP 件数（5 秒格子・1 秒格子・Raw）

| 集計レベル | 全 SW | 対象 5 ペア SW 計 | `Fade-Neon` | `Chamber-Sova` | `Chamber-Fade` | `Astra-Yoru` | `Fade-Yoru` | `roster_snap` 由来 SW | 全 FP |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **5s 5相** | 44 | **18** (`40.9%`) | 8 (`N→F 4, F→N 4`) | 4 (`Sova→Cham 4`) | 3 (`C→F 2, F→C 1`) | 2 (`A→Y 1, Y→A 1`) | 1 (`F→Y 1`) | **0** | 43 (`Raze 9, Sova 9, Viper 7, Neon 5, Fade 5, Omen 4, Chamber 3, Yoru 1`) |
| **1s Track** | 49 | **19** (`38.8%`) | 9 (`F→N 5, N→F 4`) | 4 (`Sova→Cham 4`) | 2 (`C→F 2`) | 2 (`A→Y 1, Y→A 1`) | 2 (`F→Y 2`) | **0** | 61 (`Omen 13, Sova 13, Neon 11, Raze 8, Fade 6, Viper 5, Chamber 4, Kayo 1`) |
| **Raw ID** | 49 | **20** (`40.8%`) | 9 (`F→N 5, N→F 4`) | 4 (`Sova→Cham 4`) | 3 (`C→F 2, F→C 1`) | 2 (`A→Y 1, Y→A 1`) | 2 (`F→Y 2`) | **—** | 44 (`Sova 10, Raze 9, Viper 7, Fade 5, Omen 5, Neon 4, Chamber 3, Yoru 1`) |

*(注：`Fade-Neon` は 4 連続フレーム `lotus_r05_t27..t30` での相互入替が 7 件、他 1〜2 件が `split_r02_t12`。`Chamber-Sova` は全 4 件が `haven_r14_t06,t11,t14,t17` の `Sova→Chamber`。)*

### 2.2 スコア分布・テンプレート類似度・原因確定

| ペア | テンプレート類似度 (`haven/sunset`) | TP 正常時スコア差 `norm` (`n`, `min` / `p25` / `med`, `<0.10`) | 5s SW 時 `diff_norm` (予測−正解) | 原因内訳（5s 計 18 件） | 備考（GT 監査・死亡・重なり） |
|---|---:|---|---|---|---:|
| **`Fade-Neon`** | `0.326` / `0.268` | `n=102`: `-0.136` / `0.134` / `0.278` (`18`件 `<0.10`) | `0.043〜0.268` | `ccoeff_score_inverted_3b_icon`: **5** / `single_frame_flip`: **3** | 全 8 件が同チーム。`lotus_r05_t29` は GT 監査 `B49` |
| **`Chamber-Sova`** | `0.040` / `0.019` | `n=122`: `-0.061` / `0.099` / `0.177` (`31`件 `<0.10`) | `0.129〜0.290` | `ccoeff_score_inverted_3b_icon`: **4** | `Sova` `self_norm=+0.180` 底上げ後でも `clear` で `Chamber` 側が `0.684〜0.806` で逆転。`haven_r14_t17` は `B10` |
| **`Chamber-Fade`** | `0.150` / `0.153` | `n=80`: `0.132` / `0.276` / `0.339` (`0`件 `<0.10`) | `0.339〜0.420` | `single_frame_flip_temporal_recoverable`: **3** | `sunset_r01_t18` は `heavy_overlap`、`sunset_r07_t29,t31` は `B02`（GT 監査） |
| **`Astra-Yoru`** | `0.581` / `0.554` | `n=62`: `0.018` / `0.095` / `0.163` (`16`件 `<0.10`) | `0.186〜0.236` | `ccoeff_score_inverted_3b_icon`: **2** | `haven_r05_t17` 相互入替（`Yoru` 側は `smoke_or_wall`） |
| **`Fade-Yoru`** | `0.515` / `0.537` | `n=130`: `0.044` / `0.201` / `0.227` (`1`件 `<0.10`) | `0.180` (1s: `0.180, 0.247`) | `ccoeff_score_inverted_3b_icon`: **1** (1s: **2**) | `split_r05_t09` は `Fade` が `t=5.7s` 死亡済み（GT と死亡時刻にズレ）。`t18` は 1s 側 |

- **原因総括**:
  1. 対象 5 ペアの SW は **100% が同チーム内誤照合**（色縁違いではなく顔照合の取り違え）、**`roster_snap` 由来は 0 件**。
  2. **5s の `12/18`（1s の `14/19`）は `ccoeff_score_inverted_3b_icon`**：正解アイコンが `clear` に見えていても縮小・量子化・矢印/向きの重なり等により、CCOEFF（BGR/Gray とも）が相手候補へ **`+0.10〜+0.29` 高いスコア**を付けている。
  3. 残り 6 件（`Chamber-Fade 3`, `Fade-Neon 3`）は前後に正解候補が近接する単発/少数フレーム反転だが、`sunset_r07`（`B02`）・`haven_r14`（`B10`）・`lotus_r05`（`B49`）はいずれも段階 2b GT 監査対象であり、`split_r05_t09` は GT 側の死亡前生存ズレを含む。
  4. **なぜ既存の小手先パラメータ調整で解けないか**: `TP` の正常時スコア差 `p25` が `0.095〜0.134` なのに対し、`SW` 時の誤スコア差は `0.13〜0.42` と逆転幅が大きい。閾値引き上げでは大量の本物 TP が落ち、逆に CCOEFF 逆転自体を直すにはアイコンの特徴分類（段階 3b）が必要。

---

## 3. Part B.2：チェンバー TP アンカー誤検知・固定位置 FP の実態と既存ガード診断

### 3.1 実態整理（`partB2_tp_anchor.json` + 追加診断）

1. **ロスター・クラスタ分布（25R、6 マップ `718` 固定位置クラスタ〔同一 0.45D 以内・3 フレーム以上〕）**:
   - `Harbor` / `Omen` 固定クラスタは段階 1 `126` 件（`Omen 99, Harbor 27`）→ 段階 3a `134` 件（`Omen 106, Harbor 28`）と段階 1 時点から存在。`Chamber` 同試合内は段階 3a で `106` 件（`Omen 78, Harbor 28`；`dev130` には `Harbor` 不在、`summit` のみ `Harbor` 出場）。
   - `25R` ラベルなし観察例（`test_sealed` GT 非参照）として `summit r02 (0.827, 0.466) T1:Harbor`（`n=3 [18..29], ch_same=True, other_loc=15, sc=0.65, yolo_ag=0.26 [mean 0.09], yolo_ab=0.48 [d=0.20]`）等、**本人が別地点に居るにもかかわらず低 YOLO 信頼度＋アビリティ近接で固定位置に拾われる事例**を確認した。
2. **`dev130` GT 確定での固定位置 FP と全 44 Raw FP**:
   - `dev130` 固定位置クラスタ `301` 件（TP `263`, MIXED_OR_SW `33`, **FP `5`**）：
     - `lotus r14 (0.641, 0.502) T1:Omen [10..13]`（`ch_in_match=True`, `sc=0.64`, `bg=0.652`, `yolo_ag=0.00`, `yolo_ab=0.00`, `neg=0.826`, `mad_in=5.07`）
     - `split r02 (0.145, 0.337) T2:Omen [11..13]`（`ch_in_match=False`, `sc=0.71`, `yolo_ag=0.87`, `mad_in=37.87`）
     - `split r15` `T1:Raze` の 3 クラスタ（`ch_in_match=False`, `sc=0.61..0.64`, `yolo_ag=0.00`, `bounces=3..6`）
   - `dev130` 全 Raw FP **44 件**中、**19 件が `yolo_ag == 0.00`（20 件が `< 0.15`）**のテンプレート単独（`ring`）候補由来（`Omen 5件` のうち `lotus_r14_t10/t13`, `sunset_r07_t11` の 3 件も `yolo_ag=0.00`）。
3. **本物静止 GT プレイヤー基準線（`dev130` 36 件 / 167 点）**:
   - **36/36 件（100%）が `yolo_ag >= 0.580`**（最小 `0.580`, p10 `0.779`, 中央値 `0.824`）。`dev130` TP クラスタ `263` 件中でも `yolo_ag == 0.00` は 1 件のみ（`lotus r05 T2:Omen [28..30]`）。
   - 一方、パッチ時間変動 `patch_mad_inner_mean < 12` は **3/36 件（本物）が該当**（`haven r14 T2:Neon mad=6.92`, `haven r14 T2:Sova mad=7.72`, `split r15 T1:Fade mad=3.98`）、`yolo_ab >= 0.30` も **2/36 件（本物）が該当**するため、**画像パッチの静止度や `yolo_ab` 単独では本物を落とすリスクがある**。
4. **なぜ既存 `filter_static` が `lotus r14 T1:Omen` を落とせなかったか（診断結果）**:
   - `diag_b2_fps_tps.py` により、Lotus T1 `Omen` は縮小耐性が高く `self_norm` 補正値 `off["Omen"] = -0.0728` が付くため、背景 `bg_raw=0.6520` に `off` を加えた `bs_with_off=0.5792` と検出 `score=0.63..0.65` の差 `score - bs_off = 0.0508..0.0708` が `static_diff=0.04` を上回りすり抜けていた。また `neg_icons`（`yoru_tether` 1 枚）でも `neg=0.775..0.826` が `score + neg_diff(0.20) = 0.83..0.85` にわずかに届かなかった。

---

## 4. Part B.3：対策候補の 3 点セット測定結果と採用可否

すべての対策候補を `dev130`（130f / 1,136 配置、Raw / 1s Track / 5s 5相）・`H43`・`25R`（`det / any / whole / vis_1.0`）・36 件本物静止 GT 保持率（`stGT`、基準 `143/167`）で測定した。

### 4.1 Part B.2 対策候補（TP アンカー・固定位置 FP ガード）

| 候補ID | 変更内容 | Raw CL-R/P (FP) | 1s Track CL-R/P (SW, FP) | 5s 5相 CL-R/P (SW, FP) | 25R `det/any/whole/vis1.0` | `stGT` | 判定（3 点セット） |
|---|---|---:|---:|---:|---|---:|---|
| **`baseline_cached_s3a`** *(基準)* | Stage 3a (`keep_unid`, `roster_snap`) | 80.37/90.76 (44) | 86.97/89.98 (49, 61) | 81.16/91.38 (44, 43) | 88.75 / 95.61 / **0** / 95.17, 98.77 | 143/167 | 基準 |
| `b2a_static_d06_m66` | `static_diff=0.06, static_max=0.66` | 80.11/90.82 (43) | 86.97/89.98 (49, 61) | 81.07/91.46 (44, 42) | 88.69 / 95.60 / 0 / 95.10, 98.77 | 142/167 | **不採用**（5s CL-R/25R/stGT 低下） |
| `b2a_static_d08_m68` | `static_diff=0.08, static_max=0.68` | 79.40/90.93 (41) | 87.32/90.02 (49, 61) | **80.28**/91.57 (44, 40) | 88.60 / 95.84 / 0 / 95.00, 98.91 | 141/167 | **不採用**（5s CL-R `-0.88pt`・stGT 減） |
| `b2a_static_d10_m70` | `static_diff=0.10, static_max=0.70` | 78.26/91.09 (38) | 87.15/90.41 (48, 57) | **79.31**/91.85 (43, 37) | 87.77 / 95.09 / **64** / 94.31, 98.72 | 139/167 | **不採用**（`25R whole=64`・5s CL-R 悪化） |
| `b2b_ab_c35_m75` | `yolo_ability_conf=0.35, max_score=0.75` | 80.37/90.85 (43) | 86.97/89.98 (49, 61) | 81.16/91.38 (44, 43) | 88.74 / 95.59 / 0 / 95.15, 98.75 | 143/167 | **不採用**（5s 効果 0・25R 微減） |
| `b2b_ab_c40_m80` | `yolo_ability_conf=0.40, max_score=0.80` | 80.37/90.76 (44) | 86.97/89.98 (49, 61) | 81.16/91.38 (44, 43) | 88.74 / 95.59 / 0 / 95.15, 98.75 | 143/167 | **不採用**（dev130 効果 0・25R 微減） |
| `b2b_neg_d17` | `neg_diff=0.17` | 80.37/90.94 (42) | 87.32/90.26 (47, 60) | 81.16/91.47 (44, 42) | 88.70 / 95.49 / 0 / 95.15, 98.74 | 143/167 | **不採用**（25R 低下） |
| `b2b_neg_d15` | `neg_diff=0.15` | 80.19/91.01 (41) | 87.32/90.43 (48, 57) | 80.81/91.53 (44, 41) | 88.48 / 95.21 / **64** / 95.02, 98.68 | 143/167 | **不採用**（`25R whole=64`・5s CL-R 悪化） |
| `b2c_noyolo_sc62_kp` | `yolo_ag<0.15 & !prior` 時 `sc>=0.62` | 80.37/90.94 (42) | 87.32/**89.94** (48, 63) | 81.16/91.47 (44, 42) | 88.48 / 95.14 / **32** / 95.07, 98.62 | 143/167 | **不採用**（`25R whole=32`・1s CL-P 低下） |
| `b2c_noyolo_sc64_kp` | `yolo_ag<0.15 & !prior` 時 `sc>=0.64` | 80.28/91.75 (33) | 87.41/90.60 (49, 54) | 81.25/92.12 (44, 35) | 88.30 / 94.77 / **64** / 95.02, 98.53 | 142/167 | **不採用**（`ascent r14 Omen` / `r19 Vyse` 消失で `whole=64`） |
| `b2c_noyolo_sc66_kp` | `yolo_ag<0.15 & !prior` 時 `sc>=0.66` | 80.11/92.01 (29) | 87.94/90.65 (50, 53) | 81.16/92.38 (45, 31) | 88.36 / 94.94 / **64** / 95.02, 98.53 | 141/167 | **不採用**（`25R whole=64`・SW+1・stGT 減） |
| `b2c_noyolo_sc68_kp` | `yolo_ag<0.15 & !prior` 時 `sc>=0.68` | 80.11/92.01 (29) | 88.38/90.86 (50, 51) | 80.99/92.37 (45, 31) | 88.55 / 95.18 / **64** / 95.12, 98.67 | 141/167 | **不採用**（`25R whole=64`・5s CL-R/stGT 減） |
| `b2c_noyolo_sc70_kp` | `yolo_ag<0.15 & !prior` 時 `sc>=0.70` | 80.11/92.20 (27) | 88.38/90.86 (50, 51) | 81.07/92.66 (44, 29) | 88.50 / 95.14 / **64** / 95.08, 98.67 | 141/167 | **不採用**（`25R whole=64`・5s CL-R/stGT 減） |
| `b2d_bounce_c2_s68_noy` *(1s 前処理)* | 1s 連続 3f 静止＋2回超跳躍＋`sc<0.68`＋`yolo_ag<0.15` | 80.37/91.12 (40) | 87.15/90.08 (49, 60) | 81.34/91.76 (44, 39) *(※)* | 88.71 / 95.64 / 0 / 95.17, 98.77 | 143/167 | **不採用**（下記※：5s 実入力では発動 0 回） |

- **※ `b2d_bounce_c2_s68_noy` の 5 秒格子実入力検証（`check_b2d_5s_realism.py`）**: 1s キャッシュへ事前適用した場合は `split r15 T1:Raze`（GT=FP 12 点）のみを落とし `H43` も `88.75/97.59 | 88.10/100.0` で不変だったが、**実運用の 5 秒間隔（`track_every: 5`, 各位相 `dt <= 6.0s`）へ適用すると 5 位相すべてで `dropped = 0`**（1 つの位相に 3 点以上揃わないため）となり 5 秒格子では機能せず、かつ `lotus r14 T1:Omen`（`bnc=0`）等の TP アンカー誤検知も捕捉できないため不採用とした。

### 4.2 Part B.3 対策候補（指定 5 ペア混同対策）

*(比較基準の区別：`130f 単パス` 行は `AG.match` 単パス〔`prior` なし〕での `baseline_s3a_raw` `78.52/88.76% (tSW=22)` を基準とし、`dev130 全16R` 行は `force_temporal=True` 込みの `baseline_cached_s3a`〔Raw `80.37/90.76%`, 1s `86.97/89.98% [SW=49, tSW=19]`, 5s `81.16/91.38% [SW=44, tSW=18]`〕を基準とする。)*

| 候補ID | 変更内容 | 評価スコープ | Raw CL-R/P (`tSW`) | 1s Track CL-R/P (`SW, tSW`) | 5s 5相 CL-R/P (`SW, tSW`) | 25R `det/any/whole/vis1.0` | 判定（3 点セット） |
|---|---|---|---:|---:|---:|---|---:|
| `baseline_s3a_raw` | `margin_pair=True, gray_w=0.2, self_norm=2.0` (単パス基準) | dev130 (130f 単パス) | 78.52 / 88.76 (`22`) | — | — | — | 単パス基準 |
| `b3a_margin_pair_off` | `margin_pair=False` | dev130 (130f 単パス) | 78.52 / 88.76 (`22`) | — | — | — | **不採用**（完全同値、効果 0） |
| `b3a_pair_margin_015` | 対象 5 ペアに差 `>= 0.15` 要求 | dev130 (130f 単パス) | **70.07** / 88.44 (`16`) | — | — | — | **不採用**（TP `-96` 件消失） |
| `b3a_pair_margin_020` | 対象 5 ペアに差 `>= 0.20` 要求 | dev130 (130f 単パス) | **65.58** / 88.80 (`12`) | — | — | — | **不採用**（TP `-147` 件消失） |
| `b3a_pair_margin_025` | 対象 5 ペアに差 `>= 0.25` 要求 | dev130 (130f 単パス) | **61.09** / 88.52 (`10`) | — | — | — | **不採用**（TP `-198` 件消失） |
| `b3b_gray_w_0.0` *(単パス)* | `gray_w=0.0`（グレースケール混合オフ） | dev130 (130f 単パス) | 78.08 / 89.60 (`20`) | — | — | — | **不採用**（TP `-5` 件・CL-R `-0.44pt`） |
| `b3b_gray_w_0.0` *(全16R)* | `gray_w=0.0`（`force_temporal=True` 全16R） | dev130 全16R | 79.58 / 91.22 | 86.88 / 90.80 (`46, 19`) | 80.99 / 91.91 (`44, 17`) | — | **不採用**（Raw/1s/5s すべて CL-R 低下、1s `tSW` 不変 `19`） |
| `b3b_gray_w_0.35` | `gray_w=0.35` | dev130 (130f 単パス) | 78.52 / **87.80** (`22`) | — | — | — | **不採用**（CL-P `-0.96pt`, `tSW` 不変） |
| `b3b_self_norm_1.0` | `self_norm=1.0` | dev130 (130f 単パス) | 77.99 / 88.25 (`22`) | — | — | — | **不採用**（CL-R/CL-P 双方悪化） |
| `b3b_self_norm_0.0` | `self_norm=None` | dev130 (130f 単パス) | 76.94 / 86.53 (`21`) | — | — | — | **不採用**（CL-R/CL-P 双方悪化） |
| `c1_drop_w3_v2_all` | 追跡前 時系列投票 (`w=3s, v=2`, 棄却) | dev130 全16R + 25R | 80.37 / 90.76 | 86.97 / 90.06 (`48, 19`) | 81.16 / 91.38 (`44, 18`) | 88.73 / **95.51** / 0 / 95.17, 98.75 | **不採用**（`tSW` 19/18 不変・25R `any` 低下） |
| `c1_relabel_w3_v2_all` | 追跡前 時系列投票 (`w=3s, v=2`, 再ラベル) | dev130 全16R + 25R | 80.37 / 90.76 | 87.06 / 90.07 (`47, 19`) | 81.25 / 91.39 (`44, 18`) | 88.81 / **95.52** / 0 / 95.21, 98.72 | **不採用**（`tSW` 19/18 不変・25R `any`/`vis_any` 低下） |
| `c1_drop_w5_v2_all` | 追跡前 時系列投票 (`w=5s, v=2`, 棄却) | dev130 全16R + 25R | 80.28 / 90.75 | 86.97 / 90.06 (`48, 19`) | 81.16 / 91.38 (`44, 18`) | 88.74 / **95.40** / 0 / 95.17, 98.74 | **不採用**（`tSW` 19/18 不変・25R `any` 低下） |
| `c1_relabel_w5_v2_all` | 追跡前 時系列投票 (`w=5s, v=2`, 再ラベル) | dev130 全16R + 25R | 80.28 / 90.66 | 86.97 / 90.15 (`47, 19`) | **80.99 / 91.27** (`46, 18`) | 88.74 / 95.59 / 0 / 95.15, 98.74 | **不採用**（5s CL-R/P 悪化・`tSW` 不変） |
| `c1_relabel_w5_v2_tgt` | 追跡前 時系列投票 (`w=5s, v=2`, 対象 5 ペア) | dev130 全16R + 25R | 80.37 / 90.76 | 86.97 / 89.98 (`49, 19`) | 81.16 / 91.38 (`44, 18`) | 88.75 / 95.64 / 0 / 95.17, 98.77 | **不採用**（`tSW` 19/18 変化なし・1s/5s 全く不変） |

### 4.3 段階 3b（アイコン分類器）への委譲整理

1. **指定 5 ペアの CCOEFF 逆転（5s `12/18`, 1s `14/19`）**: `Fade↔Neon`, `Sova→Chamber`, `Astra↔Yoru`, `Fade→Yoru` は `clear` フレーム上でもテンプレート CCOEFF 自体が相手側を `+0.10〜+0.29` 高く評価しており、マージン強化・色/グレー重み変更・時系列投票（`lotus r05` の 4 連続反転や `haven r14` の連続反転）では TP を壊さずに解けない。**並行進行中の段階 3b（アイコン分類器）による識別置換で解決すべき課題**として記録する。
2. **チェンバー TP アンカー誤検知**: 本物静止選手の `3/36` が `mad_in < 12`、`2/36` が `yolo_ab >= 0.30` に重なり、TP アンカー候補（`lotus r14 T1:Omen` 等）も Omen/Harbor との CCOEFF が `0.64..0.81` ある一方、`yolo_ag == 0.00` のテンプレート単独候補を足切りすると YOLO 見逃し中の本物選手（`ascent r14 Omen` / `r19 Vyse`）が `whole` 欠落する。従って、**段階 3b 分類器の非プレイヤー／設置物クラス分離、または YOLO `ability_other` 学習データへの Chamber TP アンカー追加**で解決するのが適切である。
3. **GT 監査の既知残件**: 5s 対象 SW `18` 件のうち `3` 件は段階 2b GT 監査リスト（`B02` `sunset_r07_t31`, `B10` `haven_r14_t17`, `B49` `lotus_r05_t29`）と重複、`1` 件（`split_r05_t09`）は死亡時刻超過。

---

## 5. テスト結果・ブランチ先端・レビュー結果

- **オフライン対象テスト結果**（30 ファイル、`python -m pytest -x -q -p no:cacheprovider ...`）：
  `tests/test_accuracy_stage3a.py`, `tests/test_accuracy_stage2b.py`, `tests/test_accuracy_stage2.py`, `tests/test_accuracy_stage1.py`, `tests/test_accuracy_stage0.py`, `tests/test_yolo_onnx.py`, `tests/test_agents.py`, `tests/test_agents_eval.py`, `tests/test_tactics.py`, `tests/test_temporal.py`, `tests/test_track.py`, `tests/test_track_coverage_r1.py`, `tests/test_track_coverage_r3.py`, `tests/test_track_fix1.py`, `tests/test_track_fix4.py`, `tests/test_track_fix5.py`, `tests/test_track_guard.py`, `tests/test_track_jump_split.py`, `tests/test_track_measure_r1.py`, `tests/test_track_metrics.py`, `tests/test_track_walls.py`, `tests/test_det_quality_r2.py`, `tests/test_backfill.py`, `tests/test_color_by_round.py`, `tests/test_eval_all.py`, `tests/test_board_img.py`, `tests/test_openings.py`, `tests/test_playbook_v5.py`, `tests/test_phases.py`, `tests/test_gamemodel.py`
  → **352 passed, 0 failed in 76.09s**
- **ブランチ状態**: `task/accuracy-enable-check`（ベース `origin/main` `72ba295`、マージ・push・PR 未実施）。
- **レビュー結果（実装と別モデル：`Claude Sonnet`、`claude -p --model sonnet`）**:
  - （レビュー実施後に結果を追記）
