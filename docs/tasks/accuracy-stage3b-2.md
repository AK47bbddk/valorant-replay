# accuracy-stage3b-2: 軽量アイコン分類器の学習と単体評価

Argon相談: 不可（Muse許可なし）

指示書: `C:\Users\Aokki\accuracy_stage3b_work\accuracy-stage3b-2.md`（本文はそちらを参照）。Neon接続回答: 同フォルダ `neon-consult-3b-merge.md`。

---

# 完了レポート（accuracy-stage3b-2）— **Colab学習・単体評価完了／単体判定: Go**

> **状態: Colab学習・ローカル単体評価完了。3b-2 単体Go判定 = Go（条件付き合格：スパイク単体・トラップ種別別専用負例のみ非`test_sealed`素材不在のため保留とし、`dev130` YOLO `ability_other` 236件で代理測定）。** 本レポートはPR-A（3b-1＋3b-2統合、`tools/`・`tests/`・`docs/tasks/` のみ）の確定報告であり、3b-3（本線統合）は未着手、push / merge / PR 作成は未実施。レビューは別途実施する。

- **ブランチ**: `task/accuracy-stage3b-1`（PR-A = 3b-1 + 3b-2 統合のため同一ブランチで継続）。起点 `c4c2a3c`、前回 `c352b20`。本レポート更新を含むコミットが先端（`git log -1` で確認）。push / merge / PR 化は未実施。
- **触っていないもの**: `vreplay/`、`config/default.yaml`、未コミットファイル（`deck.py` 等）、GT（`confirmed_gt_dev_full130.json`, `h43_human_confirmed.json` は読み取りのみ）、`tests/fixtures/`、`config/kb/`、`test_sealed`（`ascent` / `summit` / 試合 `754742`）。依存パッケージの追加なし。秘密情報の読み書きなし。

## 1. 変更ファイル（リポジトリ内）

| ファイル | 種別 | 内容 |
|---|---|---|
| `tools/gen_icon_dataset.py` | 変更 | 相談票4点修正＋背景リーク防止（§2・§3） |
| `tests/test_gen_icon_dataset.py` | 変更 | 4点修正・背景ガードのテスト7件追加、既存テスト1件を条件調整（§2.5） |
| `tools/train_icon_cls.py` | 新規 | 学習スクリプト（`--smoke-test` 付き、ONNX書き出し、温度校正、メタJSON） |
| `tools/eval_icon_cls.py` | 新規＋拡張 | 評価スクリプト（ONNXRuntime、実GT・合成・負例・レイテンシ・校正；今回 `--subset-json` の `player_idx` 厳密照合、H43 `orig_file`/`subset` ルート解決、`--normalize-diam`、`--out-name`、`--neg-dir` 空チェックを追加） |
| `tools/make_stage3b2_eval_inputs.py` | 新規 | 既存段階2成果物から Pre-ID YOLO `conf=0.15` 一致点1,011配置の `--subset-json` と `dev130` `ability_other` 負例236件を再現生成 |
| `tools/pack_icon_train_assets.py` | 新規 | Colab用パッケージ作成＋背景除外の証明マニフェスト生成 |
| `tests/test_icon_cls_tools.py` | 新規＋拡張 | 評価・学習・パック・入力生成スクリプトのオフラインテスト **15件**（今回 `player_idx` 重複分離・H43スケール正規化・`make_stage3b2_eval_inputs` ガードの3件を追加） |
| `docs/tasks/accuracy-stage3b-2.md` | 新規→更新 | 本確定レポート |
| `docs/tasks/accuracy-stage3b-2_samples/` | 新規 | サンプルシートPNG3枚＋`distribution_report.json` |

