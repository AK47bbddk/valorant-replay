# accuracy-stage3b-3: 軽量アイコン分類器の本線統合と採用判定

Argon相談: 不可（Muse許可なし）

指示書:
- 元指示書: `C:\Users\Aokki\accuracy_stage3b_work\accuracy-stage3b-3.md`
- 再開指示書: `C:\Users\Aokki\accuracy_stage3b_work\accuracy-stage3b-3-resume.md`
- 接続設計回答: `C:\Users\Aokki\accuracy_stage3b_work\neon-consult-3b-merge.md`

---

# 完了レポート（accuracy-stage3b-3）— **厳密採用判定: 不採用（境界未達: +1.4965pt < +1.5000pt、既定 OFF 維持でクローズ）**

> **判定要旨**: 事前固定基準「5秒格子 CL-R +1.5pt 以上、CL-P 低下 0.3pt 以内、H43 劣化なし（後付け緩和なし）」を厳密適用した結果、`prod_default` 同条件比較（`w=0.30, T=0.685, yolo_only=True, min_yolo_conf=0.25, min_tmpl=0.15, min_prob=0.65`）で 5秒格子 CL-R は **`80.72% (917/1136) → 82.22% (934/1136)`**（McNemar `p_exact = 0.00948`, net `+17` 件）となり、**2 桁丸め表示差 `+1.50pt` に対し未丸め厳密差は `17/1136 = +1.4965pt`（+1.5000pt に 0.0035pt / 0.04 件不足）** だった。CL-P（`+0.24pt`）・H43（Raw `+0.63pt / +0.02pt`, Track `+2.38pt / ±0.00pt`）・25R（`det +0.80pt`, `whole 0→0`）はすべて改善したものの、事前基準への後付け緩和は行わず **厳密判定として「不採用」とし、本番既定は `icon_cls_enabled: false`（既定 OFF）のまま閉じる**。実装コード・既定 OFF 設定・テスト一式はブランチ `task/accuracy-stage3b-3` に保持している（マージ・push・PR 化は未実施）。

---

## 0. 引き継ぎ構成と再開実行の作業区別

本タスクは初回実行（2026-12-07 22:56〜2026-12-08 00:57、2時間タイムアウト停止）の未コミット実装・評価成果物を引き継ぎ、完了済み評価を再実行せず不足分のみを追加測定・修正して完結させた。

