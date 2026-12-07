# accuracy-stage2b: ブラインドチェック結果に基づく改善

Argon相談: 不可（Muse許可なし）

## 背景
段階2は事前基準でNo-Go（本番既定 `yolo_enabled: false` 維持）。最良構成 `union_c15` の残り誤りと正解を混ぜた72件を青木がブラインド判定した（2026-12-07）。答え合わせ: `C:\Users\aokki\accuracy_stage2_work\blind_grading_20261207.md`、回答原文 `blind_answers_aoki_20261207.json`、答え合わせキー `blind_answer_key.json`。

結果の要点:
- TP 24/24 ok。FN 24件中19件は「アイコン可視なのに検出漏れ」を人間が確認（大半②閾値未満）。
- SW 12件中11件は青木が予測側のエージェント名に同意（GTのID誤りか判別困難）。SW 49件は実態より悪く見えている可能性。
- FP 12件中5件が真の誤検知（トラップ B26/B52、スパイク B30、死亡時の青バツ B31、補間ゴースト）。7件は青木がアイコンありと判定（GT欠落の疑い）。

## やること
1. **②閾値未満FNの救済**: `union_c15` のFN 137件のうち②を対象に、候補救済（閾値緩和・temporal prior・YOLO候補の信頼度活用）を測定つきで試す。採用は軌跡3点セット（Precision低下なし）で判定する。
2. **設置物・死亡マーカーの除外**: トラップ／スパイク／死亡時の青バツへの反応を落とす負テンプレートまたは除外ガードを実装し、B26/B30/B31/B52 相当のケースで消えることと、本物の検出を落とさないことを測る。過去の `detector-neg-r1`（円形マスク照合では分布が重なり不成立）の教訓を踏まえ、同じ方式の繰り返しはしない。
3. **GT監査リスト作成**: SW/FPで青木が予測に同意したケース（SW 11件・FP 7件）を、フレーム画像とGT・予測の対照表として一覧化する。GT修正自体は青木の確定を待つ（勝手に書き換えない）。修正候補ごとに、直した場合のCL-R/CL-Pへの影響見込みを添える。
4. 測定は dev確定130・H43・5秒格子で段階2 `union_c15` と同条件の前後比較。`test_sealed` は調整に使わない。
5. 対象テストを実行し、新規失敗がないことを確認する。ブランチは `task/accuracy-stage2-r1` の上か `main` から新規に切り、理由をレポートに書く。マージ・push・PR化はしない。

## 制約
- 本番既定 `yolo_enabled: false` は変えない（有効化は別判断）。
- `valorant-replay-v5` ツリーと未コミットファイル（`deck.py` 等）に触らない。
- 長時間の単一プロセスを無言で回さない。各評価は15分以内を目安に分割する。
- 秘密情報を受け取らない・書かない・保存しない。

---

# 完了レポート（accuracy-stage2b）

- **タスクID / ブランチ**: `accuracy-stage2b` / `task/accuracy-stage2b`
- **ベースブランチ選定理由**: 未マージの `task/accuracy-stage2-r1` 先端 `67180df` から新規作成した。`union_c15` および YOLO ONNX 3 クラス検出器配線（`vreplay/agents.py` / `vreplay/tactics.py` / `tools/agents_eval.py` / `config/default.yaml`）が `task/accuracy-stage2-r1` 上にのみ存在するため、`union_c15` と同条件の前後比較および 3 クラス推論の `ability_other` / `yolo_conf` 活用を直接実装・測定できることを理由に選定した（`main` は段階 1 までで YOLO 配線未統合）。
- **対象ファイル（変更・追加）**:
  - `vreplay/agents.py`: `_find_icons_yolo_objects`、`yolo_ability_conf` / `yolo_ability_dist` / `yolo_ability_max_score` による設置物除外ガード（`reason="yolo_ability"`）および `near_ability` 偽重なり抑止、`_is_spike_icon` / `spike_guard`（`reason="spike"`）、`yolo_crowded_only`（`union` 偽 `crowded` 解消）、`yolo_rescue_conf` / `yolo_rescue_thr` / `yolo_rescue_margin` / `yolo_rescue_std`（段階 4b `tier="yolo_rescue"`）、`yolo_hi_margin_conf` / `yolo_hi_margin` / `yolo_hi_score`（高信頼 YOLO＋高顔スコア時 `margin` 緩和）を追加。
  - `vreplay/track.py`: `build()` 内の `finalize()`（L855）および `unknown_reasons`（L938）の死亡時刻境界を `t <= cut` から `t < cut` へ修正（L904 の生検出除去 `d[0] < cut` と整合）。
  - `vreplay/tactics.py`: `_agent_match_params` へ新規 12 キーを配線。
  - `tools/agents_eval.py`: `PARAM_KEYS` へ新規 12 キーを追加。
  - `config/default.yaml`: `tactics.agent_match` に採用 12 キーを追加。`agents.py` / `default.yaml` 側の検出段は **`yolo_enabled: false`・`margin_pair: false`・`spike_guard: false`（既定 OFF）により非 YOLO 本番経路の挙動を維持** し、推奨 YOLO 併用プリセット（`yolo_enabled: true, yolo_mode: "union", yolo_conf: 0.15, margin_pair: true, spike_guard: true`）をコメント明記。なお `vreplay/track.py` の死亡境界 `t < cut` 修正は生検出除去 `d[0] < cut` とのバグ整合修正として全経路（非 YOLO 経路含む）に適用される（§1 に非 YOLO `stage1_baseline` での前後比較を追記）。
  - `tests/test_accuracy_stage2b.py`: 新規オフライン単体テスト 6 件を追加。
  - `docs/tasks/accuracy-stage2b.md`: 本指示書＋完了レポート。
- **制約・データ分離遵守**:
  - `config/default.yaml` の `yolo_enabled: false` および `spike_guard: false` を維持（`tests/test_accuracy_stage2b.py::test_default_yaml_stage2b_wiring_and_yolo_disabled` で検証）。
  - `C:\Users\Aokki\programing\valorant-replay-v5`、未コミットファイル（`deck.py` 等）、`tests/fixtures/`、`config/kb/`、`C:\Users\Aokki\accuracy_stage0_work\confirmed_gt_dev_full130.json`（GT 本体）、`C:\Users\Aokki\accuracy_stage0_work\test_sealed` には一切触れていない（`test_sealed` は評価にも調整にも未使用）。
  - 秘密情報の読取・記述・保存なし。マージ・push・PR 作成は未実施。
