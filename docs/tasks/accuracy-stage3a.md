# accuracy-stage3a: ID未確定位置点の保持とロスター拘束スナップ

Argon相談: 不可（Muse許可なし）

## 背景
段階3設計相談（Opus・Neon、2026-12-07）で両者が一致した最初の1タスク。対照整理は `~/workspace/goals/valo-colab/hidden_files/stage3-consult/comparison-20261207.md`、原文は同フォルダの `consult_stage3_opus_out.log` / `consult_stage3_neon_out.log`（デスクトップ `C:\Users\Aokki\accuracy_stage2_work\` にも写しあり）。

現在地: `main` 先端 `76cbf32`（段階2/2bマージ済み、本番既定 `yolo_enabled: false`）。`stage2b_combined` は Track CL-R 84.68% / CL-P 90.24%、5秒格子 77.82% / 91.32%。ボトルネックは位置検出ではなくID付け（顔照合で -7.66pt）。②閾値未満69件が最大の回収先。

## やること
1. **位置点を落とさない保持**: 顔照合で落ちた高信頼YOLO位置点を `id=None`＋顔スコア（上位候補と類似度）付きで保持し、追跡・出力まで運ぶ。表示面と下流（ゾーン集計・プレイブック）が `id=None` を安全に扱えることを確認する。
2. **ロスター拘束スナップ**: 1フレーム内のロスター（10人、チーム色、生存情報）拘束のもと、確定済みIDを除いた残り選手と `id=None` 点を Hungarian 割当で対応づける。割当コストは顔スコア＋位置の連続性（前フレーム位置との距離）＋チーム色一致で構成し、重みは測定で決める。無理に割り当てない閾値（不明のまま残す条件）も測定で決める。
3. **縁色ソフト化**（Neon案）: チーム色の縁判定を硬い除外でなくコストのペナルティとして扱う形を試し、効果を測る。
4. **測定**: dev確定130（1秒格子と5秒格子）、H43、25Rで `stage2b_combined` と同条件の前後比較。7分類の内訳、SW件数、処理時間も出す。`test_sealed` は調整に使わない。
5. **採用基準（事前確定）**: 5秒格子 CL-R +1.5pt以上、CL-P低下0.3pt以内、H43劣化なし。これを満たさなければ不採用として記録し、既定OFFのまま閉じる。
6. 対象テストを実行し、新規失敗がないことを確認する。ブランチは `main` から `task/accuracy-stage3a` を新規に切る。マージ・push・PR化はしない。

## 制約
- 本番既定 `yolo_enabled: false` は変えない。新機能も既定OFFのフラグで入れる。
- GT自体は書き換えない。`valorant-replay-v5` ツリーと未コミットファイル（`deck.py` 等）に触らない。
- 全体最適化（min-cost flow）への全面置換はしない。今回の範囲は保持＋スナップまで。
- 長時間の単一プロセスを無言で回さない。各評価は15分以内を目安に分割する。
- 秘密情報を受け取らない・書かない・保存しない。

---

# 完了レポート（accuracy-stage3a）

- **タスクID / ブランチ**: `accuracy-stage3a` / `task/accuracy-stage3a`（`origin/main` `76cbf32` から新規作成）
- **採否結論**: **採用基準を満たす（合格）** — 選定構成 `stage3a_snap_soft_f42` は事前基準 3 項目を達成した（5秒格子 CL-R `77.82% → 81.16%` **+3.34pt** ≥ +1.5pt、CL-P `91.32% → 91.38%` **+0.06pt（低下なし）** ≤ 0.3pt 基準、5秒格子 SW `44→44 (±0)`・1秒格子 SW `46→49 (+3)`、McNemar `p = 7.276e-12`；H43 は Raw `88.75/97.59%` が確定 ID 出力のみの集計で構造上不変のため、スナップ側の劣化なし検証の実質材料は Track `5f / 42 配置` の `88.10/100.00%` 変化なし）。本番既定は制約どおり `yolo_enabled: false` および新機能全フラグ既定 OFF（`keep_unidentified: false` / `soft_rim_color: false` / `roster_snap: false`）のまま維持し、推奨プリセットを `config/default.yaml` に記録した。
- **対象ファイル（変更・追加）**:
  - `vreplay/agents.py`: `_yolo_rim_scores`（`warm` / `cool` / `yellow` の生縁色比および縁色根拠フラグ `rim_team_ok` を付与）、`match()` に `keep_unidentified` / `yolo_unid_conf` / `soft_rim_color` / `soft_rim_penalty`（既定 OFF）と重複・アビリティ除外定数（`_UNID_SAME_DET_D`, `_UNID_CONFIRMED_DUP_D`, `_UNID_ABILITY_GUARD_D`）を追加。顔照合落ちの高信頼 YOLO 位置点を `agent=None, id=None, tier="unidentified", face_candidates, rim_scores` 付きで出力保持（縁色根拠ゼロ時は `team=None` とし誤集計を防止、既定の確定検出 `out` には非干渉、スパイク/アビリティ重複/既確定重複を除外、`debug` の原因記録も維持）。`contact_sheet` の `team=None` ガードを追加。
  - `vreplay/track.py`: `_unid_entry` / `_solve_hungarian` / `_snap_geo_dist` / `_snap_cell_cost` / `_roster_snap` を追加し、`build()` に `roster` / `color_team` / `unidentified` / `snapped` / `roster_snap`（既定 `False`）と各種コスト・閾値引数を追加。`_penalties` が `agent=None` 点から誤った味方重なりペナルティを受けないようガード。`snap_rechain=False` 時は `require_anchor=True` と `finalize(..., record_anchor=True)`（`drop_outliers`/`lone_points` で除去された格子点を `anchor_chains` から除外し `out[key]` と整合）によりアンカー鎖なし選手のゴースト軌跡生成を抑止。`roster_snap=False` でも `unidentified` に `id=None` 点を出力まで運ぶ。
  - `vreplay/tactics.py`: `_agent_match_params` / `_track_params` へ新規設定を配線、`_agent_tracks` で `rt["tracks_unidentified"]`（`zone` / `callout` 付与）を出力、`_snaps` で既知チームの未確定点（`dup_confirmed`/`low_yolo_conf` を除き `|t - e| <= 0.55s` 窓・確定点及び未確定点同士の近接 `0.02` 重複除外）を `who` に入れず安全にゾーン/エリア集計へ加算（上限 5 人）、`board_png` / `_agent_positions` / `_dump_sheets` の `agent=None` / `team=None` 表示安全化。
  - `vreplay/board_img.py`: `from_tracks` / `from_round` で `None` / `"?"` エージェントを安全にスキップ。
  - `vreplay/openings.py` / `vreplay/track_metrics.py`: `_split_teams` / `normalize` に `None` / `"None"` / `"?"` エージェントを除外するガードを追加。
  - `tools/agents_eval.py`: `PARAM_KEYS` に新規 4 キーを追加。
  - `tools/track_coverage.py`: `match_localized` および `_score_causes_round` で `agent=None` / `team=None` による `TypeError` を防ぐガードを追加。
  - `config/default.yaml`: `tactics.agent_match`（4 キー）と `tactics.track`（12 キー）を追加。すべて既定 OFF（`yolo_enabled: false`, `spike_guard: false`, `keep_unidentified: false`, `soft_rim_color: false`, `roster_snap: false`）を維持し、推奨 Stage 3a プリセットをコメント明記。
  - `PROMPT.md` / `README.md`: 既定 OFF の新規段階3a フラグを追記。
  - `tests/test_accuracy_stage3a.py` / `tests/test_track_fix4.py`: 新規オフライン単体テスト 8 件追加、`test_track_params_defaults_and_null` に新規 12 キーの既定値を反映。
- **制約・データ分離遵守**:
  - `yolo_enabled: false`・`spike_guard: false`・`keep_unidentified: false`・`soft_rim_color: false`・`roster_snap: false` を維持。
  - GT 本体（`confirmed_gt_dev_full130.json`, `h43_human_confirmed.json`）、`test_sealed`、`C:\Users\Aokki\programing\valorant-replay-v5`、`vreplay/deck.py`、`tests/fixtures/`、`config/kb/` には一切触れていない。
  - 秘密情報の読取・記述・保存なし。マージ・push・PR 作成は未実施。
- **作業用成果物（`C:\Users\Aokki\accuracy_stage3a_work\`）**:
  `eval_stage3a_match.py`, `eval_stage3a_snap_sweep.py`, `eval_stage3a_snap_fine.py`, `eval_stage3a_full.py`, `eval_stage3a_timing.py`, `summarize_results.py`, `phase1_match_results.json`, `phase2_snap_sweep_stage2b_keep_unid.json`, `phase2_snap_fine.json`, `full_eval_*.json`, `timing_results.json`, `cache_dets/`, `review_stage3a_r*.txt`, `review_r*_out.txt`。

---

## 1. 総括前後比較と採用基準への合否

### 1.1 前後比較（`dev130` 1s/5s・`H43`・`25R`・処理時間）

評価条件は `stage2b_combined` と完全同条件（`dev130` 確定 GT 130f / 1,136 配置、`H43` Raw 43f / 320 配置・Track 5f / 42 配置、5 秒格子 5 相統合 130f・Phase-0 28f / 252 配置、25R 従来指標 6 マップ `denom=7,433`、`test_sealed` GT 非参照）。Raw CL-R/CL-P は比較可能性のため確定 ID 出力（`agent is not None`）のみで集計し、All-Pos-R/P に `id=None` 保持込みの位置検出率を併記した。

| 構成 | Raw ID CL-R / CL-P (All-Pos-R/P) | 1s Track TP/SW/FN/FP (`n_pred`) | 1s Track CL-R (95%CI) / CL-P (95%CI) | 5s 5相 TP/SW/FN/FP (`n_pred`) | 5s 5相 CL-R (95%CI) / CL-P (95%CI) | 5s Ph0 CL-R / CL-P | H43 Raw CL / Trk CL | 25R `det` / `any` / `whole` / `vis_1.0` |
|---|---:|---:|---:|---:|---:|---:|---:|---|
| `stage1_baseline` *(参考)* | 69.19 / 85.34 (74.56 / 91.97) | 917/55/164/83 *(t<cut後)* | 80.72 / 86.92 | 765/51/320/60 (876) | 67.34 / 87.33 | — | 79.38/95.13 \| 83.33/100.0 | 80.26 / 92.00 / 32 / 87.90,96.94 |
| **`stage2b_combined` (基準)** | 80.37 / 90.76 (84.68 / 95.63) | 962/46/128/58 (1066) | 84.68 [82.47–86.66] / 90.24 [88.32–91.88] | 884/44/208/40 (968) | 77.82 [75.31–80.14] / 91.32 [89.38–92.94] | 75.40 / 90.91 | 88.75/97.59 \| 88.10/100.0 | 86.02 / 93.34 / 0 / 93.41,98.06 |
| `stage3a_snap_hard_rim` *(硬い縁除外)* | 80.37 / 90.76 (**90.23 / 94.82**) | 983/49/104/62 (1094) | 86.53 [84.42–88.39] / 89.85 [87.92–91.51] | 899/49/188/42 (990) | 79.14 [76.68–81.40] / 90.81 [88.85–92.45] | 76.98 / 89.40 | 88.75/97.59 \| 88.10/100.0 | 87.96 / 95.49 / 0 / 94.34,98.70 |
| `stage3a_match_soft_p25_snap` *(match側ソフト化)* | 80.63 / 90.51 (89.88 / 94.45) | 987/48/101/64 (1099) | 86.88 [84.80–88.72] / 89.81 [87.88–91.46] | 918/43/175/45 (1006) | 80.81 [78.42–82.99] / 91.25 [89.35–92.85] | 78.97 / 90.45 | **88.12/95.92 \| 85.71/100.0** | 88.93 / 95.67 / 0 / 95.28,98.81 *(H43劣化非採用)* |
| `stage3a_snap_soft_f40` *(`snap_min_face=0.40`)* | 80.37 / 90.76 (**90.23 / 94.82**) | **989**/51/**96**/60 (1100) | **87.06** [84.98–88.89] / 89.91 [87.99–91.55] | **923**/45/**168**/43 (1011) | **81.25** [78.88–83.41] / 91.30 [89.40–92.88] | **79.76** / 90.13 | 88.75/97.59 \| 88.10/100.0 | **88.91 / 95.68** / 0 / **95.21,98.79** |
| **`stage3a_snap_soft_f42` (選定候補)** | 80.37 / 90.76 (**90.23 / 94.82**) | 988/49/99/61 (1098) | 86.97 [84.89–88.81] / **89.98** [88.06–91.62] | 922/**44**/170/43 (1009) | 81.16 [78.78–83.33] / **91.38** [89.48–92.96] | 79.37 / **90.50** | **88.75/97.59 \| 88.10/100.0** | 88.75 / 95.61 / **0** / 95.17,98.77 |

*(注：`stage1_baseline` の 1s Track `80.72 / 86.92` は `accuracy-stage2b.md` §1 の `t<cut` 適用後値、他列は同書 §1 既報値。§1.1 の全 Stage 3a 行は 2 周目レビュー修正〔`require_anchor=not snap_rechain`＋`finalize` 除去点整合〕後のフル再計測値であり、§2.2 スイープ表〔初期探索、`snap_min_face=0.25` 基準等〕とはガード有無・設定値が異なる。`stage3a_*` 評価は `yolo_unid_conf=0.15` キャッシュ検出に `snap_min_yolo_conf=0.25` を適用して実施。なお重み・`snap_min_face=0.42`・`snap_max_cost=0.55` は `dev130` 上で選定したため `dev130` 改善値には選定バイアスが含まれ得ること、また H43 は Raw 320 配置に加え Track 側が 5 フレーム / 42 配置と小標本であるため Track 単体での「劣化なし」統計的検出力には限界がある点を明記する〔`test_sealed` は制約どおり未使用、25R は dev 外の非調整確認として参照〕。）*

- **McNemar 検定（vs `stage2b_combined`・`stage1_baseline`、`dev130` 1,136 配置）**:
  - `stage3a_snap_soft_f42` 5 秒格子 5 相 vs `stage2b_combined`: `n10=0 / n01=38 (net +38)`、**`p_exact = 7.276e-12`**（退行 0 件で純増 38 件）、vs `stage1_baseline`: `n10=11 / n01=168 (net +157)`、`p_exact = 3.089e-37`。
  - `stage3a_snap_soft_f42` 1 秒格子 Track vs `stage2b_combined`: `n10=1 / n01=27 (net +26)`、**`p_exact = 2.161e-07`**、vs `stage1_baseline`: `n10=8 / n01=79 (net +71)`、`p_exact = 8.378e-16`。
  - `stage3a_snap_soft_f40` 5 秒格子 5 相 vs `stage2b_combined`: `n10=0 / n01=39 (net +39)`、`p_exact = 3.638e-12`。
- **SW（ID取り違え）件数の推移**:
  - 5 秒格子: `stage2b_combined` `44` → `hard_rim` `49 (+5)` → `soft_f40` `45 (+1)` → **`soft_f42` `44 (±0)`**（TP +38 かつ SW 純増 0 件）。
  - 1 秒格子 Track: `stage2b_combined` `46` → `hard_rim` `49 (+3)` → `soft_f40` `51 (+5)` → **`soft_f42` `49 (+3)`**。
- **処理時間比較（2 周目修正前のアイドル CPU ベンチ値、`dev130` 130f・Colab 1 マップ＝平均 602.5 固有フレーム + 25R 5 秒格子換算。修正後はアンカーなし選手の事前除外により同等以下）**:
  - `AG.match`（130f）: `stage2b_combined` 1T 平均 `1375.39 ms/f`・4T 実効 `414.02 ms/f`（53.82s） vs `stage3a_keep_unid` 1T 平均 `1218.78 ms/f`・4T 実効 `412.76 ms/f`（53.66s）。既算定の `S_raw` と `rim_scores` を転記するだけのため照合段のオーバーヘッドは計測誤差内（実質ゼロ）。
  - `TR.build`（`stage3a_snap`、`snap_soft_rim=True, snap_min_face=0.42`）: 5 秒格子 80 回（16R×5 相）合計 `1.263 s`（**15.78 ms/round**、25R 計 `0.39 s`）、1 秒格子 16 回合計 `3.099 s`（`193.68 ms/round`）。（注：同ベンチ内で先行実行した `stage2b_combined` の `track_stage2b_combined` は初回ウォームアップ込みで `13.811 s` だった。）
  - 1 マップ Colab 4T 換算: `stage2b_combined` `253.8 s` vs `stage3a_snap` `249.1 s`（実質同速、1 マップ 10 分上限を十分満たす）。

### 1.2 採用基準（事前確定）への合否判定

| 事前基準項目 | 基準値 | `stage3a_snap_hard_rim` | `stage3a_snap_soft_f40` | `stage3a_snap_soft_f42` (選定) |
|---|---|---:|---:|---:|
| **5秒格子 CL-R 改善** | +1.50pt 以上 (`≥ 79.32%`) | +1.32pt (`79.14%`) ❌ | +3.43pt (`81.25%`) ✅ | **+3.34pt (`81.16%`) ✅** |
| **5秒格子 CL-P 低下** | 0.30pt 以内 (`≥ 91.02%`) | -0.51pt (`90.81%`) ❌ | -0.02pt (`91.30%`) ✅ | **+0.06pt (`91.38%`, 低下なし) ✅** |
| **H43 劣化なし** *(Trk 5f/42 配置)* | Raw ≥ `88.75/97.59`, Trk ≥ `88.10/100.0` | 変化なし ✅ | 変化なし ✅ | **変化なし ✅** |
| **総合判定** | 全項目達成 | **不合格** | 合格 | **合格（CL-P 改善・SW 増加ゼロ・最良バランスで採用）** |

---

## 2. 割当コストの重みと不明閾値の選定根拠

### 2.1 `id=None` 保持と事前検証（Phase 1）
- `stage2b_combined` に `keep_unidentified=True`（`yolo_unid_conf=0.15`）を載せただけの状態（`roster_snap=False`）で、Raw の全位置点 Pos-R は **`84.68% → 90.23%`（+5.55pt）**、AllPos-P `94.82%` へ上昇した。
- `dev130` 上で保持された `id=None` 点は **75 件**（全体フレーム 272 件）。このうち **65 件（86.7%）が既存検出で取りこぼしていた GT の 1.0D 以内に位置一致**しており、39 件は縁色一致（残り 26 件は黄縁や相手縁色のにじみ）、1 枚単独の顔スコア最上位 `guess` 一致は 20 件にとどまった。つまり「位置はほぼ正しく取れているが、縁色の崩れや顔スコア低下により単フレーム顔照合では決めきれない」という想定どおりの分布だった。

### 2.2 ロスター拘束スナップのコスト構造とスイープ結果（Phase 2 / 2b）
`TR.build` 内で確定済みアンカー鎖を組んだ後、フレーム単位で「未確定生存選手 × 未確定位置点」をダミー列付き拡大コスト行列 `C`（コスト閾値 `snap_max_cost` で棄却＝不明のまま残す）上でハンガリアン割当（`scipy.optimize.linear_sum_assignment`）する。総コストは以下で構成した：
$$\text{cost} = w_{\text{face}}(1 - s_{\text{face}}) + w_{\text{dist}} \cdot d_{\text{norm}} + w_{\text{color}} \cdot c_{\text{rim}}$$
ここで $d_{\text{norm}}$ は `walls.geo` を含む `run_reach` 到達可能性で硬くゲートしたうえで、前後両端アンカーがある区間は補間予想位置からのズレと到達率の平均、片端のみはアンカー距離比・到達率比（いずれも無い場合のみ開幕窓内スポーン制約または `0.85` ペナルティ）で計算する。

| 実験ID（`stage2b_keep_unid` 基準） | 変更内容 | 5s CL-R / CL-P (SW, snp, rem) | 1s CL-R / CL-P (SW, snp) | H43 Trk CL | 採用基準判定 |
|---|---|---:|---:|---:|---|
| `00_baseline_no_snap` | `roster_snap=False` | 77.82 / 91.32 (44, 0, 272) | 84.68 / 90.24 (46, 0) | 88.10 / 100.0 | 基準 |
| `01_snap_hard_rim` | `snap_soft_rim=False` *(`snap_min_face=0.25`)* | 79.58 / 90.31 (55, 127, 145) | 86.80 / 89.80 (49, 119) | 88.10 / 100.0 | CL-P 超過 ❌ |
| `02_snap_soft_rim` | `snap_soft_rim=True` (`w=45/35/20, cost=0.55, face=0.25`) | 81.69 / 90.98 (49, 180, 92) | 87.24 / 90.09 (48, 172) | 88.10 / 100.0 | CL-P 僅か超過 |
| `03_snap_prev_only` | `snap_bidirectional=False` | 80.90 / 91.08 (48, 147, 125) | 86.80 / 90.13 (49, 154) | 88.10 / 100.0 | PASS（双方向が優位） |
| `04_snap_rechain` | `snap_rechain=True` | 81.34 / 90.94 (49, 180, 92) | 87.41 / 90.03 (50, 172) | 88.10 / 100.0 | CL-P 僅か超過 |
| `10_w_50_35_15` | `w=(0.50, 0.35, 0.15)` | 81.51 / 91.05 (48, 171, 101) | 87.15 / 89.84 (49, 165) | 88.10 / 100.0 | PASS |
| `11_w_40_40_20` | `w=(0.40, 0.40, 0.20)` | 81.60 / 90.97 (49, 175, 97) | 86.97 / 89.74 (50, 166) | 88.10 / 100.0 | CL-P 僅か超過 |
| `12_w_35_45_20` | `w=(0.35, 0.45, 0.20)` | 81.43 / 91.04 (48, 170, 102) | 86.97 / 89.74 (50, 166) | 88.10 / 100.0 | PASS |
| `13_w_60_25_15` | `w=(0.60, 0.25, 0.15)` | 81.69 / 90.98 (49, 179, 93) | 87.24 / 89.85 (50, 172) | 88.10 / 100.0 | CL-P 僅か超過 |
| `14_w_30_50_20` | `w=(0.30, 0.50, 0.20)` | 81.07 / 91.01 (49, 160, 112) | 86.97 / 89.74 (50, 166) | 88.10 / 100.0 | CL-P 僅か超過 |
| `20_cost_35` | `snap_max_cost=0.35` | 80.02 / 91.08 (47, 96, 176) | 86.00 / 90.13 (46, 118) | 88.10 / 100.0 | PASS |
| `21_cost_45` | `snap_max_cost=0.45` | 80.81 / 91.07 (48, 139, 133) | 86.88 / 89.81 (49, 158) | 88.10 / 100.0 | PASS |
| `22_cost_50` | `snap_max_cost=0.50` | 81.34 / 91.03 (49, 165, 107) | 87.15 / 89.92 (48, 165) | 88.10 / 100.0 | PASS |
| `23_cost_60` / `25_cost_70` | `snap_max_cost=0.60` / `0.70` | 81.69 / 90.80 〜 90.71 (51〜52) | 87.24〜87.41 / 90.09〜90.11 | 88.10 / 100.0 | CL-P 超過 ❌ |
| `33_face_40` (`f40_base`) | `snap_min_face=0.40` | **81.69 / 91.16** (47, 166, 106) | **87.06** / 89.91 (51, 156) | 88.10 / 100.0 | **PASS** |
| **`f42_base` (選定)** | **`snap_min_face=0.42`** | **81.51 / 91.32** (45, 157, 115) | **86.97 / 89.98** (49, 146) | 88.10 / 100.0 | **PASS（CL-P 0.00pt低下）** |
| `f45_base` | `snap_min_face=0.45` | 81.25 / **91.39** (45, 145, 127) | 86.62 / 90.03 (47, 135) | 88.10 / 100.0 | PASS |
| `40_yconf_15` / `41_yconf_35` | `snap_min_yolo_conf=0.15` / `0.35` | 81.95/90.83 \| 81.34/91.12 | 87.24/89.68 \| 86.62/89.86 | 88.10 / 100.0 | `0.25` が最適 |
| `50_margin_03` | `snap_min_margin=0.03` | 81.34 / 90.94 (49, 174, 98) | 87.15 / 89.92 (48, 168) | 88.10 / 100.0 | CL-P 僅か超過 |

*(注：§2.2 表は 2 周目修正〔`require_anchor=not snap_rechain`〕前のスイープ探索値であり、最終検証値は §1.1 を参照。)*

- **選定根拠**:
  1. **重み `(w_face=0.45, w_dist=0.35, w_color=0.20)`**: 顔手掛かりが主軸（0.45）で位置連続性（0.35）が交差ペアを制約し、縁色は 0.20 に抑えることで重なり時の縁色汚染を無理に除外せず救済できた。`0.50/0.35/0.15` や `0.40/0.40/0.20` とも安定同水準。
  2. **不明閾値（棄却条件）**: `snap_max_cost=0.55`、`snap_min_yolo_conf=0.25`、`snap_min_face=0.42`、`snap_min_margin=0.0`。`snap_min_face` を `0.25 → 0.42` へ引き上げることで顔特徴が極端に欠けた低スコア点（誤スナップと SW の主因）を的確に不明（`id=None`）のまま残し、修正後再計測の 5 秒格子で **CL-R +3.34pt（81.16%）** を得ながら **CL-P 91.38%（+0.06pt、低下なし）・SW 44→44（±0 件）** を達成した（`0.40` は CL-R +0.09pt 高いが CL-P 91.30%・SW +1 件のため、Precision と SW 安定性に優れる `0.42` を採用）。
  3. **構造選択**: 5 秒格子では前後両方向の確定アンカー補間を参照する `snap_bidirectional=True` が `False`（片方向）を上回り、確定アンカー鎖へ直接マージする `snap_rechain=False`（`require_anchor=True` でアンカー鎖なし選手のゴースト軌跡を防止）が `True`（再チェーン）より高精度・高速だった。

---

## 3. 縁色ソフト化（Neon案）の効果検証

2 箇所で縁色ソフト化を独立に検証し、明確な切り分け結果を得た：

1. **1 段目 `AG.match` 側のソフト化（`soft_rim_color=True`）— 不採用**:
   - `penalty = 0.15 / 0.25 / 0.35` を試したが、H43 が `88.75/97.59% (Trk 88.10%) → 87.81〜88.12/95.58〜95.92% (Trk 85.71%)` へ劣化し、1s Track も `84.68/90.24% → 84.33〜84.42/89.70〜89.79%` へ低下した。単フレームでは時間連続性の裏付けがないため、異色縁の誤マッチを抑えきれない。
2. **2 段目 `TR.build` ロスター拘束スナップ側のソフト化（`snap_soft_rim=True`）— 採用**:
   - 硬い除外（`snap_soft_rim=False`: `stage3a_snap_hard_rim`）では 5 秒格子 `79.14% / 90.81% (SW=49)` と採用基準（CL-R +1.32pt < +1.5pt、CL-P -0.51pt）の双方を満たせず、`snapped` も 90 件にとどまった。
   - ソフトペナルティ化（`snap_soft_rim=True`: `stage3a_snap_soft_f42`）により、時間連続性＋顔スコア＋ロスター残枠の 3 重拘束下で「重なりで相手チーム色がにじんだ本物」を救済でき、硬い除外比で **5 秒格子 CL-R +2.02pt（`79.14→81.16%`）・CL-P +0.57pt（`90.81→91.38%`）・SW -5 件（`49→44`）**、1 秒格子でも **+0.44pt CL-R・+0.13pt CL-P** と全面的に改善した。

---

## 4. 7分類 MECE 内訳・Precision 損失・重なり場面（`dev130` 1 秒格子）

| 分類 | `stage2b_combined` Track FN / FP | `stage3a_snap_soft_f42` Track FN / FP | 差分（FN / FP） |
|---|---:|---:|---:|
| ① 候補なし | 7 / 17 | **5** / 16 | -2 / -1 |
| ② 閾値未満 | 69 / 3 | **52** / 3 | **-17** / 0 |
| ③ NMS落ち | 13 / 9 | **12** / 11 | -1 / +2 |
| ④ 静止模様除外落ち | 3 / 4 | 3 / 4 | 0 / 0 |
| ⑤ 追跡ゲート／prior落ち | 14 / 0 | **12** / 3 | -2 / +3 |
| ⑥ ID取り違え | 49 / 42 | **42** / 41 | **-7** / -1 |
| ⑦ 補間・後埋め位置ずれ | 19 / 29 | 22 / 32 | +3 / +3 |
| **合計** | **174 / 104** | **148 / 110** | **-26 / +6** |

- **重なり場面の改善**: 1 秒格子 Track の重なり Pos-R は `stage2b_combined` `70.36%` → `stage3a_snap_soft_f42` **`77.47%`（+7.11pt）** へ大幅向上した。
- **7 分類定義の整合注記**: 上表の `dev130` 7 分類 MECE は `run_stage1_eval.py::classify_fn` により確定 ID 検出（`agent is not None`）のみを基準として `stage2b_combined` と同一定義で比較している（`tools/track_coverage.py::_score_causes_round` への `f.get("agent")` ガード追加は 25R 従来の原因集計側のみであり、上表 §4 の ①② 件数定義は不変）。
- **Precision 損失内訳（`tol=1.0D`）**: `stage2b_combined`（Pos損失 `5.44pt`, CL損失 `9.76pt`：`det` 960件/Ghost 33, `interp:hold` 33件/Ghost 14, `interp:interp_between` 71件/Ghost 11）に対し、`stage3a_snap_soft_f42` は（Pos損失 `5.56pt`, CL損失 `10.02pt`：`det` 1004件/Ghost 36, `interp:hold` 26件/Ghost 16, `interp:interp_between` 66件/Ghost 9）。スナップにより `det` が +44 件増え `interp` が -12 件減りつつ、`det` の Ghost 率は `3.44% → 3.59%`（+0.15pt）と低く抑えられている。
- **`id=None` 残余統計（`yolo_unid_conf=0.15` キャッシュ基準＋`snap_min_yolo_conf=0.25`）**: `stage3a_snap_soft_f42` では、5 秒格子（5 相計）272 件のうち **146 件をスナップ**・126 件を不明保持、1 秒格子では 272 件のうち **146 件をスナップ**・126 件を不明保持、25R（`ascent`/`summit` 含む 6 マップ）では 373 件のうち **203 件をスナップ**・170 件を不明保持した。（注：`config/default.yaml` 推奨プリセットの `yolo_unid_conf: 0.25` はスナップ対象下限 `snap_min_yolo_conf=0.25` と一致するためスナップ動作は同一条件だが、評価と異なり低信頼帯 `0.15〜0.25` を保持しない分、残余 `tracks_unidentified` の件数は評価値よりさらに少なくなる。）

---

## 5. 下流・表示面の `id=None` 安全性確認

- **分離出力設計**: `rt["tracks"]` には従来どおり確定選手（`{(team, agent)}`）のみを格納し、スナップ後に残った `id=None` 点は `rt["tracks_unidentified"]` として運ぶことで、既存の `tracks` 契約（`deck.py`, `openings.py`, `track_metrics.py`, `gamemodel.py` 等）を壊さずに位置情報を保持した。
- **表示・集計・評価面の安全性**:
  - `vreplay/agents.py::contact_sheet`（`team=None` 時に `?` 表示）、`drop_dead` / `priors_for` / `consensus`（`agent=None` を安全に透過または除外）。
  - `vreplay/tactics.py::board_png`（`yellow` / `None` 色対応）、`_dump_sheets`（`?` 表示）、`_agent_positions`（`rim` 色維持）、`_agent_setups`（既知チームなら人数・ゾーンに含めつつ `who` には入れない）、`_snaps`（`tracks_unidentified` の既知チーム点を重複・上限 5 人の範囲で `zones`/`areas` に加算し `who` には入れない）。
  - `vreplay/board_img.py::from_tracks` / `from_round`、`vreplay/openings.py::_split_teams`、`vreplay/track_metrics.py::normalize`、`vreplay/playbook_v5.py::_positions_at`、`tools/track_coverage.py::match_localized` / `_score_causes_round` で `agent=None` / `team=None` が混入しても例外が出ず確定選手の出力にも漏れないことを単体テストで検証した。

---

## 6. テスト結果・ブランチ先端・レビュー結果

- **オフライン対象テスト結果**（30 ファイル、`python -m pytest -x -q -p no:cacheprovider ...`）:
  `tests/test_accuracy_stage3a.py`, `tests/test_accuracy_stage2b.py`, `tests/test_accuracy_stage2.py`, `tests/test_accuracy_stage1.py`, `tests/test_accuracy_stage0.py`, `tests/test_yolo_onnx.py`, `tests/test_agents.py`, `tests/test_agents_eval.py`, `tests/test_tactics.py`, `tests/test_temporal.py`, `tests/test_track.py`, `tests/test_track_coverage_r1.py`, `tests/test_track_coverage_r3.py`, `tests/test_track_fix1.py`, `tests/test_track_fix4.py`, `tests/test_track_fix5.py`, `tests/test_track_guard.py`, `tests/test_track_jump_split.py`, `tests/test_track_measure_r1.py`, `tests/test_track_metrics.py`, `tests/test_track_walls.py`, `tests/test_det_quality_r2.py`, `tests/test_backfill.py`, `tests/test_color_by_round.py`, `tests/test_eval_all.py`, `tests/test_board_img.py`, `tests/test_openings.py`, `tests/test_playbook_v5.py`, `tests/test_phases.py`, `tests/test_gamemodel.py`（`tests/test_accuracy_stage3a.py` 新規 8 件含む）
  → **352 passed, 0 failed in 65.58s**
- **ブランチ状態**: `task/accuracy-stage3a`（ベース `origin/main` `76cbf32`、マージ・push・PR 未実施）。
- **レビュー結果（実装と別モデル：`Claude Sonnet`、`claude -p --model sonnet`）**:
  - **1 周目（`review_r1_out.txt`）**: 判定 **「直してからマージ」**
    - 必ず直すこと 2 件をすべて修正・検証：
      1. `vreplay/agents.py`: 縁色根拠ゼロ（`raw_warm`/`raw_cool`/`face_*` すべて `< 0.05`）時にフォールバック色 `"warm"` から `inferred_team` を推定していた点を、`rim_team_ok` フラグで根拠なし時は `team=None` とするよう修正し、単体テストを追加。
      2. `tests/test_accuracy_stage3a.py` + `vreplay/openings.py` + `vreplay/track_metrics.py`: `_split_teams` / `normalize` へ `None`/`"?"` 除外ガードを追加し、確定選手出力のみが残り `None` 由来キーが混入しない厳密なアサーションへ強化。
    - できれば直すこと 3 件（`§1.1` vs `§2.2` の `snap_min_face` 差異明記、`dev130` 選定バイアス注記、7 分類定義整合の注記）を本書へ反映。
    - 1 周目は `review_pack.py` の 60,000 文字上限により `vreplay/track.py` / `vreplay/tactics.py` が途切れていたため、2 周目は全差分（無省略）で再レビューを実施。
  - **2 周目（`review_r2_out.txt`、無省略全差分 `full_diff_r2.txt`）**: 判定 **「直してからマージ」**
    - 必ず直すこと・できれば直すこと全項目を修正し再計測・再テスト実施：
      1. `vreplay/track.py`: `snap_rechain=False` 時に `anchor_chains` が空の選手を新規生成しうる問題を、`require_anchor=not snap_rechain`（`_roster_snap` 側除外）および `build()` 側防衛ガードで抑止し、`test_roster_snap_skips_unanchored_players_when_no_rechain` を追加。
      2. `vreplay/track.py`: `finalize(..., record_anchor=True)` 内で `drop_outliers` / `lone_points` により除去・置換された格子点を `anchor_chains[key]` から除外して `out[key]` と整合させ（5 秒格子時の格子外 1 秒アンカーは維持）、`test_anchor_chains_excludes_points_dropped_by_finalize` を追加。
      3. `vreplay/track.py`: コスト計算部を `_snap_cell_cost()` に分離（関数分割）し、ダミー列割当時の `infeasible` 判定保証のコメントを追記。
      4. `vreplay/agents.py`: `keep_unidentified` の重複・アビリティ除外距離（`0.25D` / `0.45D` / `0.50D`）を `_UNID_*` 定数へ集約。
      5. `tests/test_track_fix4.py`: `_track_params({})` が新規 12 キーを含むことを `pytest` 実行で確認済み。
      6. 本書へ H43 Track 小標本（5 フレーム / 42 配置）の検出力限界を明記し、全 4 比較プリセットを再計測・30 ファイル `pytest`（`352 passed`）を再検証。
  - **3 周目（`review_r3_out.txt`、無省略全差分 `full_diff_r3.txt`）**: 判定 **「直してからマージ」**
    - 3 周目で指摘された下記 6 項目をすべて修正・検証した上で、`GEMINI.md` の 3 周停止規則（4 周目の自動ループは回さない）に従い停止：
      1. `vreplay/tactics.py`（`_snaps`）: `reason in ("dup_confirmed", "low_yolo_conf")` の未確定点を集計から除外し、時間窓を `<= 2.6s` から `<= 0.55s` に短縮、確定点および採用済み未確定点同士の両方と `<= 0.02` 重複除外を追加。
      2. `vreplay/track.py`（`_dets_by_key`）＆ `tests/test_accuracy_stage3a.py`: `_dets_by_key` 688 行目 `if e.get("agent") and e.get("team") in (1, 2):` が `agent=None` を通さないことを確認し、`TR.build()` の出力キー全件に `assert all(k[1] for k in trk)` と `_snaps` 別時刻・重複・除外ガードのテストを追加。
      3. `config/default.yaml`: `snap_min_face` コメントの数値を再計測後の `+3.34pt・CL-P +0.06pt` へ更新し、推奨プリセット注記へ `yolo_unid_conf: 0.25` と評価用 `0.15` キャッシュの差異を明記。
      4. 本書（冒頭・§4）に 1 秒格子 SW `46→49 (+3)` の併記、H43 Raw が確定 ID のみでスナップの劣化なし根拠は実質 Track `5f/42 配置` である点の明記、`yolo_unid_conf: 0.25` の残余件数差異注記を追記。

## 相談票（3周停止規則・最終確認）
- **停止理由**: `GEMINI.md` の自動改善ループ上限（3 周目 `review_r3_out.txt` が「直してからマージ」判定）に到達。
- **到達状態**: 3 周目の「必ず直すこと」3 件・「できれば直すこと」3 件はすべて `vreplay/tactics.py`・`config/default.yaml`・`tests/test_accuracy_stage3a.py`・`docs/tasks/accuracy-stage3a.md` へ反映し、オフライン 30 ファイル `pytest`（`352 passed, 0 failed in 65.58s`）で通過確認済み。なお `AG.match` / `TR.build` 自体は 2 周目修正時点から未変更のため、`dev130`・`H43`・`25R` の各精度値は不変（`config/default.yaml` の本番既定フラグもすべて `false`）。
- **ユーザー判断待ち**: 変更差分・本完了レポートを確認のうえ、`task/accuracy-stage3a` をそのまま採用・PR 化するか、追加の 1 回確認レビューを行うかをご判断ください（ルールどおりマージ・push・PR 作成・Argon 相談は未実施）。