| 区分 | 対象ファイル・成果物 | 内容・状態 |
|---|---|---|
| **初回実行からの引き継ぎ（実装）** | `vreplay/icon_cls_onnx.py`（新規）, `vreplay/agents.py`, `tools/agents_eval.py` | 30クラス ONNX 推論（`D / 12.5` スケール正規化、`masked_softmax` チーム5体/試合10体2系統）、`AG.match` 融合・下限ゲート・`S_tmpl` 基準ガード（`bg_ok` / `over_cap` / `filter_static` / `filter_neg` / `yolo_ability_max_score`）、段階3a `face_candidates` 連携 |
| **初回実行からの引き継ぎ（評価・再実行なし）** | `C:\Users\Aokki\accuracy_stage3b_work\stage3b3_eval\` 内 `sweep1_weights.json`, `sweep2_gates.json`, `full_prod_default_off.json`, `full_prod_default_on.json`, `full_prod_default.json`, `full_comparison.json`, `configs/`, `cache_dets/` | 重み/温度/モード比較（11構成）、下限ゲート比較（7構成）、`bg_ok`/`over_cap` 修正後 `prod_default` フル比較（`dev130` Raw/1s/5s + McNemar + 7分類 MECE + visible_state + 5ペア + `H43` + `25R`） |
| **再開実行での修正・追加測定** | `vreplay/tactics.py`, `vreplay/agents.py`, `config/default.yaml`, `tests/test_accuracy_stage3b.py`, `PROMPT.md`, `README.md`, `timing_results.json` | 1) `vreplay/tactics.py`: `_agent_positions` / `_agent_tracks` に誤挿入されていた `am["icon_cls_enabled"] = False` を除去（`_face_warm_by_half` のみ `False` 維持）。<br>2) `config/default.yaml`: 測定済み値 `icon_cls_weight: 0.30` / `icon_cls_min_prob: 0.65` を反映（`icon_cls_enabled: false` 維持）。<br>3) `vreplay/agents.py`: レビュー 1 周目指摘に基づき `bg_ok` / `over_cap` を `_guard_cell()` へ統一し、OFF 時（または未適用候補）の `prior_bonus` 加算を完全維持しつつ ON 時のみ融合差分を除くよう修正（`full_prod_default.json` 評価は `prior=None` のため数値完全一致）。<br>4) `tests/test_accuracy_stage3b.py`: `_agent_positions` / `_agent_tracks` 伝播・`prior` 付き `bg_ok`/`over_cap` 等価性テストを追加し、`min_prob` ゲートテストの非空昇格確認を強化（計 11 件）。<br>5) `eval_stage3b3.py timing`: 処理時間影響（1T/4T・`TR.build`・Colab 1マップ換算）を新規実測。<br>6) オフラインテスト 14 ファイル再実行、別モデルレビュー、本レポート作成 |

*(注: `sweep1` / `sweep2` / `full_prod_default` の評価スクリプト `eval_stage3b3.py` は `BD.generate_detections` / `AG.match` を直接呼ぶため、`vreplay/tactics.py` の `_agent_positions` / `_agent_tracks` 配線修正による既存 JSON 数値への影響はない。)*

---

## 1. 変更ファイルと制約遵守

### 1.1 リポジトリ内の変更・追加ファイル

| ファイル | 種別 | 内容 |
|---|---|---|
| `vreplay/icon_cls_onnx.py` | 新規 | ONNX Runtime 30 クラスアイコン分類器推論（`resolve_model_path`, `load_session` [`intra_op_num_threads=1`], `extract_crops` [`D / target_diam_px` 正規化＋`BORDER_REPLICATE`], `predict_logits`, `masked_softmax`, `unmasked_softmax`）。未導入・ONNX 不在・推論失敗時は `None` を返し現行 CCOEFF へ完全復帰 |
| `vreplay/agents.py` | 変更 | `_guard_score` / `_guard_cell` 導入、`match()` へ `icon_cls_*` 引数追加（既定 OFF）、1バッチ ONNX 推論とロスターマスク 2 系統（1段目チーム5体/クロスチーム10体）、融合式・`icon_cls_min_tmpl`/`icon_cls_min_prob` 下限ゲート、`bg_ok`/`over_cap`/`filter_static`/`filter_neg`/`yolo_ability_max_score` の元スコア参照維持（`bg_ok`/`over_cap` は `prior_bonus` 維持＋融合差分のみ除去）、`det` と `face_candidates` への `tmpl_score`/`cls_prob` 記録 |
| `vreplay/tactics.py` | 変更 | `_agent_match_params` へ `icon_cls_*` 9 キーを配線。`_face_warm_by_half` のみ `icon_cls_enabled=False` を明示維持（色判定の退行防止） |
| `tools/agents_eval.py` | 変更 | `PARAM_KEYS` へ `icon_cls_*` 9 キーを追加 |
| `config/default.yaml` | 変更 | `tactics.agent_match` に `icon_cls_*` 9 キーを追加（**`icon_cls_enabled: false` 既定 OFF 維持**、測定選定値 `icon_cls_weight: 0.30` / `icon_cls_min_prob: 0.65`） |
| `tests/test_accuracy_stage3b.py` | 新規 | 既定 OFF 配線・ONNX 不在フォールバック完全等価・`extract_crops` RGB/スケール正規化・`masked_softmax` 正規化と未知 31 体目フォールバック・融合による逆転修正・下限ゲート（非空昇格＋遮断対照）・全ガード元スコア参照・`prior` 付き `bg_ok`/`over_cap` OFF 完全維持・段階 3a `face_candidates`→`TR.build` 連携・`_face_warm_by_half` 無効化・`_agent_positions`/`_agent_tracks` 伝播のオフライン単体テスト 11 件 |
| `PROMPT.md` / `README.md` | 変更 | 段階 3b-3 の統合内容・既定 OFF・判定結果を追記 |
| `docs/tasks/accuracy-stage3b-3.md` | 新規 | 本完了レポート |

### 1.2 制約・データ分離遵守
- **本番既定維持**: `icon_cls_enabled: false` を維持。既存の本番既定（`yolo_enabled: true`, `keep_unidentified: true`, `roster_snap: true`, `spike_guard: true` 等）も一切変更していない。
- **ONNX 非同梱**: `C:\Users\Aokki\accuracy_stage3b_work\models\icon_cls.onnx`（2,743,933 bytes）はリポジトリ外のまま配置し、コミットに含めていない。
- **非改変・非参照**: `confirmed_gt_dev_full130.json`（GT 本体）、`h43_human_confirmed.json`、`tests/fixtures/`、`config/kb/`、`C:\Users\Aokki\programing\valorant-replay-v5`、`vreplay/deck.py` / `deck_v3.py` には一切触れていない。`test_sealed` GT は調整にも判定にも一切使用していない。
- **運用規則**: Argon 相談なし。秘密情報の読取・記述・保存なし。マージ・push・PR 作成なし。

---

## 2. 融合重み・温度・モードおよび下限ゲートの測定根拠

### 2.1 融合重み・温度・適用範囲・モードの測定（`sweep1_weights.json`, 引き継ぎ成果物）

全候補に対し `dev130`（130f / 1,136 配置）と `H43`（Raw 43f / 320, Track 5f / 42）を `prod_default` 条件で計測した。共通設定は特に注記のない限り `mode="fusion", yolo_only=True, min_yolo_conf=0.25, min_tmpl=0.15, min_prob=None`。
*(注: `sweep1` / `sweep2` 実行時点は `vreplay/agents.py` の `bg_ok`/`over_cap` `S_tmpl` ガード修正前のため、`H43 Raw` に `over_cap` 発火による +1 FP が含まれる。修正後の確定値は §3 を参照。)*

| 構成ID | 重み `w` / 温度 `T` / 条件 | Raw CL-R / CL-P | 1s Track CL-R / CL-P (SW, FP) | 5s 5相 TP (`n_pred`) | 5s 5相 CL-R / CL-P (SW, FP, 5p) | H43 Raw CL-R / CL-P (`fp, sw`) | H43 Trk CL-R / CL-P |
|---|---|---:|---:|---:|---:|---:|---:|
| `baseline_off` | `icon_cls_enabled=False` | 78.35 / 90.63 | 87.24 / 90.26 (48, 59) | 917 (1005) | 80.72 / 91.24 (46, 42, 18) | 88.75 / 97.59 (6, 1) | 88.10 / 100.00 |
| **`fusion_w030_Tmeta`** | `w=0.30, T=meta(0.685)` | **80.37 / 90.85** | 88.38 / **90.53** (48, 57) | **934** (1021) | **82.22 / 91.48** (46, 41, 20) | 89.69 / 97.29 (7, 1) | 90.48 / 100.00 |
| `fusion_w040_Tmeta` | `w=0.40, T=meta(0.685)` | 80.19 / 90.38 | 88.38 / 90.53 (47, 58) | 932 (1025) | 82.04 / 90.93 (50, 43, 21) | 89.69 / 97.62 (6, 1) | 90.48 / 100.00 |
| `fusion_w050_Tmeta` | `w=0.50, T=meta(0.685)` | 80.28 / 90.48 | 88.56 / 90.39 (48, 59) | 931 (1023) | 81.95 / 91.01 (49, 43, 21) | 89.69 / 97.62 (6, 1) | 90.48 / 100.00 |
| `fusion_w060_Tmeta` | `w=0.60, T=meta(0.685)` | 80.28 / 90.48 | 88.56 / 90.31 (47, 61) | 931 (1023) | 81.95 / 91.01 (49, 43, 21) | 89.69 / 97.62 (6, 1) | 90.48 / 100.00 |
| `fusion_w070_Tmeta` | `w=0.70, T=meta(0.685)` | 80.11 / 90.55 | 88.64 / 90.31 (46, 62) | 933 (1024) | 82.13 / 91.11 (48, 43, 21) | 89.69 / 97.29 (6, 2) | 90.48 / 100.00 |
| `fusion_w030_T10` | `w=0.30, T=1.0` | 80.19 / 90.74 | 88.20 / 90.35 (48, 59) | 932 (1021) | 82.04 / 91.28 (47, 42, 20) | 89.38 / 97.28 (7, 1) | 90.48 / 100.00 |
| `fusion_w050_T10` | `w=0.50, T=1.0` | 79.93 / 90.53 | 88.38 / 90.37 (47, 60) | 930 (1019) | 81.87 / 91.27 (47, 42, 20) | 89.69 / 97.62 (6, 1) | **92.86** / 100.00 |
| `fusion_w070_T10` | `w=0.70, T=1.0` | 79.93 / 90.53 | 88.47 / 90.30 (48, 60) | 931 (1023) | 81.95 / 91.01 (51, 41, 21) | 89.38 / 97.61 (5, 2) | 90.48 / 100.00 |
| `fusion_w050_allcands` | `w=0.50, T=meta, yolo_only=False` | 80.46 / 91.40 | 89.17 / 90.77 (48, 55) | 940 (1023) | 82.75 / 91.89 (47, 36, 22) | 90.31 / **96.98** (7, 2) | 90.48 / 100.00 |
| `rescue_only_w050` | `mode="rescue_only", w=0.50` | 79.75 / 90.96 | 88.64 / 90.31 (47, 61) | 930 (1017) | 81.87 / 91.45 (44, 43, 18) | 89.06 / 97.60 (6, 1) | 88.10 / 100.00 |

- **重み・温度の選定理由**:
  - `yolo_only=True` 範囲では **`w=0.30, T=meta (0.685)`** が 5秒格子 CL-R (`82.22%`, `baseline_off` 比 `+17` 件) と 5秒格子 CL-P (`91.48%`, `+0.24pt`)、Raw (`80.37 / 90.85%`)、1s CL-P (`90.53%`) で最良だった。`w >= 0.40` では融合重みが強くなり 5秒格子 CL-P が `90.93〜91.11%` へやや低下し、`T=1.0`（未校正）も `T=0.685`（合成ホールドアウト校正値）を下回った。
  - `fusion_w050_allcands`（テンプレート候補にも分類器を適用）は `dev130` 5秒格子で `82.75 / 91.89%` を出したが、**H43 Raw CL-P が `97.59% → 96.98%`（`-0.61pt`, `sw 1→2`）へ劣化**し、トラップ・床などのテンプレート雑音候補を閉集合 softmax で偽昇格させるリスク（H43 劣化なし基準に抵触）が確認されたため不採用とし、`icon_cls_yolo_only: true` を維持した（注: `allcands` の値は `bg_ok`/`over_cap` 修正前の `sweep1` 計測値であり修正後の再測定は未実施だが、`sw` が `1→2` に増えているため仮に `over_cap` 1件分の FP が除かれても `289/297 = 97.31% < 97.59%` となる見込み）。
  - `rescue_only_w050` は 5秒格子 CL-R `81.87% (+1.15pt)` にとどまり不十分だったため `mode="fusion"` を採用した。

### 2.2 下限ゲート測定と `bg_ok` / `over_cap` ガード修正（`sweep2_gates.json`, 引き継ぎ成果物）

選定した `w=0.30, T=meta` の下で、テンプレート下限 `icon_cls_min_tmpl` と分類器確率下限 `icon_cls_min_prob` を比較した。

| 構成ID | `min_tmpl` | `min_prob` | Raw CL-R / CL-P | 1s Track CL-R / CL-P (SW, FP) | 5s 5相 CL-R / CL-P (SW, FP) | H43 Raw (`fp, sw`) |
|---|---:|---:|---:|---:|---:|---:|
| `gate_tmpl015_prob025` | 0.15 | 0.25 | 80.37 / 90.85 | 88.38 / 90.53 (48, 57) | 82.22 / 91.48 (46, 41) | 89.69 / 97.29 (7, 1) |
| `gate_tmpl015_prob035` | 0.15 | 0.35 | 80.37 / 90.85 | 88.38 / 90.53 (48, 57) | 82.22 / 91.48 (46, 41) | 89.69 / 97.29 (7, 1) |
| `gate_tmpl015_prob050` | 0.15 | 0.50 | 80.37 / 90.85 | 88.38 / 90.53 (48, 57) | 82.22 / 91.48 (46, 41) | 89.69 / 97.29 (7, 1) |
| **`gate_tmpl015_prob065`** | **0.15** | **0.65** | 80.37 / 90.85 | **88.47 / 90.62** (48, **56**) | 82.22 / 91.48 (46, 41) | 89.69 / 97.29 (7, 1) |
| `gate_tmpl020_probNone` | 0.20 | None | 80.37 / 90.85 | 88.38 / 90.53 (48, 57) | 82.22 / 91.48 (46, 41) | 89.69 / 97.29 (7, 1) |
| `gate_tmpl025_probNone` | 0.25 | None | 80.37 / 90.85 | 88.38 / 90.53 (48, 57) | 82.22 / 91.48 (46, 41) | 89.69 / 97.29 (7, 1) |
| `gate_tmplNone_probNone` | None | None | 80.37 / 90.85 | 88.38 / 90.53 (48, 57) | 82.22 / 91.48 (46, 41) | 89.69 / 97.29 (7, 1) |

- **`min_prob=0.65` の選定**: `min_yolo_conf=0.25` の YOLO 前段フィルタと `w=0.30`（`S_fused >= thr=0.58` を超えるには低テンプレート時に高確率が要る）により、`dev130` では `min_tmpl` 0.15〜0.25 の差は出なかったが、**`min_prob=0.65`** で 1s Track の FP が 1 件減少し（`57→56`）、1s CL-R `88.38% → 88.47%`・CL-P `90.53% → 90.62%` へ改善したため **`min_tmpl=0.15, min_prob=0.65`** を採用した（スパイク/トラップ等の非エージェント負例に対する安全弁として `min_tmpl=0.15` も維持）。
- **H43 `fp=7` の原因特定と `bg_ok` / `over_cap` ガード修正**: `sweep1`/`sweep2` 時の H43 Raw で `fp` が `6→7`（`97.59% → 97.29%`）となった要因を初回実行ログで確認したところ、`h43_sunset_r15_t000` で元テンプレートスコア `tmpl_score=0.602`（`cap_over=0.62` 未満）の候補が融合で `0.72` に上がり、`over_cap` 生存上限超過ガードを突破していた。これを受け `vreplay/agents.py` の `bg_ok()` と `over_cap()` を `S[i, j]` から **`S_tmpl[i, j]` 参照へ修正**し、修正後のフル比較（§3）で H43 Raw FP が `6` に戻り `89.38% / 97.61%` と無劣化・改善を確認した。

---

## 3. 本番既定 OFF vs ON 全体比較と採用判定（`full_prod_default.json`, 引き継ぎ成果物）

ガード修正後の `vreplay/agents.py` 上で、現行本番既定（`icon_cls_enabled: false`）と選定融合構成（`icon_cls_enabled: true, mode="fusion", w=0.30, T=meta(0.685), yolo_only=True, min_yolo_conf=0.25, min_tmpl=0.15, min_prob=0.65`）を同条件比較した。

### 3.1 全体評価表（`dev130` 1s/5s・`H43`・`25R`）

| 評価軸 | `prod_default` OFF（現行本番既定） | `prod_default` ON（`w=0.30, min_prob=0.65`） | 差分（ON − OFF） |
|---|---:|---:|---:|
| **dev130 Raw CL-R / CL-P** | 78.35% [75.86–80.64] (890/1136) / 90.63% [88.65–92.30] (890/982) | **80.37%** [77.96–82.58] (913/1136) / **90.85%** [88.90–92.48] (913/1005) | **+2.02pt** / +0.22pt (McNemar `p=6.62e-05`, net +23) |
| **dev130 Raw TP/SW/FN/FP (`n_pred`)** | 890 / 49 / 197 / 43 (982) | 913 / 48 / 175 / 44 (1005) | TP +23, SW -1, FN -22, FP +1 |
| **dev130 Raw Pos-R / Pos-P** | 82.66% / 95.62% | **84.60%** / 95.62% | +1.94pt / ±0.00pt |
| **dev130 1s Track CL-R / CL-P** | 87.24% [85.17–89.05] (991/1136) / 90.26% [88.36–91.87] (991/1098) | **88.47%** [86.48–90.20] (1005/1136) / **90.62%** [88.76–92.20] (1005/1109) | **+1.23pt** / +0.36pt (McNemar `p=0.03848`, net +14) |
| **dev130 1s Track TP/SW/FN/FP (`n_pred`)** | 991 / 48 / 97 / 59 (1098) | 1005 / 48 / 83 / 56 (1109) | TP +14, SW ±0, FN -14, FP -3 |
| **dev130 1s Track Pos-R / Pos-P** | 91.46% / 94.63% | **92.69%** / **94.95%** | +1.23pt / +0.32pt |
| **dev130 5s格子 5相 CL-R / CL-P** | 80.72% [78.33–82.91] (917/1136) / 91.24% [89.34–92.84] (917/1005) | **82.22%** [79.89–84.33] (934/1136) / **91.48%** [89.61–93.04] (934/1021) | **+1.50pt（厳密 +1.4965pt）** / +0.24pt (McNemar `p=0.00948`, net +17) |
| **dev130 5s格子 5相 TP/SW/FN/FP (`n_pred`)** | 917 / 46 / 173 / 42 (1005) | 934 / 46 / 156 / 41 (1021) | TP +17, SW ±0, FN -17, FP -1 |
| **dev130 5s格子 Phase-0 (28f/252)** | 80.16% (202/252) / 90.18% (202/224) | 81.35% (205/252) / 89.91% (205/228) | +1.19pt / -0.27pt |
| **H43 Raw (43f/320)** | 88.75% (284/320) / 97.59% (284/291), SW=1, FP=6 | **89.38%** (286/320) / **97.61%** (286/293), SW=1, FP=6 | **+0.63pt / +0.02pt** |
| **H43 Track (5f/42)** | 88.10% (37/42) / 100.00% (37/37), SW=0, FP=0 | **90.48%** (38/42) / **100.00%** (38/38), SW=0, FP=0 | **+2.38pt / ±0.00pt** |
| **25R 従来指標 (`denom=7,433`)** | `det` 88.34% / `any` 95.30% / `whole` **0** / `miss(S/M/E)` 179/128/42 | `det` **89.14%** / `any` **95.88%** / `whole` **0** / `miss(S/M/E)` 162/128/16 | `det` **+0.80pt**, `any` **+0.58pt**, `whole` ±0 |
| **25R `vis_0.5` / `vis_1.0` (`det`, `any`)** | `vis_0.5`: 93.52 / 98.46, `vis_1.0`: 94.93 / 98.63 | `vis_0.5`: **94.26 / 98.65**, `vis_1.0`: **95.88 / 98.89** | `vis_0.5` +0.74/+0.19, `vis_1.0` +0.95/+0.26 |

### 3.2 事前固定の採用基準への合否と最終判定

| 事前基準項目 | 基準値（後付け緩和なし） | 実測値（ON vs OFF） | 判定 |
|---|---|---|---:|
| **5秒格子 CL-R 改善** | +1.50pt 以上（厳密 `>= +1.5000pt`） | `80.72% → 82.22%`（`917/1136 → 934/1136`, `+17` 件）。2桁丸め差 **`+1.50pt`**、未丸め厳密差 **`+1.4965pt`**（+1.5000pt には +18 件 = +1.5845pt が必要） | ❌ **厳密未達（境界 -0.0035pt）** |
| **5秒格子 CL-P 低下** | 0.30pt 以内 | `91.24% → 91.48%`（**`+0.24pt`**, 厳密 `+0.2351pt`、低下なし） | ✅ **合格** |
| **H43 劣化なし** | Raw ≥ `88.75% / 97.59%`, Trk ≥ `88.10% / 100.00%` | Raw `89.38% / 97.61%`（+0.63/+0.02pt）、Trk `90.48% / 100.00%`（+2.38/±0.00pt） | ✅ **合格** |
| **総合判定** | 全項目厳密達成 | 5秒格子 CL-R の未丸め厳密差 `+1.4965pt < +1.5000pt` | **不採用（厳密未達・既定 OFF でクローズ）** |

- **透明性の注記**: 分数ベース（厳密値）で `17 / 1136 = 0.01496478...`（`+1.4965pt`）は、パーセント2桁表示上は `82.22 - 80.72 = +1.50pt` となるちょうど境界値である。事前基準「後付け緩和なし」に従い厳密判定は不採用・既定 OFF 維持とするが、Raw（`+2.02pt`, `p=6.62e-05`）・1s Track（`+1.23pt`, `p=0.0385`）・5s（`p=0.00948`）・H43・25R の全指標で退行なく有意改善しているため、PR-B としてのマージ採否や追試判断は青木氏に委ねる。

### 3.3 診断内訳（7分類 MECE・`visible_state`・5ペア・`id=None` スナップ統計）

- **`dev130` 1s Track 7分類 MECE 内訳（`deep.audit_track`）**:
  - **FN（`145 → 131`, `-14`）**: ①候補なし `5→4 (-1)`、②閾値未満 **`55→47 (-8)`**、③NMS落ち `14→15 (+1)`、④静止模様除外 `1→5 (+4)`、⑤追跡ゲート/prior **`9→3 (-6)`**、⑥ID取り違え `41→38 (-3)`、⑦補間・後埋め位置ずれ `20→19 (-1)`。
  - **FP（`107 → 104`, `-3`）**: ①候補なし `17→20 (+3)`、②閾値未満 `3→1 (-2)`、③NMS落ち `10→7 (-3)`、④静止模様除外 `2→5 (+3)`、⑤追跡ゲート/prior `4→3 (-1)`、⑥ID取り違え `41→40 (-1)`、⑦補間・後埋め位置ずれ `30→28 (-2)`。
  - Precision 損失（`tol=1.0D`）は `pos_loss 5.37→5.05pt`、`cl_loss 9.74→9.38pt`（`det` Ghost 率 `3.49% → 3.34%`）。
- **`visible_state` 別 CL-R（`dev130`）**:
  - Raw: `clear 85.78% → 87.81% (+2.03pt)`、`partial_overlap 58.69% → 59.15% (+0.46pt)`、**`heavy_overlap 20.00% → 32.50% (+12.50pt)`**、重なり計 `52.57% → 54.94% (+2.37pt)`。
  - 1s Track: `clear 92.23% → 93.19% (+0.96pt)`、`partial_overlap 76.53% → 77.00% (+0.47pt)`、**`heavy_overlap 40.00% → 52.50% (+12.50pt)`**、重なり計 `70.75% → 73.12% (+2.37pt)`。
- **`id=None` と段階 3a スナップ統計**:
  - 1段目融合の引き上げにより未確定プール `n_unid_total_frames` が `288 → 210`（`dev130` 枠内 `81 → 56`）に減少（25件が1段目で直接確定）。スナップ後は 1s `snapped=196/unid_rem=92 → 138/72`、5s `190/98 → 126/84`、25R `268/127 → 189/97`。全位置点 All-Pos-R `89.17% → 89.17%`（Pos-P `95.30% → 95.48%`）。
- **指定 5 ペア誤分類（双方向合計、`chamber<->fade, fade<->neon, fade<->yoru, chamber<->sova, astra<->yoru`）**:
  - Raw: `20 → 20`（`3, 9, 2, 4, 2` 不変、全体 SW `49→48`）、1s Track: `19 → 20`（`fade<->neon` `9→10`、全体 SW `48→48`）、5s: `18 → 20`（`fade<->neon` `8→9`, `fade<->yoru` `1→2`、全体 SW `46→46`）。
  - 初回ログ診断のとおり、残存する 5 ペア生誤分類（`haven_r14`, `lotus_r05`, `sunset_r07`, `split_r02`, `haven_r05` 等）は元テンプレートスコア `0.65〜0.84`・分類器確率 `0.97〜1.00` が共に GT の逆を向いており、既報 GT 監査項目（SW 候補）等と重なっている。

---

## 4. 処理時間への影響（`timing_results.json`, 再開実行で新規実測）

`eval_stage3b3.py timing --weight 0.30 --min-tmpl 0.15 --min-prob 0.65`（`cv2.setNumThreads` 上書きなし、CPU 推論、総所要 `482.13s`）で本番相当の推論負荷を実測した。

| 項目 | OFF（現行本番既定） | ON（分類器融合 `w=0.30`） | 差分 |
|---|---:|---:|---:|
| `AG.match` 1T 平均 / 中央値（130f） | 1300.48 ms/f / 1327.35 ms/f | 1277.32 ms/f / 1290.16 ms/f | -23.16 ms/f |
| `AG.match` 4T 実時間 / 実効（130f） | 54.82 s / 421.69 ms/f | 55.74 s / 428.74 ms/f | +0.92 s / **+7.05 ms/f** |
| `TR.build` 5s 80回（1回あたり） | 14.772 s (184.65 ms/R) *(初回コールド含む)* | 1.284 s (16.05 ms/R) | 追跡側負荷増なし |
| `TR.build` 1s 16回（1回あたり） | 6.190 s (386.86 ms/R) | 3.106 s (194.15 ms/R) | `unid` 減（288→210）で短縮 |
| **Colab 1マップ 4T 換算（602.5固有f + 25R）** | **258.68 s** | **258.72 s** | **+0.04 s（実質同速）** |

- 4T 実効でもマッチ側の増分はフレームあたり **+7.05 ms**（1 マップ 602.5 固有フレーム換算で **約 +4.25 秒/マップ**）にとどまる。なお上表の `TR.build` 5s OFF（`184.65 ms/R`）は初回コールド実行を含むため追跡側の純増減比較は厳密にはできないが、ON 側 5s 実測は `16.05 ms/R`（25R 合計約 `0.40s`）と極めて小さく、`unid` 減（`288→210`）による負荷軽減も相まって、1 マップ 10 分上限に対し実質的な負荷増はマッチ側の約 +4 秒（無視小）であることを確認した。

---

## 5. 留保事項・リスク

1. **スパイク・トラップ負例素材の制約**: 段階 3b-2 同様、スパイク・トラップの専用負例素材が `test_sealed` 由来しか無いため直接学習・専用検証はできていない。本実装では `S_tmpl` 基準ガード（`bg_ok`, `over_cap`, `filter_static`, `filter_neg`, `yolo_ability_max_score`, `spike_guard`）と `icon_cls_yolo_only: true`, `icon_cls_min_tmpl: 0.15`, `icon_cls_min_prob: 0.65` で防御している。
2. **未検証 18 クラスの汎用リスク**: `dev130` は 12 クラス（`H43` は 10 クラス）のみを含み、30 クラス中 18 クラスは実動画での実測ができていない（合成 6,000 枚では最悪クラス `veto` 96.0% を確認済みだが、実ドメイン差は未検証）。
3. **`dev130` 選定バイアスと GT 監査 18 件**: `icon_cls_weight=0.30` / `icon_cls_min_prob=0.65` は `dev130` スイープで選定しており、`dev130` 改善値には選定バイアスが含まれ得る。また `dev130` v1 上の未修正 GT 項目（SW 11 件＋FP 7 件）が含まれる（5ペア残存 SW の一因）。
4. **H43 Track の小標本検出力**: H43 Raw は 43f / 320 配置だが、H43 Track は 5f / 42 配置の小標本であるため、Track 側の「劣化なし」統計的検出力には限界がある。
5. **ONNX モデルの外部配置**: `icon_cls.onnx` はリポジトリに含めないため、本番（Colab 等）で将来 `icon_cls_enabled: true` を使う場合は `VREPLAY_ICON_CLS_ONNX` または `vreplay/data/icon_cls.onnx`・`/content/drive/MyDrive/valorant-replay/icon_cls.onnx` の配置が必要。未配置時は `RuntimeWarning` を出して現行 CCOEFF へ自動復帰する。

---

## 6. テスト結果・ブランチ状態・レビュー結果

- **オフライン対象テスト結果（14 ファイル、`python -m pytest -x -q -p no:cacheprovider ...`）**:
  `tests/test_accuracy_stage3b.py`（新規 11 件）, `tests/test_accuracy_stage3a.py`, `tests/test_accuracy_stage2b.py`, `tests/test_accuracy_stage2.py`, `tests/test_accuracy_stage1.py`, `tests/test_accuracy_stage0.py`, `tests/test_yolo_onnx.py`, `tests/test_agents.py`, `tests/test_agents_eval.py`, `tests/test_tactics.py`, `tests/test_temporal.py`, `tests/test_track.py`, `tests/test_track_fix4.py`, `tests/test_icon_cls_tools.py`
  → **173 passed, 0 failed in 54.04s**（既知の `torch.onnx.export` 非推奨警告 2 件および Windows `pytest-current` 一時ディレクトリ掃除の `PermissionError` 以外異常なし）。
- **ブランチ状態**: `task/accuracy-stage3b-3`（ベース `5864bf7`、マージ・push・PR 作成は未実施）。
- **クロスモデルレビュー（別モデル：`Claude Sonnet`、`claude -p --model sonnet --permission-mode plan`）**:
  - **1 周目（`review_r1_out.txt`）**: 判定 **「直してからマージ」**
    - 必ず直すこと 3 件をすべて修正・検証：
      1. `vreplay/agents.py`: `bg_ok` / `over_cap` を `_guard_cell()` へ統一し、OFF 時（または分類器未適用候補）は `S[i, j]`（`prior_bonus` 込み）、ON 時は `S_tmpl[i, j] + (S[i, j] - S_raw[i, j])` として `prior` 付き経路でも OFF 挙動を完全維持。`test_prior_bonus_preserved_in_bg_ok_and_over_cap_when_off` を追加。
      2. `tests/test_accuracy_stage3b.py`: `min_prob` テストが空リストで素通りしないよう、同一入力で `min_prob=None` 昇格（`len == 1`）→ `min_prob=0.80` 遮断（`== []`）を検証する形へ修正。
      3. `docs/tasks/accuracy-stage3b-3.md`: 本レビュー記録・`allcands` 未再測定注記・テスト件数（11 件 / 計 173 passed）を反映し、`PROMPT.md` / `README.md` の旧時制表現も整理。
  - **2 周目（`review_r2_out.txt`）**: 判定 **「マージしてよい」**（必ず直すこと：**なし**）。`_guard_cell` による OFF 時 `prior_bonus` 維持および ON 時融合差分除去、テスト 11 件、`PROMPT.md`/`README.md`・レポート数値整合を確認（`できれば直すこと` として記載された `§4` 追跡初回コールド差の注記を反映済み）。