- **作業用成果物（`C:\Users\Aokki\accuracy_stage2b_work\`）**:
  `eval_stage2b_item2.py`, `eval_stage2b_item1.py`, `eval_stage2b_full.py`, `build_gt_audit.py`, `item2_results.json`, `item1_batch_A.json`〜`D.json`, `full_eval_*.json`, `gt_audit_summary.json`, `gt_audit_viewer.html`, `gt_audit_images/`。

---

## 1. 総括前後比較（項目 1・項目 2・統合 vs `union_c15`・`stage1_baseline`）

`dev130` 確定 GT（130f / 1,136 配置）、`H43`（Raw 43f / 320 配置、Track 5f / 42 配置）、5 秒格子（5 相統合 130f・Phase-0 28f）、25 ラウンド従来指標（6 マップ `denom=7,433`）を段階 2 `union_c15` と同条件で比較した。

| 構成 | Raw Pos-R / Pos-P | Raw 重なり Pos-R | Raw CL-R / CL-P | Track TP/SW/FN/FP (`n_pred`) | Track CL-R (95%CI) | Track CL-P (95%CI) | 5s 5相 CL-R / CL-P | H43 Raw CL / Trk CL | 25R `det` / `any` / `whole` / `vis_1.0` |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---|
| `stage1_baseline` | 74.56% / 91.97% | 50.99% | 69.19% / 85.34% | 917/55/164/84 (1056) | 80.72% [78.33–82.91] | 86.84% [84.66–88.74] | 67.34% / 87.33% | 79.38/95.13 \| 83.33/100.0 | 80.26 / 92.00 / 32 / 87.90,96.94 |
| `union_c15` (基準) | 82.13% / 94.43% | 58.89% | 77.82% / 89.47% | 950/49/137/65 (1064) | 83.63% [81.36–85.66] | 89.29% [87.28–91.00] | 75.53% / 90.41% | 88.75/96.93 \| 85.71/100.0 | 85.08 / 92.84 / 32 / 92.33,97.33 |
| **項目 1 単体 (`item1_best`)** | **84.77%** / 94.60% | **60.87%** | 80.28% / 89.59% | 961/49/126/65 (1075) | 84.60% [82.38–86.58] | 89.40% [87.41–91.10] | 77.73% / 90.66% | 88.75/96.93 \| **88.10**/100.0 | **86.37 / 93.60 / 32 / 93.65,98.15** |
| **項目 2 単体 (`item2_only`)** | 82.13% / 95.50% | 58.89% | 77.99% / 90.69% | 955/**46**/135/**56** (1057) | 84.07% [81.82–86.08] | **90.35%** [88.42–91.99] | 75.70% / 91.10% | 88.75/**97.59** \| **88.10**/100.0 | 84.77 / 92.64 / 32 / 92.11,97.28 |
| **統合 (`stage2b_combined`)** | **84.68% / 95.63%** | **60.47%** | **80.37% / 90.76%** | **962/46/128/58** (1066) | **84.68%** [82.47–86.66] | **90.24%** [88.32–91.88] | **77.82% / 91.32%** | 88.75/**97.59** \| **88.10**/100.0 | 86.02 / 93.34 / **0** / 93.41,98.06 |

- **McNemar 検定（`dev130` Track CL、1,136 配置）**:
  - `item1_best` vs `union_c15`: `n10=2 / n01=13 (net +11)`, **`p_exact = 0.00739`**（`p_chi2_cc = 0.00982`）、vs `stage1_baseline`: `n10=7 / n01=51 (+44)`, `p_exact = 2.40e-09`
  - `item2_only` vs `union_c15`: `n10=5 / n01=10 (net +5)`, `p_exact = 0.3018`、vs `stage1_baseline`: `n10=9 / n01=47 (+38)`, `p_exact = 2.57e-07`
  - `stage2b_combined` vs `union_c15`: `n10=7 / n01=19 (net +12)`, **`p_exact = 0.02896`**、vs `stage1_baseline`: `n10=10 / n01=55 (+45)`, `p_exact = 1.18e-08`
- **5 秒格子 Phase-0 (`t%5==0`, 28f / 252 配置)**:
  - `union_c15`: `184/12/56/8` (`CL-R 73.02% / CL-P 90.20%`)
  - `item2_only`: `184/12/56/7` (`CL-R 73.02% / CL-P 90.64%`)
  - `item1_best`: `190/12/50/8` (`CL-R 75.40% / CL-P 90.48%`)
  - `stage2b_combined`: **`190/12/50/7`** (`CL-R 75.40% [69.72–80.31] / CL-P 90.91% [86.24–94.10]`, `+2.38pt / +0.71pt`)
- **3 項目の採用可否まとめ**:
  - **項目 1（②閾値未満 FN 救済）**: `yolo_crowded_only` + `yolo_rescue_*` + `yolo_hi_margin_*`（+ `margin_pair: true`）を **採用**（Track CL-R `83.63→84.60%`, CL-P `89.29→89.40%`, `p=0.00739`）。時系列 prior 緩和（Batch C）と `yolo_trust_conf` は **不採用**。
  - **項目 2（設置物・死亡境界・スパイク除外）**: `t < cut` 死亡境界統一・`yolo_ability_*` 設置物ガード・`spike_guard` を **採用**（Track CL-R `83.63→84.07%`, CL-P `89.29→90.35%`, FP `65→56`, SW `49→46`）。ただし `spike_guard` は非 YOLO 本番経路維持のため `default.yaml` 既定 `false`（YOLO 有効化時に `true`）。死亡バツ画素構造ガードは誤反応重複のため **不採用**。
  - **項目 3（GT 監査リスト）**: SW 11 件・FP 7 件（計 18 件）の比較表・画像・影響見込みを作成（GT 本体は未変更、一括修正見込み `+1.36pt CL-R / +1.69pt CL-P`）。
  - **統合 (`stage2b_combined`)**: Track CL-R `84.68%` (`+1.05pt`, `p=0.02896`) / CL-P `90.24%` (`+0.95pt`)、5s 5相 `77.82% / 91.32%`、H43 Raw `88.75/97.59`・Trk `88.10/100.0` で **採用水準**（本番既定 `yolo_enabled: false` 維持）。
- **非 YOLO 本番経路（`stage1_baseline`, `yolo_enabled: false`）に対する `vreplay/track.py` `t < cut` 修正の影響実測**:
  - `stage1_baseline`（キャッシュ済 Raw 検出は不変、H43 Raw `79.38% / 95.13%`）に `t < cut` を適用した前後比較（vs 表中の旧 `t <= cut` 値）:
    - `dev130` Track: `917/55/164/84 (1056)` `CL-R 80.72% / CL-P 86.84%` → **`917/55/164/83 (1055)` `CL-R 80.72% / CL-P 86.92% (+0.08pt)`**（死亡時刻ちょうどに出た `interp:hold` FP 1 件のみが消え、TP/SW/FN 不変）。
    - 5s 5相: `765/51/320/60` (`67.34% / 87.33%`、不変)、H43 Trk: `83.33% / 100.0%`（不変）。

---

## 2. 項目 1：②閾値未満 FN（87 件）の候補救済と採用可否

### 2.1 アブレーション結果（Batch A〜D、`union_c15` 基準）

注：`blind_cases_union_c15.json` の純 FN（`kind == "FN"`）のうち ② は **82 件**（`2:thr 44`, `2:flat 19`, `2:margin 10`, `2:filled 9`、うち 75 件に YOLO 候補あり）、7 分類 MECE 監査の FN 側 ② は **87 件**（SW 側の 5 件を含む）。

| 構成 | 追加設定 | Raw Pos-R/P | Raw CL-R/P | Track TP/SW/FN/FP | Track CL-R / CL-P | 5s 5相 CL-R / CL-P | H43 Raw / Trk CL | 判定（3点セット） |
|---|---|---:|---:|---:|---:|---:|---:|---|
| `union_c15` (基準) | — | 82.13 / 94.43 | 77.82 / 89.47 | 950/49/137/65 | 83.63 / 89.29 | 75.53 / 90.41 | 88.75/96.93 \| 85.71/100.0 | 基準 |
| `item1_1A_crowded` | `yolo_crowded_only=True` | 83.63 / 94.62 | 79.31 / 89.74 | 958/50/128/64 | 84.33 / 89.37 | 77.11 / 90.78 | 88.75/96.93 \| 88.10/100.0 | **採用**（全Precision増） |
| `item1_1B_rescue` | `1A + yolo_rescue(c>=0.55, thr>=0.50, m>=0.06)` | 84.60 / 94.68 | 80.11 / 89.66 | 961/49/126/65 | 84.60 / 89.40 | 77.55 / 90.73 | 88.75/96.93 \| 88.10/100.0 | **採用**（全Precision増） |
| `item1_1B_himargin` | `1A + yolo_hi_margin(c>=0.70, sc>=0.68, m>=0.02) + margin_pair` | 84.07 / 94.55 | 79.75 / 89.70 | 962/49/125/65 | 84.68 / 89.41 | 77.55 / 90.73 | 88.75/96.93 \| 88.10/100.0 | **採用**（全Precision増） |
| `item1_1B_trust65` | `1A + yolo_trust_conf=0.65` | 83.63 / 94.72 | 79.31 / 89.83 | 958/50/128/64 | 84.33 / 89.37 | 77.11 / 90.78 | 89.06/96.94 \| 88.10/100.0 | **不採用**（`1A` 比 Track 上乗せなし） |
| `item1_1C_temp_w55` | `agent_temporal(w=5.5, strong=0.62, b=0.08, r=0.07)` | 84.24 / 93.82 | 79.58 / 88.63 | 957/49/130/68 | 84.24 / **89.11** | 77.11 / **90.31** | 88.75/96.93 \| 85.71/**97.30** | **不採用**（1s/5s/H43 Precision 低下） |
| `item1_1C_temp_boost` | `agent_temporal(w=3.0, strong=0.62, b=0.09, r=0.08, mv=0.10)` | 83.98 / 93.99 | 79.31 / 88.77 | 958/49/129/63 | 84.33 / 89.53 | 76.76 / 90.46 | 88.75/96.93 \| 85.71/**97.30** | **不採用**（H43 CL-P 100→97.30 低下） |
| **`item1_best`** | **`1A + yolo_rescue + yolo_hi_margin + margin_pair`** | **84.77 / 94.60** | **80.28 / 89.59** | **961/49/126/65** | **84.60 / 89.40** | **77.73 / 90.66** | 88.75/96.93 \| **88.10/100.0** | **採用**（Precision 全増 +25R 改善） |

- **なぜ効いたか**:
  1. `yolo_crowded_only`: `union` モードで YOLO 候補の近傍 `1.0D` 以内に出る弱いテンプレート雑音（`ring < 0.45`）を重なりと誤認して `crowded_margin=0.10` が課されていた問題を解消した。
  2. `yolo_rescue_*` + `yolo_hi_margin_*`: YOLO 高信頼候補（`>= 0.55` / `>= 0.70`）に対してのみ `exclude=kept` 差や高顔スコア時 `margin` を緩和し、低信頼候補（`0.15..0.54`）や時系列 prior 緩和（Batch C）で起きる FP 増を回避した。なお `item1_1B_himargin` 単体（Track `962/49/125/65`）比で `item1_best` は Track TP が 1 件少ない（`961`）一方、Raw CL-R（`79.75→80.28%`）と 5s 5相 CL-R（`77.55→77.73%`）が優れる `yolo_rescue` 併用構成として選定した（`stage2b_combined` で Track TP も `962` へ回復）。
- **7 分類 MECE 監査の変化（`union_c15` → `item1_best`）**: Track FN ② が `87 → 69`（**-18 件**）、①+② 計 `95 → 77`。25R 従来指標も `det 85.08→86.37%`、`any 92.84→93.60%`、`vis_1.0 92.33/97.33→93.65/98.15%` とすべて改善（`whole=32` 維持）。

---

## 3. 項目 2：設置物・死亡マーカー・スパイク除外と採用可否

過去の `detector-neg-r1`（円形マスク CCOEFF / `TM_SQDIFF_NORMED` 照合ベースの負テンプレートは本物アイコンと分布が重なり不成立）を踏まえ、円形マスク照合を一切使わない **3 種類の独立ガード** を設計・検証した。

| 対象 | 手法と根拠 | アブレーション結果 (`dev130` Track / 5s / H43) | B26/B30/B31/B52 と本物保護 | 採用可否 |
|---|---|---|---|---|
| **B31 死亡境界 (`t < cut`)** | `vreplay/track.py` L855/L938 が `t <= cut` で、`d[0] < cut` と不整合だったため `t == death` に `interp:hold` が出ていたのを `t < cut` へ統一 | `union_c15` 比 FP `65→64` (`CL-P 89.29→89.37%`, `CL-R 83.63%` 維持)、5s/H43 劣化なし | **B31 (`sunset_r01_t29` T1:Neon `death=29.0`) 完全消滅**。既存 track テスト 94/94 合格 | **採用** |
| **B26/B52 トラップ (`yolo_ability`)** | 追加推論コストゼロで既存の `YO.detect_minimap_objects` が出力する `ability_other`（`conf>=0.50`, `dist<=0.85D`）を使い、近傍 `0.70D` に YOLO `agent` が無く `score < 0.75` の候補・検出を除外＋偽 `crowded` 抑止 | `item2_ab_c50_d85_m75_sp`: Track `955/46/135/56` (`CL-R 84.07%`, **`CL-P 90.35%`**)、5s `75.70/91.10`、H43 Trk **`88.10/100.0`** (`c45` 同値、`d80_m72` は B52 取りこぼしで劣後) | **B26 トラップ誤検知消滅**（Chamber 本人 `(0.859,0.516)` に再接続）、**B52 トラップ SW 消滅**（Sova 誤マッチ除去）。高スコア本物 (`>=0.75`)・YOLO `agent` 近接は保護 | **採用** |
| **B30 スパイク (`spike_guard`)** | `_is_spike_icon`: 中心円（`0.45D`）内の金/琥珀画素（`H∈[15,35], S≥100, V≥150`）率 `≥0.20` かつチーム色・黄リング `<0.05` | 上記 `item2_ab_c50_d85_m75_sp` に組み込み、本物脱落ゼロを確認 | B30 スパイク位置 `(0.220, 0.482)` で `gold=0.294, ring=0.00/0.00/0.01` を確実に弾き、かつ予測 Fade `(0.203, 0.609)` を保持。**dev130 全 TP 862 件・H43 全 GT 320 件で誤反応 0 件** | **採用** |
| *(比較)* 死亡バツ画素構造ガード | 対角アーム（45°/135°）と直交軸（0°/90°）のシアン/赤占有率差による判定 | 事前分布計測で B31 (`diag=0.521, diff=0.083`) に対し dev130 TP 10 件（Raze/Neon/Astra 等の青赤髪・服）が `diag=0.35..0.90, diff=0.16..0.33` で重なり、かつ B31 等 4 件はいずれも `interp:hold` 由来で `t < cut` 側が本丸と判明 | — | **不採用** |

- **B30 (`sunset_r07_t29`) の事実関係補足**: `union_c15` 自体も予測側は実アイコン位置 `(0.203, 0.609)` に Fade (`score=0.83`) を正しく出力しており、B30 の FN 判定は現行 GT 側が Fade をスパイク位置 `(0.220, 0.482)` に置いていたことに起因する（`build_gt_audit` でも青木判定 `wrong_pos / スパイクで後検知` と整合）。ただし将来スパイク位置が候補化された場合の防衛として `_is_spike_icon` を実装・検証した。

---

## 4. 統合構成 (`stage2b_combined`) の 7 分類・Precision 損失・25R 詳細

### 4.1 7 分類 MECE 監査（`dev130` 1 秒格子）

| 分類 | Raw FN (`union_c15`→`item1`→`item2`→`combined`) | Raw FP (`union_c15`→`item1`→`item2`→`combined`) | Track FN (`union_c15`→`item1`→`item2`→`combined`) | Track FP (`union_c15`→`item1`→`item2`→`combined`) |
|---|---:|---:|---:|---:|
| ① 候補なし | 22 → 23 → 21 → 23 | 27 → 25 → 22 → **21** | 8 → 8 → 7 → **7** | 18 → 18 → 17 → **17** |
| ② 閾値未満 | 143 → **104** → 144 → **105** | 9 → 9 → 5 → **5** | 87 → **69** → 87 → **69** | 5 → 6 → 2 → **3** |
| ③ NMS落ち | 27 → 31 → 27 → 31 | 10 → 10 → 12 → 11 | 12 → 14 → 11 → 13 | 10 → 10 → 9 → **9** |
| ④ 静止模様除外落ち | 4 → 7 → 4 → 7 | 9 → 11 → 5 → **7** | 3 → 3 → 2 → 3 | 8 → 7 → 5 → **4** |
| ⑤ 追跡ゲート／prior落ち | 0 → 0 → 0 → 0 | 0 → 0 → 0 → 0 | 9 → 11 → 9 → 14 | 0 → 0 → 0 → 0 |
| ⑥ ID取り違え | 56 → 59 → 54 → 57 | 49 → 51 → 47 → 49 | 48 → 50 → 47 → 49 | 44 → 44 → 42 → **42** |
| ⑦ 補間・後埋め位置ずれ | 0 → 0 → 0 → 0 | 0 → 0 → 0 → 0 | 19 → 20 → 18 → 19 | 29 → 29 → 27 → 29 |
| **合計** | **252 → 224 → 250 → 223** | **104 → 106 → 91 → 93** | **186 → 175 → 181 → 174** | **114 → 114 → 102 → 104** |
| **①+② 検出側計** | **165 → 127 → 165 → 128** | — | **95 → 77 → 94 → 76** | — |

- **Track FN ⑤（追跡ゲート／prior 落ち `9 → 14`, +5 件）の内訳診断**:
  - Raw では正しく一致しているが Track で落ちた 14 件を `union_c15` / `item1_best` / `item2_only` と照合した結果は以下の 4 群（増分 +5 件は Raw 新規救済点やトラップ除去後の孤立点が `drop_lone_weak` へ移行・分類されたもので、Track FN 合計は `186→174 (-12)` へ減少している。なお各孤立点のフレーム画像目視確認までは未実施）：
    1. **基準から継続（4 件）**: `split_r02_t20` T1:Raze, `split_r05_t05` T1:Omen, `haven_r05_t24` T2:Sova, `split_r02_t28` T2:Yoru（全 4 構成で Raw 検出・Track 落ち）。
    2. **項目 1 の Raw 新規救済に伴う ②→⑤ 区分移動（4 件）**: `haven_r08_t30` T1:Chamber/Sova, `sunset_r04_t00` T2:Neon (`yolo_rescue`), `split_r06_t07` T1:Omen (`yolo_rescue`)。`union_c15` では Raw 段階の ②閾値未満だった点が生検出に加わったものの、前後に連続点が無いため追跡の `drop_lone_weak` で落ちた（②→⑤ へ分類が移っただけで全体 Track FN は `186→174 (-12)` と純減）。
    3. **項目 1 での連鎖変化（2 件）**: `sunset_r04_t04` T2:Omen (`gray`), `split_r02_t15` T2:Omen (`yolo_rescue`)。
    4. **項目 2 の近傍除去に伴う孤立化（4 件）**: `lotus_r05_t28/29/30` T2:Chamber（3 連）, `split_r15_t13` T2:Omen（`item2_only` と同傾向）。周辺フレームの弱い誤候補・トラップ近接候補が落ちたことで当該点が孤立扱いになった。

### 4.2 Track Precision 損失 kind 別内訳（`tol=1.0D`、`dev130` 1 秒格子）

| 構成 | 総予測 / TP / SW / Ghost | Pos損失 / CL損失 | `det` (件数 / Ghost / 率) | `interp:hold` (件数 / Ghost / 率) | `interp:interp_between` (件数 / Ghost / 率) |
|---|---:|---:|---:|---:|---:|
| `union_c15` | 1064 / 950 / 49 / 65 | 6.11pt / 10.71pt | 947 / 41 / 4.33% | 37 / 10 / 27.03% | 78 / 14 / 17.95% |
| `item1_best` | 1075 / 961 / 49 / 65 | 6.05pt / 10.60pt | 971 / 41 / 4.22% | 30 / 10 / 33.33% | 72 / 14 / 19.44% |
| `item2_only` | 1057 / 955 / 46 / 56 | 5.30pt / 9.65pt | 940 / 33 / 3.51% | 38 / 13 / 34.21% | 77 / 10 / 12.99% |
| **`stage2b_combined`** | **1066 / 962 / 46 / 58** | **5.44pt / 9.76pt** | **960 / 33 / 3.44%** | 33 / 14 / 42.42% | 71 / 11 / 15.49% |

### 4.3 25 ラウンド従来指標（6 マップ `denom=7,433`、`test_sealed` GT 非参照）

| 構成 | `det%` | `any%` | `whole` | `miss_start` / `mid` / `end` | `vis_0.5` (`det` / `any`) | `vis_1.0` (`det` / `any`) |
|---|---:|---:|---:|---:|---:|---:|
| `union_c15` | 85.08% (6324) | 92.84% (6901) | 32 | 221 / 125 / 154 | 90.87% / 97.03% | 92.33% / 97.33% |
| `item1_best` | **86.37%** (6420) | **93.60%** (6957) | 32 | 202 / 118 / 124 | **92.24% / 97.79%** | **93.65% / 98.15%** |
| `item2_only` | 84.77% (6301) | 92.64% (6886) | 32 | 244 / 118 / 153 | 90.62% / 96.99% | 92.11% / 97.28% |
| **`stage2b_combined`** | **86.02%** (6394) | **93.34%** (6938) | **0** *(2点連結による)* | 241 / 118 / 136 | **91.96% / 97.73%** | **93.41% / 98.06%** |

- **`whole=32→0` の診断（`ascent` R14 `(2, 'Omen')`、`test_sealed` GT 非参照）**:
  - **定義**: `whole`（`miss_whole`）は `tools/track_coverage.py::_score_round` において、`trk.get(key)` が空（ラウンド 0〜31 秒で 1 点も軌跡が出力されない）のときに生存フレーム数 `len(alive_ts)` を加算する指標。
  - **発生箇所と 4 構成の比較**（`C:\Users\Aokki\accuracy_stage2b_work\diag_whole_r14.json`）: `dev` 4 マップでは全 4 構成とも `whole=0`、6 マップ中 `union_c15` / `item1_best` / `item2_only` で `whole=32` となっていたのは `ascent` R14 の `T2:Omen` のみだった：
    - `union_c15`: Raw `0` 点 → Track `0` 点（`miss_whole=32`）。
    - `item1_best`: 項目 1（`yolo_rescue`）が `t=27` `(0.3406, 0.3914, score=0.51)` の **1 点のみ**救済したが、単独 1 点のため `TR.build` で `no_valid_chain` となり Track `0` 点（`miss_whole=32`）。
    - `item2_only`: 項目 2 により `t=18` `(0.2344, 0.3684, score=0.58)` の **1 点のみ**が出現したが、こちらも単独 1 点のため `no_valid_chain` で Track `0` 点（`miss_whole=32`）。
    - **`stage2b_combined`**: 項目 2 由来の `t=18` と項目 1 由来の `t=27` の **2 点（`raw_n=2`）が同時に揃った** ことで、`TR.build` の `rescue_missing` 第 2 段（`rescued=2`）で両点が連結され、`t=17, 18` `(0.2344, 0.3684)` と `t=27, 28, 29` `(0.3406, 0.3914)` の **5 点の軌跡が生成** された（残余の未到達区間 27 フレームは `miss_start=17 / miss_mid=8 / miss_end=2` へ再分類され、`miss_whole=32→0`）。
  - **良否判定（根拠つき結論）**: **良い変化（本物の救済）** と判定する。`t=27, 28, 29` の軌跡位置 `(0.3406, 0.3914)` は既存の `openings_mass.json` `saved_trk`（`t=27..29` で `(0.3375, 0.3947)`〜`(0.3292, 0.3893)`）と **`0.106D` (`t=27`), `0.232D` (`t=28`), `0.271D` (`t=29`)** で精密に一致し、`ascent` R14 単ラウンドでも `det: 281→282 (+1)`, `any: 288→293 (+5)`, `vis_1.0: det 227→228 (+1) / any 227→230 (+3)` と真のカバレッジが向上している。なお、2 点のみ `rescued=2` による連結であるため見かけ上 `miss_whole=32` が `miss_start/mid/end=17/8/2` に振り替わった側面はあるが、新規の誤位置・暴走は起きていない。

---

## 5. 項目 3：GT 監査リスト（SW 11 件・FP 7 件、GT 本体未変更）

青木ブラインド判定で `ok`（予測側同意）となった **SW 11 件・FP 7 件（計 18 件）** について、元フレーム画像・GT・予測・同一フレーム内 GT 重複有無を一覧化した。**`confirmed_gt_dev_full130.json` は一切変更していない**。
一覧比較ビューア: `C:\Users\Aokki\accuracy_stage2b_work\gt_audit_viewer.html`（比較 PNG 群: `C:\Users\Aokki\accuracy_stage2b_work\gt_audit_images\`）。

### 5.1 累積影響見込み（メモリ内シミュレーション）

| 基準モデル | 修正範囲 | `n_gt` | TP / SW / FN / FP | Track CL-R (増分) | Track CL-P (増分) |
|---|---|---:|---|---:|---:|
| `union_c15` *(段階2公式)* | 現状 GT | 1,136 | 950 / 49 / 137 / 65 | 83.63% | 89.29% |
| `union_c15` + `t<cut` | 現状 GT | 1,136 | 950 / 49 / 137 / 64 | 83.63% | 89.37% |
| `union_c15` + `t<cut` | SW 11 件修正 | 1,136 | 961 / 38 / 137 / 64 | 84.60% (+0.97pt) | 90.40% (+1.03pt) |
| `union_c15` + `t<cut` | FP 7 件修正 | 1,139 | 957 / 47 / 135 / 59 | 84.02% (+0.39pt) | 90.03% (+0.66pt) |
| `union_c15` + `t<cut` | **18 件一括修正** | 1,139 | 968 / 36 / 135 / 59 | **84.99%** (+1.36pt) | **91.06%** (+1.69pt) |
| **`stage2b_combined`** | 現状 GT | 1,136 | 962 / 46 / 128 / 58 | 84.68% | 90.24% |
| **`stage2b_combined`** | SW 11 件修正 | 1,136 | 973 / 35 / 128 / 58 | 85.65% (+0.97pt) | 91.28% (+1.04pt) |
| **`stage2b_combined`** | FP 7 件修正 | 1,139 | 969 / 44 / 126 / 53 | 85.07% (+0.39pt) | 90.90% (+0.66pt) |
| **`stage2b_combined`** | **18 件一括修正** | 1,139 | 980 / 33 / 126 / 53 | **86.04%** (+1.36pt) | **91.93%** (+1.69pt) |

*(注：`union_c15` 公式値 `CL-P 89.29%` 基準では各行の `CL-P` 増分はさらに +0.08pt 見込みとなる。)*

### 5.2 個別対照表（全 18 件）

| ID | 種別 | `frame_id` | 現行 GT | 予測 (`union_c15`, 青木同意) | 修正候補・GT同選手有無 | 個別影響 `u15` (`ΔCL-R/P`) | 個別影響 `stage2b` (`ΔCL-R/P`) | 画像パス (`src` / 比較図 `cmp`) |
|---|---|---|---|---|---|---:|---:|---|
| **B02** | SW | `sunset_r07_t31` | T2:Chamber `(0.292,0.628)` | T2:Fade `(0.291,0.628, s=0.83)` | ID誤り（GT Fade `(0.220,0.482)` がスパイク位置に滞留、B30/B71 と連動） | +0.08 / +0.09 | +0.09 / +0.10 | [r07_t31.png](file:///C:/Users/Aokki/det2_work/vod/sunset/frames/r07_t31.png) / [B02](file:///C:/Users/Aokki/accuracy_stage2b_work/gt_audit_images/B02_sunset_r07_t31.png) |
| **B10** | SW | `haven_r14_t17` | T1:Sova `(0.202,0.695)` | T1:Chamber `(0.200,0.707, s=0.77)` | ID誤り（ペア入替要確認: GT Chamber `(0.292,0.752)`） | +0.08 / +0.09 | +0.09 / +0.10 | [r14_t17.png](file:///C:/Users/Aokki/r4_work/haven/frames/r14_t17.png) / [B10](file:///C:/Users/Aokki/accuracy_stage2b_work/gt_audit_images/B10_haven_r14_t17.png) |
| **B12** | SW | `split_r02_t12` | T1:Fade `(0.162,0.545)` | T1:Viper `(0.163,0.513, s=0.82)` | ID誤り（ペア入替要確認: GT Viper `(0.205,0.442)`） | +0.08 / +0.09 | +0.09 / +0.10 | [r02_t12.png](file:///C:/Users/Aokki/r4_work/split/frames/r02_t12.png) / [B12](file:///C:/Users/Aokki/accuracy_stage2b_work/gt_audit_images/B12_split_r02_t12.png) |
| **B14** | SW | `sunset_r01_t05` | T2:Neon `(0.358,0.658)` | T2:Kayo `(0.341,0.678, s=0.74)` | ID誤り（密集重なり、GT Kayo `(0.385,0.642)`） | +0.08 / +0.09 | +0.09 / +0.10 | [r01_t05.png](file:///C:/Users/Aokki/det2_work/vod/sunset/frames/r01_t05.png) / [B14](file:///C:/Users/Aokki/accuracy_stage2b_work/gt_audit_images/B14_sunset_r01_t05.png) |
| **B18** | SW | `lotus_r14_t19` | T1:Vyse `(0.572,0.485)` | T1:Viper `(0.572,0.487, s=0.84)` | ID誤り（ペア入替要確認: GT Viper `(0.782,0.425)`） | +0.08 / +0.09 | +0.09 / +0.10 | [r14_t19.png](file:///C:/Users/Aokki/r4_work/lotus/frames/r14_t19.png) / [B18](file:///C:/Users/Aokki/accuracy_stage2b_work/gt_audit_images/B18_lotus_r14_t19.png) |
| **B27** | SW | `split_r06_t25` | T1:Fade `(0.295,0.648)` | T1:Raze `(0.300,0.648, s=0.75)` | ID誤り（B33 と相互ペア入替: GT Raze `(0.244,0.619)`） | +0.08 / +0.09 | +0.09 / +0.10 | [r06_t25.png](file:///C:/Users/Aokki/r4_work/split/frames/r06_t25.png) / [B27](file:///C:/Users/Aokki/accuracy_stage2b_work/gt_audit_images/B27_split_r06_t25.png) |
| **B33** | SW | `split_r06_t25` | T1:Raze `(0.244,0.619)` | T1:Fade `(0.256,0.612, s=0.90)` | ID誤り（B27 と相互ペア入替: GT Fade `(0.295,0.648)`） | +0.08 / +0.09 | +0.09 / +0.10 | [r06_t25.png](file:///C:/Users/Aokki/r4_work/split/frames/r06_t25.png) / [B33](file:///C:/Users/Aokki/accuracy_stage2b_work/gt_audit_images/B33_split_r06_t25.png) |
| **B48** | SW | `split_r01_t26` | T1:Omen `(0.232,0.522)` | T1:Viper `(0.231,0.536, s=0.83)` | ID誤り（ペア入替要確認: GT Viper `(0.195,0.518)`） | +0.08 / +0.09 | +0.09 / +0.10 | [r01_t26.png](file:///C:/Users/Aokki/r4_work/split/frames/r01_t26.png) / [B48](file:///C:/Users/Aokki/accuracy_stage2b_work/gt_audit_images/B48_split_r01_t26.png) |
| **B49** | SW | `lotus_r05_t29` | T1:Fade `(0.344,0.614)` | T1:Neon `(0.344,0.602, s=0.71)` | ID誤り（ペア入替要確認: GT Neon `(0.305,0.659)`） | +0.08 / +0.09 | +0.09 / +0.10 | [r05_t29.png](file:///C:/Users/Aokki/r4_work/lotus/frames/r05_t29.png) / [B49](file:///C:/Users/Aokki/accuracy_stage2b_work/gt_audit_images/B49_lotus_r05_t29.png) |
| **B50** | SW | `sunset_r01_t15` | T2:Kayo `(0.215,0.592)` | T2:Neon `(0.188,0.572, s=0.58)` | ID誤り（密集重なり、GT Neon `(0.190,0.622)`） | +0.08 / +0.09 | +0.09 / +0.10 | [r01_t15.png](file:///C:/Users/Aokki/det2_work/vod/sunset/frames/r01_t15.png) / [B50](file:///C:/Users/Aokki/accuracy_stage2b_work/gt_audit_images/B50_sunset_r01_t15.png) |
| **B57** | SW | `split_r02_t20` | T2:Yoru `(0.262,0.372)` | T2:Viper `(0.253,0.365, s=0.69)` | ID誤り（ペア入替要確認: GT Viper `(0.272,0.305)`） | +0.08 / +0.09 | +0.09 / +0.10 | [r02_t20.png](file:///C:/Users/Aokki/r4_work/split/frames/r02_t20.png) / [B57](file:///C:/Users/Aokki/accuracy_stage2b_work/gt_audit_images/B57_split_r02_t20.png) |
| **B15** | FP | `sunset_r01_t18` | None *(近傍Chamber 0.095D)* | T1:Neon `(0.319,0.497, s=0.77)` | **GT 欠落**（GT T1 は 4 人、Neon 未登録・重なり） | +0.01 / +0.09 | +0.02 / +0.10 | [r01_t18.png](file:///C:/Users/Aokki/det2_work/vod/sunset/frames/r01_t18.png) / [B15](file:///C:/Users/Aokki/accuracy_stage2b_work/gt_audit_images/B15_sunset_r01_t18.png) |
| **B17** | FP | `haven_r14_t27` | None *(近傍Omen 1.257D)* | T1:Sova `(0.403,0.753, s=0.65)` | **GT 位置/ID 誤り疑い**（GT T1 5人済、Sova は `(0.262,0.735)`） | +0.08 / +0.09 | +0.09 / +0.10 | [r14_t27.png](file:///C:/Users/Aokki/r4_work/haven/frames/r14_t27.png) / [B17](file:///C:/Users/Aokki/accuracy_stage2b_work/gt_audit_images/B17_haven_r14_t27.png) |
| **B29** | FP | `haven_r14_t19` | None *(近傍Neon 0.627D)* | T2:Sova `(0.317,0.419, s=0.50)` | **GT 欠落**（GT T2 は 4 人、Sova 未登録・重なり） | +0.01 / +0.09 | +0.02 / +0.10 | [r14_t19.png](file:///C:/Users/Aokki/r4_work/haven/frames/r14_t19.png) / [B29](file:///C:/Users/Aokki/accuracy_stage2b_work/gt_audit_images/B29_haven_r14_t19.png) |
| **B32** | FP | `haven_r14_t14` | None *(近傍Neon 0.645D)* | T1:Sova `(0.478,0.747, s=0.61)` | **GT 位置/ID 誤り疑い**（GT T1 5人済、Sova は `(0.195,0.678)`） | +0.08 / +0.09 | +0.09 / +0.10 | [r14_t14.png](file:///C:/Users/Aokki/r4_work/haven/frames/r14_t14.png) / [B32](file:///C:/Users/Aokki/accuracy_stage2b_work/gt_audit_images/B32_haven_r14_t14.png) |
| **B39** | FP | `sunset_r01_t05` | None *(近傍Neon 1.557D)* | T2:Chamber `(0.297,0.632, s=0.74)` | **GT 位置/ID 誤り疑い**（GT T2 5人済、Chamber は `(0.368,0.635)`） | +0.08 / +0.09 | +0.09 / +0.10 | [r01_t05.png](file:///C:/Users/Aokki/det2_work/vod/sunset/frames/r01_t05.png) / [B39](file:///C:/Users/Aokki/accuracy_stage2b_work/gt_audit_images/B39_sunset_r01_t05.png) |
| **B60** | FP | `lotus_r14_t04` | None *(近傍Raze 0.383D)* | T2:Fade `(0.662,0.668, s=0.72)` | **GT 欠落**（GT T2 は 4 人、Fade 未登録・重なり） | +0.01 / +0.09 | +0.02 / +0.10 | [r14_t04.png](file:///C:/Users/Aokki/r4_work/lotus/frames/r14_t04.png) / [B60](file:///C:/Users/Aokki/accuracy_stage2b_work/gt_audit_images/B60_lotus_r14_t04.png) |
| **B71** | FP | `sunset_r07_t29` | None *(近傍Chamber 3.736D)* | T2:Chamber `(0.353,0.678, s=0.79)` | **GT 位置誤り連動**（GT Chamber `(0.205,0.618)` は実 Fade、Fade `(0.220,0.482)` はスパイク＝B30） | +0.08 / +0.09 | +0.09 / +0.10 | [r07_t29.png](file:///C:/Users/Aokki/det2_work/vod/sunset/frames/r07_t29.png) / [B71](file:///C:/Users/Aokki/accuracy_stage2b_work/gt_audit_images/B71_sunset_r07_t29.png) |

*(補足・参考)* FN のうち青木が `ok` 以外と判定した 5 件（B16 `split_r15_t15` wrong_agent「チーム2 ナオン」、B30 `sunset_r07_t29` wrong_pos「スパイクで後検知」、B41 `split_r15_t22` wrong_agent「ネオンが近くにいるが、フェイド」、B42 `split_r05_t12` wrong_pos「少し上にレイズがいる」、B66 `lotus_r05_t04` wrong_pos「もう少し左にオーメンがいる」）の比較画像も `C:\Users\Aokki\accuracy_stage2b_work\gt_audit_images\` に保存済み。

---

## 6. テスト結果・ブランチ先端・レビュー結果

- **オフライン対象テスト結果**（24 ファイル、`python -m pytest -x -q ...`）:
  `tests/test_accuracy_stage2b.py`, `tests/test_accuracy_stage2.py`, `tests/test_accuracy_stage1.py`, `tests/test_accuracy_stage0.py`, `tests/test_yolo_onnx.py`, `tests/test_agents.py`, `tests/test_agents_eval.py`, `tests/test_tactics.py`, `tests/test_temporal.py`, `tests/test_track.py`, `tests/test_track_coverage_r1.py`, `tests/test_track_coverage_r3.py`, `tests/test_track_fix1.py`, `tests/test_track_fix4.py`, `tests/test_track_fix5.py`, `tests/test_track_guard.py`, `tests/test_track_jump_split.py`, `tests/test_track_measure_r1.py`, `tests/test_track_metrics.py`, `tests/test_track_walls.py`, `tests/test_det_quality_r2.py`, `tests/test_backfill.py`, `tests/test_color_by_round.py`, `tests/test_eval_all.py`
  → **239 passed, 0 failed in 59.79s**（新規 `tests/test_accuracy_stage2b.py` 6 件含む、レビュー2周目修正後の再実行結果）。
- **ブランチ状態**: `task/accuracy-stage2b`（ベース `task/accuracy-stage2-r1` `67180df`、マージ・push・PR 未実施）。
  - `0b69ceb`: 初回実装・評価・GT監査リスト作成
  - `8b2bb4d`: レビュー1周目指摘修正（`spike_guard` 既定 OFF 化・テスト強化）
  - `a1ab829`: `whole=32→0` 診断・FN⑤内訳追記と文書最終化
  - `228b119`: レビュー2周目指摘修正（非 YOLO 影響実測追記・`unknown_reasons` 検証強化）
  - 本コミット: レビュー3周目承認反映と最終確定
- **レビュー結果（別モデル：`Claude Sonnet`、`claude -p --model sonnet`）**:
  - **1 周目（`review_r1_out.txt`）**: 判定 **「直してからマージ」**
    - 必ず直すこと 3 件をすべて修正・検証してコミット `8b2bb4d` に反映：
      1. `config/default.yaml`: `spike_guard: false` 化（非 YOLO 本番経路への影響ゼロ維持）および推奨 YOLO 併用プリセットコメント明記。
      2. `tests/test_accuracy_stage2b.py::test_spike_guard_excludes_gold_spike_and_preserves_team_icons`: `spike_guard=False` で `(170,170)` Sova が検出され、`True` で `reason=="spike"` 落ちする対比検証へ強化。
      3. `tests/test_accuracy_stage2b.py::test_yolo_crowded_only_avoids_false_crowded_from_weak_template_noise`: `False` で `reason=="margin"` 落ち、`True` で救済（`overlap=False`）、YOLO 2 候補時は `True` でも `crowded_margin` 適用・`overlap=True` となる対比検証へ強化。
    - できれば直すこと 3 件（`margin_pair: true` 含む推奨プリセット明記、`whole=32→0` の診断追記、Track FN ⑤ `9→14` の内訳追記）もすべて本書および `config/default.yaml` に反映。
  - **2 周目（`review_r2_out.txt`）**: 判定 **「直してからマージ」**
    - 必ず直すこと 2 件を修正・再測定・再テストしてコミット `228b119` に反映：
      1. `vreplay/track.py` の `t < cut` 修正が非 YOLO 本番経路にも効く点をレポートへ明記し、`stage1_baseline`（`yolo_enabled: false`）での前後比較実測値（Track CL-R `80.72%` 維持、FP `84→83`, CL-P `86.84→86.92%`、5s/H43 不変）を §1 へ追記。
      2. `tests/test_accuracy_stage2b.py::test_track_death_boundary_no_hold_at_exact_death_time` に、全生存期間でチェーン非成立となる `(2, "Sova")`（`t=129.0` ちょうどにのみ検出）を追加し、`unknown_reasons` に `28.0: "no_valid_chain"` が入り `29.0` が入らないこと（`vreplay/track.py:938`）を直接検証。
    - できれば直すこと（`whole=0 *(2点連結による)*` 表注記、FN ⑤目視未実施の明記）も反映。
  - **3 周目（`review_r3_out.txt`）**: 判定 **「マージしてよい」**（必ず直すこと：なし。できれば直すことの `item1_best` 選定理由を §2.1 へ 1 行追記して最終確定）。