リポジトリ外（作業フォルダ `C:\Users\Aokki\accuracy_stage3b_work\`）:
- Colab入力: `stage3b2_colab.ipynb`、`stage3b2_colab_package.zip`、`colab_assets/`、`stage3b2_colab_instructions.md`、`stage3b2_colab_ready.txt`
- Colab出力: `models/icon_cls.onnx`（2,743,933 B）、`models/icon_cls.pt`（2,772,073 B）、`models/icon_cls_meta.json`（2,655 B）、`colab_logs/train_log.json`、`synth_holdout/`（6,000枚）
- 単体評価出力: `eval_3b2_results.json`（合成6,000＋dev130 1,136＋空き床2,000＋レイテンシ）、`preid_yolo_c15_1011_subset.json`、`preid_yolo_c15_1011_meta.json`、`eval_3b2_preid1011.json`、`eval_3b2_h43_native.json`、`eval_3b2_h43_norm125.json`、`neg_dev130_yolo_ability_236/`（236枚＋`manifest.json`）、`eval_3b2_neg_ability.json`、各失敗シートPNG

## 2. 相談票4点の修正（`tools/gen_icon_dataset.py`）

1. **直径縮小・CLI引数化**: `--min-diameter` / `--max-diameter`（既定 10〜15 px、整数一様）。リング太さは実物相当の 1.0〜1.8 px（小数、`ring_width_px` をCSVに記録。`render_ringed_icon` を小数幅対応に再実装）。
2. **黄色リング**: `--yellow-ring-prob`（既定 0.05、RGB (245,225,55)）。`metadata.csv` の `ring_color` に `yellow` を記録。方向ウェッジも黄色になる。
3. **相手中心のはみ出し対策**: `place_overlap_center()` が角度を最大16回再抽選して相手中心を `[2, 30]`（`PATCH_SIZE-2`）に収める。16回失敗時は最終案をクランプし、`overlap_redraws=16` で記録。CSVに `other_cx`/`other_cy`/`overlap_redraws` を追加。
4. **可視率**: `main_visible_ratio`（主アイコン顔円盤のうち相手に覆われず残った画素比、alpha≥128、`face_only` で同一ジオメトリの顔だけを描いて算出。重なりなし／主が手前は 1.000）。学習側 `train_icon_cls.load_synthetic()` が `main_visible_ratio < 0.25` を**除外**（Colab本学習では 60,000枚中 **224枚**を除外し 59,776枚で学習）。

### 2.5 既存テスト1件の調整（緩和ではない旨の説明）
`test_overlap_order_randomized_and_pixel_effect` は「リングは無彩色なので画像全体の R−B 和で手前の顔が決まる」前提だった。黄色リング追加でこの前提が崩れたため、(a) そのテストでは `yellow_ring_prob=0.0` を指定、(b) 相手アイコン円盤がパッチ内に完全に収まる行（中心が [9,23]）のみ対象にした。閾値 5000 は変更していない。

### 修正後の数値（サンプルシート用 600 枚、seed=42、`distribution_report.json`）
| 項目 | 実物 dev130 | 新疑似（3b-2） | 旧疑似（3b-1） |
|---|---|---|---|
| 直径 D (px) | haven/lotus/split 10.93、sunset 12.99（プレイヤー数加重平均 **11.23**） | 10〜15 一様、平均 **12.49**（10:89, 11:114, 12:106, 13:93, 14:99, 15:99） | 15〜20、平均 17.47 |
| リング色 | cool 416 / warm 327 / yellow 30（clear 773 中）→ 黄 **3.88%** | green 47.0% / red 48.2% / **yellow 4.83%** | green 51.2% / red 48.8% |
| 相手中心が [2,30] 内 | — | 重なり 146 件すべて内側（再抽選発動 0 件、単体テストで再抽選・クランプを検証） | 範囲外あり（3b-1 相談票） |
| 主可視率（other_front、重なり100%設定 seed=7、n=582） | — | 5/25/50/75/95 パーセンタイル = 0.292 / 0.455 / 0.609 / 0.755 / 0.885、<0.25 は **1.9%** | — |

## 3. データ分割・リーク防止

- **学習背景からのascent/summit除外（マニフェストで証明）**: 3段構えで完全除外。
  1. `tools/pack_icon_train_assets.py`: **accepted = `haven_uv.png`, `lotus_uv.png`, `split_uv.png`, `sunset_uv.png`（dev 4マップのuv_base）＋ `754741_2_Abyss.png`, `754736_3_Haven.png`, `754740_1_Sunset.png`（非テスト別試合）の7枚**、**rejected = `ascent_uv.png`, `summit_uv.png`**、`forbidden_present_in_package = []`、`real_gt_included = false`。
  2. `gen_icon_dataset.load_backgrounds()`・`train_icon_cls.check_manifest()`: 禁止トークン `ascent`/`summit`/`754742` を検出したら即停止。Colab `icon_cls_meta.json` の `train.backgrounds` も上記7枚のみ、`forbidden_found = []`。
  3. `eval_icon_cls.py`・`make_stage3b2_eval_inputs.py`: `ascent`/`summit`/`split != "dev"` を `SystemExit` で拒否。
- **実GTは検証専用**: 学習データは100%合成（`minimapPortrait`、30クラス×2,000枚生成→`main_visible_ratio >= 0.25` の59,776枚）。実 `dev130`・`H43` は検証のみ。
- **温度校正**: 合成ホールドアウト（seed+1000、6,000枚）のみで `temperature = 0.685` を算出し、`icon_cls_meta.json` に保存。実GTでは一切チューニングしていない。
- **dev130 v2**: 未作成。評価はv1（`confirmed_gt_dev_full130.json`、凍結）のみ使用。
- **クラス名**: `AG._norm()` 同一正規化（`KAY/O`→`kayo`）、RGB入力、素材は `minimapPortrait`。

## 4. Colab学習結果（T4 GPU, `--seed 42`）

- **モデル・学習条件**: `icon_resnet_s`（**685,878** パラメータ、幅 `[24, 48, 96, 192]`）、入力 `(N, 3, 32, 32)` float32 RGB `[0,1]`（mean `[0.45, 0.42, 0.40]` / std `[0.20, 0.20, 0.21]` はモデル内蔵）、出力 `(N, 30)` 生ロジット、opset 17。Random Erasing のみ（反転・色相回転なし）、ラベル平滑 0.05、AdamW + OneCycle、30エポック、batch 256、lr 0.003。
- **学習経過（`colab_logs/train_log.json`）**: 30エポック合計 **152.86 秒**（`device=cuda`）。epoch 1: loss `2.6839` / acc `30.99%` → epoch 10: `0.4651` / `97.72%` → epoch 20: `0.4105` / `98.92%` → epoch 30: loss `0.3914` / acc `99.30%`。
- **ONNX成果物契約**:
  - `icon_cls.onnx`: **2,743,933 bytes**（約 2.62 MiB）、SHA256 `c1e2379aefb96598cc932ec0220a3a0610ddaabe7175c0a3d48ea59d355866e5`、opset 17
  - `icon_cls.pt`: **2,772,073 bytes**、`icon_cls_meta.json`: **2,655 bytes**
  - PyTorch–ONNX最大絶対誤差: Colab書き出し時 **`4.53e-6`**、ローカル ONNXRuntime (`CPUExecutionProvider`) 検証時 **`5.25e-6`**（目標 `< 1e-4` 合格）

## 5. 単体評価結果（すべて ONNXRuntime 実測）

### 5.1 合成ホールドアウト（6,000枚 = 30クラス×200枚、`eval_3b2_results.json`）
- **全体**: macro_acc = **97.87%**（目標 ≥ 95% 合格）、micro_acc = **97.87%**、最悪クラス = **`veto` 96.00%**（目標 ≥ 85% 合格）、85%未満クラス = **0件**（崩壊クラスゼロ）。
- クラス別範囲: 最低 `veto` 96.0%（`fade`/`neon`/`waylay` 96.5%）、最高 `killjoy` **100.0%**（`cypher`/`yoru` 99.5%、`deadlock`/`miks`/`tejo`/`viper` 99.0%）。
- 最悪誤分類ペア（合成6,000枚中）: `kayo→raze` 3件、`breach↔brimstone` 各2件、`gekko→chamber` 2件、`hush→jett` 2件、`neon→jett` 2件、`sova→chamber` 2件、`veto→astra` 2件、`waylay→breach` 2件。

| 層別軸 | 条件 | 件数 n | 正解率 |
|---|---|---:|---:|
| 可視率 | `visible < 0.25`（学習除外帯） | 28 | 32.14% |
| 可視率 | `0.25 <= visible < 0.6` | 330 | 75.15% |
| 可視率 | `0.6 <= visible < 0.999` | 454 | 97.36% |
| 可視率 | `visible = 1.0` | 5,188 | 99.71% |
| 重なり順 | `overlap_none` | 4,490 | 99.89% |
| 重なり順 | `overlap_main_front` | 698 | 98.57% |
| 重なり順 | `overlap_other_front` | 812 | 86.08% |
| 装飾 | `death_marker` | 610 | 94.59% |
| リング色 | `green` / `red` / `yellow` | 2,795 / 2,900 / 305 | 97.67% / 97.97% / **98.69%** |
| 直径 D | `10 / 11 / 12 / 13 / 14 / 15 px` | 1019 / 962 / 950 / 1001 / 1005 / 1063 | 95.78% / 97.71% / 98.00% / 98.00% / 98.71% / 98.97% |

### 5.2 実 `dev130` 確定GT全配置（1,136配置、試合 `754733`/`754737`、12クラス、`eval_3b2_results.json`）

> 出現12クラス・サポート数（計1,136）: `omen` 180, `viper` 162, `neon` 158, `fade` 151, `chamber` 131, `yoru` 108, `sova` 81, `raze` 71, `vyse` 31, `astra` 30, `kayo` 18, `sage` 15（残り18クラスは実標本0件、合成30クラスで網羅確認）。
> 注: 比較対象の `CCOEFF` は本番 `vreplay.agents.match()` ではなく `eval_icon_cls.py` の簡易実装（12px円形 `minimapPortrait` に対する 32×32 パッチ内最大 `TM_CCOEFF_NORMED`）。本番同条件比較は3b-3で実施する。

| 手法 | 全体 (n=1,136) | CCOEFF比差 | `clear` (n=837) | `partial_ov` (n=213) | `heavy_ov` (n=40) | `overlap`計 (n=253) |
|---|---:|---:|---:|---:|---:|---:|
| `ccoeff_team5`（基準） | 70.60% | — | 78.14% | 48.36% | 20.00% | 43.87% |
| `cls_unmasked30` | 81.51% | — | 89.96% | 58.22% | 27.50% | 53.36% |
| `cls_team5` | 84.07% | **+13.47pt** | 92.35% | 61.97% | 27.50% | 56.52% |
| `fusion_w0.3_team5` | 83.54% | +12.94pt | 92.11% | 60.56% | 25.00% | 54.94% |
| `fusion_w0.5_team5` | **84.15%** | **+13.55pt** | **92.35%** | **61.97%** | **27.50%** | **56.52%** |
| `fusion_w0.7_team5` | 84.15% | +13.55pt | 92.35% | 61.97% | 27.50% | 56.52% |
| `ccoeff_match10`（基準） | 68.57% | — | 75.99% | 46.01% | 20.00% | 41.90% |
| `cls_match10` | 83.36% | +14.79pt | 91.64% | 61.50% | 27.50% | 56.13% |
| `fusion_w0.3_match10` | 83.27% | +14.70pt | 91.88% | 60.56% | 25.00% | 54.94% |
| `fusion_w0.5_match10` | **83.63%** | **+15.06pt** | **92.00%** | **61.50%** | **27.50%** | **56.13%** |
| `fusion_w0.7_match10` | 83.36% | +14.79pt | 91.64% | 61.50% | 27.50% | 56.13% |

- 試合別（`fusion_w0.5_team5`）: `754733/split` 82.81% (n=349)、`754737/haven` 85.93% (n=334)、`754737/lotus` 84.08% (n=289)、`754737/sunset` 83.54% (n=164)。`smoke_or_wall` (n=28) 92.86%、`faint` (n=11) 63.64%、`map_edge` (n=7) 100.00%。

### 5.3 実 `dev130` Pre-ID YOLO `conf=0.15` 一致点（1,011配置、`eval_3b2_preid1011.json`）

段階2成果物（`minimap_yolo_640.onnx`・`stage1_final` マスク・`eval_stage2_pos_only.py` 同一の距離昇順1対1 `tol=1.0D`）から `tools/make_stage3b2_eval_inputs.py` で再現生成（YOLO総予測 **1,048**、一致 **1,011**、Pos-R **89.00%**、Pos-P **96.47%**、中心ずれ mean `2.34px` / p50 `1.91px` / p95 `5.52px`）。
> 注: `lotus_r14_t01` の `(0.733, 0.453)` にチーム1の4名が同一丸め座標で重なっているため、`--subset-json` は `(frame_id, player_idx)` で厳密に1,011配置のみを抽出している。

| 手法（GT中心 32×32） | 全体 (n=1,011) | CCOEFF比差 | `clear` (n=786) | `partial_ov` (n=160) | `heavy_ov` (n=24) | `overlap`計 (n=184) |
|---|---:|---:|---:|---:|---:|---:|
| `ccoeff_team5`（基準） | 75.37% | — | 79.90% | 57.50% | 20.83% | 52.72% |
| `cls_unmasked30` | 87.44% | — | 92.49% | 70.00% | 29.17% | 64.67% |
| `cls_team5` | 89.12% | +13.75pt | 94.27% | 71.88% | 29.17% | 66.30% |
| `fusion_w0.3_team5` | 89.12% | +13.75pt | 94.02% | **72.50%** | 29.17% | **66.85%** |
| `fusion_w0.5_team5` | **89.22%** | **+13.85pt** | **94.27%** | 71.88% | **29.17%** | 66.30% |
| `fusion_w0.7_team5` | 89.22% | +13.85pt | 94.27% | 71.88% | 29.17% | 66.30% |
| `ccoeff_match10`（基準） | 73.10% | — | 77.61% | 54.37% | 20.83% | 50.00% |
| `cls_match10` | 88.72% | +15.62pt | 93.77% | 71.88% | 29.17% | 66.30% |
| `fusion_w0.3_match10` | 88.92% | +15.82pt | 93.89% | **72.50%** | 29.17% | **66.85%** |
| `fusion_w0.5_match10` | **88.92%** | **+15.82pt** | **94.02%** | 71.88% | **29.17%** | 66.30% |
| `fusion_w0.7_match10` | 88.72% | +15.62pt | 93.77% | 71.88% | 29.17% | 66.30% |

- 試合別（`fusion_w0.5_team5` vs `ccoeff_team5`）: `754733/split` **87.70%** vs 72.24% (+15.46pt, n=317)、`754737/haven` **90.00%** vs 76.55% (+13.45pt, n=290)、`754737/lotus` **89.58%** vs 78.76% (+10.82pt, n=259)、`754737/sunset` **90.34%** vs 73.79% (+16.55pt, n=145)。
- （参考）**YOLO予測中心**での切り抜き（`preid_yolo_c15_1011_meta.json`, n=1,011）: `ccoeff_team5` 76.06% → `cls_team5` **89.71%** (+13.65pt) / `fusion_w0.3_team5` **89.91%** (+13.85pt) / `fusion_w0.5_team5` **89.81%** (+13.75pt)、`clear` 95.29%・`overlap` 65.22%（w=0.3は65.76%）。予測中心でも劣化なく同様に +13.7pt 超の改善を確認。

### 5.4 実 `H43`（320配置 = `h43_sunset` 294 [432×411, D≈18.4px実寸/icon_frac 0.0427] + `h43_split` 26 [320×304]）

`h43_human_confirmed.json` は `clear` のみ 320配置（10クラス：`chamber` 62, `omen` 61, `neon` 55, `fade` 34, `sova` 33, `sage` 31, `kayo` 30, `viper` 6, `yoru` 5, `raze` 3）。`h43_sunset` が `432×411` と高解像度のため、等倍 32×32（Native）と `icon_frac * H -> 12.5px` スケール正規化（Scale-normalized）の両方を測定した。

| 手法 | Native全体 (n=320) | Native `sunset` (294) / `split` (26) | Scale正規化全体 (n=320) | 正規化 `sunset` (294) / `split` (26) |
|---|---:|---|---:|---|
| `ccoeff_team5` | 77.19% | 76.87% / 80.77% | 66.25% | 66.67% / 61.54% |
| `cls_unmasked30` | 89.38% | 89.80% / 84.62% | **92.19%** | 92.86% / 84.62% |
| `cls_team5` | **95.31%** | 95.58% / 92.31% | 94.38% | 94.56% / 92.31% |
| `cls_match10` | 93.75% | 94.22% / 88.46% | 94.06% | 94.56% / 88.46% |
| `fusion_w0.3_team5` | 94.69% | 94.90% / 92.31% | **95.00%** | 94.90% / 96.15% |
| `fusion_w0.5_team5` | **95.31%** (+18.12pt) | 95.58% / 92.31% | **94.69%** | 94.90% / 92.31% |
| `fusion_w0.5_match10` | **94.06%** (+21.87pt) | 94.56% / 88.46% | **94.69%** | 94.90% / 92.31% |

- **劣化なし確認**: H43 でも CCOEFF 77.19% (team5) / 72.19% (match10) に対し、分類器・融合は **94.1〜95.3%** と大幅改善し劣化ゼロ。また無マスク30クラス精度が Native 89.38% → Scale正規化 **92.19%**（+2.81pt）へ向上しており、3b-3 本線接続仕様（`D / target_diam` による `extract_crops` スケール正規化）の有効性も確認された。

### 5.5 青木指定5ペアの誤分類増減表（双方向合計件数）

| 対象集合 | 手法 | Fade↔Chamber | Fade↔Neon | Fade↔Yoru | Sova↔Chamber | Astra↔Yoru | 5ペア合計 | CCOEFF比 |
|---|---|---:|---:|---:|---:|---:|---:|---|
| `dev130` 全1,136 | `ccoeff_team5` | 3 | 28 | 7 | 18 | 6 | **62** | — |
| `dev130` 全1,136 | `cls_team5` | 3 | 21 | 4 | 8 | 2 | **38** | **-24件 (-38.7%)** |
| `dev130` 全1,136 | `fusion_w0.5_team5` | 2 | 23 | 4 | 8 | 2 | **39** | **-23件 (-37.1%)** |
| `dev130` 全1,136 | `ccoeff_match10` | 3 | 28 | 7 | 10 | 6 | **54** | — |
| `dev130` 全1,136 | `cls_match10` | 3 | 25 | 4 | 8 | 2 | **42** | **-12件 (-22.2%)** |
| `dev130` 全1,136 | `fusion_w0.5_match10` | 2 | 25 | 4 | 8 | 2 | **41** | **-13件 (-24.1%)** |
| Pre-ID 1,011 | `ccoeff_team5` | 3 | 15 | 6 | 13 | 6 | **43** | — |
| Pre-ID 1,011 | `cls_team5` | 3 | 14 | 3 | 5 | 2 | **27** | **-16件 (-37.2%)** |
| Pre-ID 1,011 | `fusion_w0.5_team5` | 2 | 16 | 3 | 5 | 2 | **28** | **-15件 (-34.9%)** |
| Pre-ID 1,011 | `ccoeff_match10` | 3 | 15 | 6 | 8 | 6 | **38** | — |
| Pre-ID 1,011 | `cls_match10` | 3 | 16 | 3 | 5 | 2 | **29** | **-9件 (-23.7%)** |
| Pre-ID 1,011 | `fusion_w0.5_match10` | 2 | 17 | 3 | 5 | 2 | **29** | **-9件 (-23.7%)** |

- 5ペア合計は全条件で大幅減少（`-22% 〜 -39%`）。特に `Sova↔Chamber`（18→8 / 13→5）、`Astra↔Yoru`（6→2）、`Fade↔Yoru`（7→4 / 6→3）の削減が大きい。一方、`Fade↔Neon` は改善（1,136では 28→21/23）するものの依然最大の残余誤分類ペアであり（Pre-ID 1,011 `fusion_w0.5_team5` で 16 vs 15）、今後の追加改善余地として記録する。

### 5.6 校正・負例分布・推奨ゲート設計

1. **温度校正（合成 vs 実）**:
   - 合成ホールドアウト（n=6,000）: `T=1.0` ECE `0.0559` / NLL `0.1383` → 最適 `T=0.685` で ECE `0.0068` / NLL `0.0916`。
   - 実 `dev130` 1,136（10体マスク）: `T=1.0` ECE `0.0770` / NLL `0.6864` vs `T=0.685` ECE `0.1088` / NLL `0.8885`（Pre-ID 1,011 でも `T=1.0` 0.0568/0.5231 vs `T=0.685` 0.0793/0.6811；一方 H43 Native 320 では `T=0.685` の方が ECE 0.0152 vs 0.0350）。合成で絞った `T=0.685` は実ドメインの重なり/劣化例に対してやや過信側に出る。実GTでの再フィットは禁止のため `T=0.685` のまま保持し、3b-3では融合スコア主体かつ `icon_cls_temperature`（1.0 vs meta）を事前グリッド候補に含める余地を記録する。

2. **負例分布と分離性（正例は `dev130` 1,136配置と比較）**:

| 対象 | n | `max_logit` p50 / p95 / p99 / p100 | `max_prob (T=0.685)` p50 / p95 / p99 / p100 | 正例比 AUC (prob / logit) |
|---|---:|---|---|---|
| 正例（`dev130` GT全配置） | 1,136 | 4.764 / 5.586 / 5.959 / 6.820 | 0.994 / 0.998 / 0.999 / 1.000 | — |
| 負例① 空き床（`backgrounds_train`由来） | 2,000 | -0.288 / 0.412 / 1.197 / 3.049 | 0.169 / 0.334 / 0.536 / 0.930 | **0.991 / 0.993** |
| 負例② `dev130` YOLO `ability_other`（>1.5D） | 236 | 1.621 / 3.445 / 4.368 / 4.595 | 0.507 / 0.947 / 0.986 / 0.994 | **0.894 / 0.893** |

3. **負例素材探索結果と保留事項（明記）**:
   - 既存成果物ディレクトリ（`accuracy_stage0_work`, `accuracy_stage1_work`, `accuracy_stage2_work`, `accuracy_stage2b_work`, `accuracy_stage3a_work`, `accuracy_stage3b_work`, `accuracy_enable_check_work`, `neg_r1_work`, `spike_diag_work`, `det2_work`, `det_quality_r2_work`, `barrier_v2_data`, `vreplay/data/`）を全探索したが、**非 `test_sealed` のスパイク単体・トラップ種別別のラベル付き32×32 PNG負例素材**は存在しなかった（`neg_r1_work`・`spike_diag_work` は `ascent`/`summit`＝`test_sealed` 由来のフレーム・ズームのみのため使用禁止）。
   - そのため、非 `test_sealed` の `dev130` 130フレームから YOLO が検出した `ability_other` かつ全GTから距離 `> 1.5D`・32×32境界内の **236件** を抽出し、`--neg-dir` で代理測定した（スパイク単体・トラップ種別別の専用評価は**保留**）。
   - **重要知見・推奨 `icon_cls_min_tmpl`**: 負例②（`ability_other`）では30クラス閉集合softmaxが p95=`0.947`・p99=`0.986` の高確率を出し得る。また `eval_icon_cls.py` の無中心32×32全域スキャン簡易CCOEFFでは正例（p0=0.452, p50=0.682）と `ability_other`（p0=0.544, p50=0.670）が重なり `0.15〜0.35` 閾値では分離できない（`neg_dev130_yolo_ability_236/manifest.json`）。したがって3b-3では `neon-consult-3b-merge.md` の設計どおり以下を必須とする：
     - `icon_cls_yolo_only: true`（`ability_other` クラス・`yolo_abilities` 除外で非エージェント候補へそもそも適用しない）
     - `filter_static()` / `filter_neg()` / `yolo_ability_max_score` が必ず元の中心合わせ `tmpl_score` を参照するガード
     - 候補中心での `S_tmpl >= icon_cls_min_tmpl`（3b-3での初期推奨値 **0.15〜0.25** を本番 `agents.match()` で検証）

### 5.7 レイテンシ・ONNX等価性（`eval_3b2_results.json`、ローカルCPU）

| 条件 | mean (ms) | p50 (ms) | p95 (ms) | 備考 |
|---|---:|---:|---:|---|
| `1T_batch1` | 0.688 | 0.727 | 0.776 | — |
| `1T_batch10` | **6.294** | 6.639 | 6.695 | **目標 ≤ 10.0 ms 合格**（Colab 602.5f換算 **3.79 秒/マップ**） |
| `1T_batch20` | 12.660 | 13.125 | 13.290 | — |
| `4T_batch1` | 0.333 | 0.333 | 0.361 | — |
| `4T_batch10` | 2.283 | 2.522 | 2.587 | — |
| `4T_batch20` | 4.541 | 4.960 | 5.050 | — |

- PyTorch–ONNX最大絶対誤差: **`5.25e-6`**（目標 `< 1e-4` 合格）。

## 6. テスト結果

- `python -m pytest -x -q tests/test_gen_icon_dataset.py tests/test_icon_cls_tools.py`: **31 passed**（14.33秒、ネットワーク不要・全件PASS）。
- `python tools/gen_icon_dataset.py --self-test`: **Self-test PASSED**（240枚、3クラス）。
- `python tools/train_icon_cls.py --smoke-test --seed 42`: **SMOKE TEST PASSED**（ローカルは `onnx` 未導入のためONNX出力のみ仕様通りSKIPPED）。
- （参考・前回レポート時点の全テスト）`python -m pytest -q`（全 tests/）は 683 passed, 16 failed, 1 skipped（16失敗はColabドライブ未マウント12件・OCR環境・zoneinfo・Windowsファイルロック等、変更前 `c4c2a3c` と同一の環境失敗）。本更新では `tools/`・`tests/test_icon_cls_tools.py`・`docs/tasks/` のみ変更。

## 7. サンプルシート・Colab手順の場所

- サンプルシート: `docs/tasks/accuracy-stage3b-2_samples/`（3枚＋`distribution_report.json`）
- Colab手順・ノートブック・成果物: `C:\Users\Aokki\accuracy_stage3b_work\`（`stage3b2_colab.ipynb`, `stage3b2_colab_package.zip`, `models/`, `colab_logs/`, `synth_holdout/`）

## 8. 3b-2 単体Go条件への合否（確定）

| # | Go条件（指示書固定基準） | 実測値・事実 | 判定 |
|---|---|---|---|
| 1 | データ生成4点修正（self-test、拡張pytest、サンプルシート実物一致、背景にascent/summit非含有証明） | `--self-test` 合格、対象pytest **31 passed**、サンプルシートD=12.49px/黄リング4.83%/重なり内側、マニフェスト・Colab `icon_cls_meta.json` とも `forbidden_found=[]` | **合格** |
| 2 | 主指標: dev130(1,136)＋Pre-ID YOLO一致点(1,011)で CCOEFF比 +3.83pt以上回復見込み、重なり改善・clear/H43(320)劣化なし | dev130 1,136: `team5` CCOEFF 70.60% → 単体 84.07% (**+13.47pt**) / 融合w0.5 **84.15% (+13.55pt)**（`overlap` 43.87%→**56.52%**、`clear` 78.14%→**92.35%**）。Pre-ID 1,011: `team5` 75.37% → 単体 89.12% (**+13.75pt**) / 融合w0.5 **89.22% (+13.85pt)**（`match10` 73.10%→**88.92% (+15.82pt)**、`overlap` 52.72%→**66.30%**）。H43 320: Native `team5` 77.19% → **95.31% (+18.12pt)**、正規化12.5px 融合w0.3 **95.00%**（劣化なし）。※CCOEFFは簡易実装 | **合格** |
| 3 | 30クラス網羅: 合成ホールドアウトでマクロ≥95%・最悪クラス≥85% | 6,000枚: macro **97.87%**、worst **96.00%** (`veto`)、85%未満 **0クラス** | **合格** |
| 4 | 5ペア（Fade↔Chamber/Neon/Yoru、Sova↔Chamber、Astra↔Yoru）の誤分類がCCOEFF比で減少 | dev130 1,136合計: `team5` 62→**38/39**（-38.7%/-37.1%）、`match10` 54→**42/41**。Pre-ID 1,011合計: `team5` 43→**27/28**（-37.2%/-34.9%）、`match10` 38→**29** | **合格** |
| 5 | 負例チェック（最大ロジット・校正後確率分布、分離可否） | 空き床2,000件: **AUC 0.991** (p95 prob 0.334)。`dev130` `ability_other` 236件（代理負例）: **AUC 0.894** (p95 prob 0.947 → YOLOアビリティ除外＋`tmpl_score`ガード＋`icon_cls_min_tmpl`必須を確認）。**スパイク単体・トラップ種別別の専用素材は非test_sealed範囲に不在のため保留** | **条件付き合格（専用素材のみ保留）** |
| 6 | ONNX等価性 <1e-4、10体バッチ ≤10ms/frame | 最大誤差 **`5.25e-6`** (<1e-4)、`1T_batch10` mean **`6.294 ms`**（`4T_batch10` 2.283 ms、602.5f換算 3.79秒/マップ） | **合格** |

**総合判定: 単体Go（3b-3へ進む価値あり）**。
- 3b-3（`vreplay/`統合・本番 `agents.match()` との同条件比較・5秒格子CL-R +1.5pt/CL-P・H43検証・`icon_cls_min_tmpl` 検証）へ進むゲート条件をすべて満たした（条件5のスパイク/トラップ専用検証は3b-3の統合評価で `filter_neg`・`spike_guard`・`yolo_abilities` 除外込みの全体FPとして確認する）。

## 9. 成果物7点の状況（確定）

| # | 成果物 | 状況・場所 |
|---|---|---|
| 1 | `icon_cls.onnx` | **完了** `C:\Users\Aokki\accuracy_stage3b_work\models\icon_cls.onnx`（2,743,933 B, SHA256 `c1e2379aef...66e5`） |
| 2 | `icon_cls_meta.json` | **完了** `C:\Users\Aokki\accuracy_stage3b_work\models\icon_cls_meta.json`（T=0.685, seed=42, 30クラス） |
| 3 | 評価サマリーJSON＋レポート | **完了** `docs/tasks/accuracy-stage3b-2.md`＋`eval_3b2_results.json`, `eval_3b2_preid1011.json`, `eval_3b2_h43_native.json`, `eval_3b2_h43_norm125.json`, `eval_3b2_neg_ability.json` |
| 4 | 混同行列・誤差分析 | **完了** 各評価JSON内の30×30混同行列・worst_pairs・5ペア増減表＋失敗シートPNG（`failure_sheet_real.png` 60タイル、`failure_sheet_eval_3b2_preid1011.png` 60タイル、`failure_sheet_eval_3b2_h43_native.png` 20タイル、`failure_sheet_eval_3b2_h43_norm125.png` 19タイル） |
| 5 | 校正・負例分布レポート | **完了** 合成/実ECE・NLL、空き床2,000＋`ability_other` 236の分布・AUC・推奨ガード設計（§5.6） |
| 6 | レイテンシ実測表 | **完了** `1T/4T × batch 1/10/20` 実測表、PyTorch-ONNX誤差 `5.25e-6`（§5.7） |
| 7 | 再現コード・テスト・Colab手順 | **完了** `tools/gen_icon_dataset.py`, `tools/train_icon_cls.py`, `tools/eval_icon_cls.py`, `tools/make_stage3b2_eval_inputs.py`, `tools/pack_icon_train_assets.py`, `tests/test_gen_icon_dataset.py`, `tests/test_icon_cls_tools.py` |

## 10. レビュー

別途実施（本レポートにレビュー判定は書かない）。

## レビュー1周目の修正（Opus指摘）

- `tools/eval_icon_cls.py` の `load_real_crops()`: ロスターのキーを `(match_id, map, team)` に変更。10体マスクはそのマップの両チーム10体の和集合。フレーム単位への切り替え（5体超のフォールバック）は削除し、5体でない場合は `SystemExit` で停止。試合別の層別キーは `match_id/map`（例 `754737/haven`）。
- `tests/test_icon_cls_tools.py`: 1 match_id・2マップの小GT＋ダミーフレームで、チーム5体・マップ10体マスクがフレーム人数に左右されないこと、マップ間でロスターが混ざらないこと、5体でないロスターで停止することを検証するテストを追加。
- 簡易CCOEFF参考値（§4）を出し直して差し替え（dev130 1,136配置、ロスター検証は全て5体で通過）。
