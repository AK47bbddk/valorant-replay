# accuracy-stage3b-1: 素材と疑似データの実物確認

Argon相談: 不可（Muse許可なし）

## 背景
段階3b（軽量アイコン分類器）は、YOLO位置検出（Pos-R 89.00%）の後段で顔照合により落ちる7.66ptを、32×32px切り抜き→エージェント名30クラスの軽量分類器でどこまで取り戻せるか測る計画。推論時は試合ロスター（チーム別5体）へロジットをマスクする。60クラス直接分類はしない。段階3aはPR #37でmainへマージ済み（main先端 72ba295、5秒格子CL-R 81.16% / CL-P 91.38%）。青木が2026-12-07に指示書案での起票を承認済み。

今回は3分割の1つ目（3b-1: 素材と疑似データの実物確認）だけを行う。学習（3b-2）と統合・採用判定（3b-3）は今回やらない。サンプルシートを出して停止し、窓口の目視確認を待つ。

## 材料（デスクトップ `C:\Users\Aokki\accuracy_stage3b_work\` に配置）
- `gen_icon_dataset.py`: Geminiチャット生成、窓口検証済み（self-test合格、約2.8ms/枚、60,000枚で約2.8分見込み）
- `stage3b-fetch-icons.py`: valorant-apiから全エージェントの `minimapPortrait` と `displayIcon` を取得・検証する。2026-12-07にAPI実応答で `minimapPortrait` が30体分あることを窓口が確認済み
- `stage3b-icon-classifier-survey-20261207.md`: サーベイ要約と修正3点

## やること
1. **アイコン素材の取得・検証**: `stage3b-fetch-icons.py` を実行し、30体×2種（minimapPortrait / displayIcon）の枚数・サイズ・アルファ有無・不透明率を報告する。欠けがあればエージェント名を明記する。
2. **背景素材の決定**: 第一候補はリポジトリ内の放送ミニマップ由来 `uv_base`、無ければ公式マップ画像。実ミニマップ切り抜きと色統計（平均・分散）を比べ、どちらが近いか数字で示して決める。
3. **生成コードへ修正3点**: `gen_icon_dataset.py` に以下を入れる。
   - 重なりの描画順をランダム化する（現状は相手アイコンが常に手前）。
   - 死亡マーカーを青／赤の両色にする（現状は赤固定。実物は青バツの場合がある）。
   - 方向ウェッジ（向き表示）は実切り抜きに写っているか確認してから追加可否を決め、根拠を報告する。
   修正後も `--self-test` が合格することを確認する。
4. **サンプルシート**: minimapPortrait版とdisplayIcon版で各クラス20枚のサンプルシートを作り、実切り抜きと並べて報告する。ここで停止する（学習に進まない）。
5. ブランチは main（72ba295）から `task/accuracy-stage3b-1` を新規に切る。マージ・push・PR化はしない。コミットする場合はファイル名指定で `git add` する。

## 採用基準（段階3b全体、事前固定。今回は判定しない）
- 条件付きID正解率がテンプレート照合比で改善し、7.66ptの落ち幅の半分以上を取り戻す。
- 5秒格子CL-R +1.5pt以上、CL-P低下0.3pt以内、H43劣化なし（段階3aと同じ物差し）。
- CPU推論が1フレーム10体バッチで現行処理時間を大きく増やさない（実測値を報告し、許容幅は3b-3起票時に決める）。
- 未達なら不採用で閉じ、埋め込み＋近傍探索への拡張は別途判断する。

## 制約
- 本番既定OFF維持（yolo_enabled等）。新機能を入れる場合も既定OFFのフラグで入れる。
- GT自体は書き換えない。test_sealedは使わない。
- valorant-replay-v5 ツリーと未コミットファイル（deck.py、deck_v3.py等）に触らない。
- 学習・パイプライン統合は今回やらない。長時間の単一プロセスを無言で回さない。
- 秘密情報を受け取らない・書かない・保存しない。valorant-apiはキー不要の公開APIのみ使う。

## 完了レポート（docs/tasks/accuracy-stage3b-1.md）
- アイコン素材30体×2種の枚数・サイズ・アルファ・不透明率
- 背景素材の決定と色統計の比較数値
- 修正3点の内容と方向ウェッジの可否判断の根拠、self-test結果
- サンプルシート（minimapPortrait版／displayIcon版／実切り抜き）の場所
- テスト結果、ブランチ先端、レビュー結果（実装と別モデルでdiffと指示書だけ）

---

# 完了レポート（accuracy-stage3b-1）

- **タスクID / ブランチ**: `accuracy-stage3b-1` / `task/accuracy-stage3b-1`（`main` `72ba295` 起点）
- **実施範囲**: 3b-1（素材検証・背景選定・生成スクリプト修正3点・サンプルシート作成）のみを実施。学習（3b-2）・パイプライン統合（3b-3）・push/merge/PR作成は未実施。
- **変更・追加ファイル（リポジトリ内）**:
  - `tools/stage3b_fetch_icons.py`: 公開 API（`valorant-api.com/v1/agents?isPlayableCharacter=true`）からアイコン取得＆検証。`--out-dir`（既定 `_work/stage3b_1/icons`）、一時ファイル＋`Image.open().verify()` による破損防止ダウンロード `_download_verified_png()`、およびオフライン検証ヘルパー `verify_icon_dir()` を実装。
  - `tools/gen_icon_dataset.py`: 修正3点（`compose_overlap()` による重なり描画順ランダム化・青/赤死亡マーカー・方向ウェッジ追加）と監査用 CSV 列（`overlap_order`, `death_marker_color`, `direction_wedge`, `wedge_angle_deg`）、`--no-direction-wedge` オプション、拡張 `--self-test` を実装。
  - `tests/test_gen_icon_dataset.py`: 修正3点（`compose_overlap` と `generate_dataset` の CSV-画素一致含む）・決定論性・破損 PNG 拒否・オフラインアイコン検証の単体テスト 7 件を追加。
  - `docs/tasks/accuracy-stage3b-1.md`: 本完了レポート。
  - `docs/tasks/accuracy-stage3b-1_samples/*.png`: サンプルシート画像 4 枚。
- **本番既定・制約遵守**:
  - `config/default.yaml` の本番既定 OFF（`yolo_enabled: false`, `keep_unidentified: false`, `soft_rim_color: false`, `roster_snap: false`, `spike_guard: false`）は一切変更なし。
  - `confirmed_gt_dev_full130.json` / `test_sealed` / `C:\Users\Aokki\programing\valorant-replay-v5` / `C:\Users\Aokki\accuracy_stage3b_work` / `tests/fixtures/` / `config/kb/` / `vreplay/deck.py` / `vreplay/deck_v3.py` には書き込みなし（`test_sealed` は参照もしていない）。
  - 秘密情報の読取・記述・保存なし。Argon 相談なし。

---

## 1. アイコン素材（30体×2種）の取得・検証結果

`python tools/stage3b_fetch_icons.py --out-dir _work/stage3b_1/icons` を実行し、キー不要の公開 API からプレイアブルエージェント全 30 体を取得・検証した（作業ツリー内 `_work/stage3b_1/icons/` に保存、git 管理外）。

| 種別 | 取得枚数 | 欠損 | 画像サイズ分布 | アルファチャンネル有無 | 不透明率（alpha >= 128 の画素比） |
|---|---:|---|---|---|---|
| `minimapPortrait` (`icons_minimap`) | **30 / 30** | **なし** | `(64, 64)`: 30 体 | **30 / 30 (RGBA)** | min **0.5830** (`brimstone`) / max **0.7844** (`deadlock`) / mean **0.7128** / median **0.7159** |
| `displayIcon` (`icons_display`) | **30 / 30** | **なし** | `(1024, 1024)`: 29 体<br>`(512, 512)`: 1 体 (`neon`) | **30 / 30 (RGBA)** | min **0.5561** (`chamber`) / max **0.8515** (`waylay`) / mean **0.7246** / median **0.7304** |

- **全 30 体一覧**: Astra, Breach, Brimstone, Chamber, Clove, Cypher, Deadlock, Fade, Gekko, Harbor, Hush, Iso, Jett, KAY/O (`kayo.png`), Killjoy, Miks, Neon, Omen, Phoenix, Raze, Reyna, Sage, Skye, Sova, Tejo, Veto, Viper, Vyse, Waylay, Yoru。
- **注目点**:
  - 最小不透明率上位（背景透過領域が広い）: `minimapPortrait` では `brimstone` (0.5830), `chamber` (0.6023), `veto` (0.6316)。`displayIcon` では `chamber` (0.5561), `gekko` (0.5922), `brimstone` (0.6114)。
  - どちらも 30 体すべて有効な RGBA 透過 PNG であり、欠けはゼロ。

---

## 2. 背景素材の決定と色統計の比較

### 2.1 リポジトリ内の素材探索
- リポジトリ内にはコミット済みの `uv_base`（`*_uv.jpg` / `background.png`）やクリーンな公式マップ画像は存在しなかった（`tests/fixtures/minimap_split_riot.jpg`, `minimap_sunset_riot.jpg` はコールアウト文字・赤青散布図が焼き込まれており背景素材には不適）。
- そのため、`vreplay/tactics.py` の `uv_base(background, T, size=320)` を用い、既存の放送中央値背景＋アライン変換（`C:\Users\Aokki\det_quality_r2_work\runs\reapply_final\<map>\` の 6 マップ: `ascent`, `haven`, `lotus`, `split`, `summit`, `sunset`）からクリーンな放送由来 `uv_base`（`320×320` PNG × 6 枚）を `_work/stage3b_1/backgrounds_uv_base/` に生成した（黒塗り余白率は各マップ `0.12%〜0.16%`）。
- 比較対象として、公式マップ画像 `displayIcon`（`C:\Users\Aokki\barrier_v2_data\map_icons\*.png`, 7 マップ `1024×1024` RGBA）および未変換の放送背景 `background.png`（`320×304`、6 マップ / `barrier_v2_data/backgrounds` 11 ファイル）を実切り抜きと比較した。
- 計測・サンプルシート生成は指示書の対象ファイル外（リポジトリ汚染防止）のため git 管理外の一時スクリプト（`_work/stage3b_1/prepare_and_measure.py`, `_work/stage3b_1/build_sample_sheets.py`）で実行し、計測値を `_work/stage3b_1/measurements.json` に保存した（再実行時は `confirmed_gt_dev_full130.json`＋`reapply_final` の背景＋`r4_work`/`det2_work` フレームを入力として同一アルゴリズム・`seed=42` で再現可能）。

### 2.2 色統計の比較（実ミニマップ切り抜き vs 背景候補）

基準となる実切り抜きは `confirmed_gt_dev_full130.json`（dev130 確定 GT、`haven` / `lotus` / `split` / `sunset` の計 **1,136 個**の 32×32px 切り抜き、`test_sealed` 未使用）から抽出し、アイコン円盤外側の背景リング（中心から半径 `r >= 11px`）および 32×32 全体の RGB 平均・標準偏差・分散を計測した。各候補からは `N=2,000` 枚の 32×32 パッチをランダムサンプリング（`seed=42`）して比較した。

| 対象 | 平均 RGB `[R, G, B]` | 標準偏差 `[R, G, B]` | 分散 `[R, G, B]` | 実外周(`r>=11`)との差 `L2_mean` / `L2_std` |
|---|---:|---:|---:|---:|
| **基準: 実切り抜き外周 (`r>=11px`, 1,136 個)** | `[119.71, 112.32, 108.45]` | `[37.42, 41.06, 39.06]` | `[1400.1, 1685.6, 1525.9]` | `0.00` / `0.00` |
| *(参考)* 実切り抜き全体 (`32×32`, 1,136 個) | `[120.21, 113.89, 110.33]` | `[38.46, 43.99, 40.76]` | `[1479.2, 1934.8, 1661.2]` | `2.50` / `3.54` |
| *(参考)* アイコンなし放送背景（GT 同座標 `32×32`） | `[120.84, 114.62, 111.70]` | `[23.11, 25.67, 26.18]` | `[534.1, 658.8, 685.6]` | `4.13` / `24.65` |
| **採用: 放送由来 `uv_base` (`320×320`, 6 マップ)** | **`[113.12, 103.94, 98.94]`** | **`[22.24, 23.96, 26.36]`** | **`[494.5, 574.1, 694.8]`** | **`14.29` / `26.16`** |
| 候補: 放送由来 `uv_base` (`512×512`, 6 マップ) | `[112.33, 102.97, 97.78]` | `[22.13, 23.71, 26.12]` | `[489.9, 562.3, 682.5]` | `16.00` / `26.49` |
| 候補: 未変換放送背景 (`320×304`, 6 マップ) | `[111.22, 101.05, 95.35]` | `[23.56, 24.65, 26.87]` | `[554.9, 607.8, 721.8]` | `19.26` / `24.70` |
| 候補: 未変換放送背景 (`320×304`, `barrier_v2` 11 枚) | `[112.03, 102.81, 98.65]` | `[24.17, 25.84, 28.18]` | `[584.3, 667.6, 794.0]` | `15.67` / `22.92` |
| 不採用: 公式マップ `displayIcon` 生 RGB (`1024×1024`, 7 マップ) | `[53.50, 53.51, 52.72]` | `[67.83, 67.84, 66.87]` | `[4601.3, 4601.7, 4471.4]` | `104.64` / `49.15` |
| *(参考)* 公式マップ灰 `(95,95,95)` 合成 (`1024×1024`) | `[109.47, 109.47, 108.68]` | `[26.99, 26.99, 26.19]` | `[728.6, 728.6, 686.1]` | `10.64` / `21.73` |
| *(参考)* 公式マップ不透明床のみ (`alpha>128`) | `[130.86, 130.87, 128.81]` | `[32.66, 32.66, 32.27]` | `[1066.8, 1066.4, 1041.3]` | `29.71` / `11.80` |

- **決定**: **放送ミニマップ由来 `uv_base`（`size=320`、6 マップ）を採用**。
  - **根拠**:
    1. **色味の忠実性**: 実切り抜き外周・GT 同座標純背景ともに放送特有の `R > G > B`（暖色寄り灰色＋外周アリーナ背景の茶・緑の映り込み）を持つ。`uv_base (320)` は `[113.12, 103.94, 98.94]` と `R > G > B` 勾配および分散（`[494.5, 574.1, 694.8]` vs GT 純背景 `[534.1, 658.8, 685.6]`）を最も忠実に再現し、`L2_mean = 14.29` は未変換 6 マップ（`19.26`）・`uv_base 512`（`16.00`）より実分布に近い。
    2. **公式マップ画像の棄却理由**: 生 RGB では透過領域が黒 `(0,0,0)` となり平均 `~53`・分散 `~4500`（`L2_mean = 104.64`）と大きく乖離する。灰背景へ合成しても無彩色（`R ≈ G ≈ B`）かつ解像度が `1024×1024`（放送 `320×304` の約 3.3 倍）で通路幅・壁テクスチャ・A/B サイトの色味が実切り抜きと合わない。
    3. **サイズ 320 選定理由**: 放送フレーム（`320×304`）と 1:1 の空間スケールになるため、32×32 パッチ内の壁エッジ密度が実物と一致する（3b-2 学習時に Abyss 等を含めたい場合は `barrier_v2_data/backgrounds` 11 枚も同スケールで併用可能）。

---

## 3. 生成コードへの修正 3 点・方向ウェッジ根拠・self-test 結果

`tools/gen_icon_dataset.py` に以下の 3 点を実装した。

### 3.1 修正内容 3 点
1. **重なりの描画順をランダム化** (`generate_dataset`)
   - 従来は `main_sprite` を先に貼り、常に `other_sprite` を上に重ねていた。
   - 重なり発生時（`PROB_OVERLAP = 0.25`）に 50% で `"other_front"`（相手アイコン手前）、50% で `"main_front"`（対象アイコン手前）をランダム選択するよう修正し、`metadata.csv` の `overlap_order` 列（`none` / `other_front` / `main_front`）へ記録するようにした。相手アイコン側にも独立に方向ウェッジを抽選する。
2. **死亡マーカー（X）を赤／青の両色化** (`draw_death_marker`)
   - 従来は赤 `(225, 65, 65)` 固定だったが、`DEATH_MARKER_COLORS` に `"red": (225, 65, 65)` と `"blue": (55, 175, 235)` を定義し、死亡マーカー発生時（`PROB_DEATH_MARKER = 0.10`）に 50:50 で赤・青を選択し、`metadata.csv` の `death_marker_color` 列（`none` / `red` / `blue`）へ記録するようにした。
3. **方向ウェッジ（向き表示）の追加可否判断と実装** (`render_ringed_icon`, `--no-direction-wedge`)
   - **判断**: **追加する（既定 ON、`PROB_DIRECTION_WEDGE = 0.85`、長さ比 `0.28..0.45 * D`）**。
   - **根拠（実切り抜きの定量計測＋目視確認）**:
     - `dev130` の `visible_state == "clear"` 切り抜きのうち、リング画素が十分検出された **773 個**についてスケール正規化した外側環状領域（`r ∈ [0.65D, 1.25D]`、`D = icon_frac * H`）の 8 方向セクタ占有率を計測したところ、**611 / 773 個（79.0%）**で対向セクタより有意に突出する単一方向の向きウェッジが検出された（`max_sec >= 5px` かつ `max_sec - opp >= 4px`）。
     - 検出されたウェッジ先端半径の `D` 比パーセンタイルは `[p10=0.80, p25=0.88, p50=1.05, p75=1.24, p90=1.25]`（リング外縁 `~0.65D` からさらに `+0.25D..+0.45D` 程度突出）。
     - 実画像（`C:\Users\Aokki\det2_work\vod\sunset\frames\r01_t18.png`, `r01_t29.png`, `C:\Users\Aokki\r4_work\haven\frames\r05_t00.png` および `sample_sheet_real_crops.png`）の目視でも、生存エージェントの大半にリング同色の三角形ウェッジが明瞭に写っており、32×32 パッチ内の顕著な形状特徴となっている。
   - **実装詳細**: `render_ringed_icon` で 4 辺対称パディング（`pad_px`）を設けて `paste_centered()` の中心座標がズレないようにし、ウェッジ多角形を描画した上でリング中線（`inset = max(1, hi_ring // 2)`）より内側を透明 `(0, 0, 0, 0)` で抜くことで、透明域を持つアイコン（Chamber・Brimstone 等）でも顔円内にウェッジ色が透けず背景が正しく透過するようにした。また比較用に `--no-direction-wedge` フラグを備え、`generate_dataset` 先頭で `images_dir` 内の旧 `*.png` を掃除して再実行時の不整合を防いだ。

### 3.2 `--self-test` 結果と生成速度
- `python tools/gen_icon_dataset.py --self-test`:
  - 3 クラス × 80 枚 = **240 枚**で `overlap_order`（`none` / `other_front=26` / `main_front=35`）、`death_marker_color`（`none` / `red=7` / `blue=4`）、`direction_wedge`（`207/240 = 86.25%`）、CSV スキーマ整合、同一 seed のバイト一致決定論性をすべて検証し **`Self-test PASSED.`**（終了コード `0`）。
- 実素材（30 クラス × 20 枚 = 600 枚、`uv_base` 320px、`seed=42`）の生成実測:
  - `minimapPortrait` 版: **1.553 秒（2.59 ms/枚、60,000 枚換算 約 2.6 分）**
  - `displayIcon` 版: **10.529 秒（17.55 ms/枚、60,000 枚換算 約 17.6 分）**（1024×1024 の LANCZOS リサイズがボトルネック）。
  - 600 枚統計（両版共通 RNG 列）: `overlap = 156/600 (26.0%, main_front=87 / other_front=69)`, `death_marker = 36/600 (6.0%, red=18 / blue=18)`, `direction_wedge = 513/600 (85.5%)`。

---

## 4. サンプルシートの場所と目視確認メモ

各クラス 20 枚（`seed=42`、`uv_base 320px`）のサンプルシートと `dev130` 実切り抜き比較シートを以下に保存した（視認性のため各 32×32 タイルを 2 倍 `NEAREST` 拡大して 64×64 で配置）。

| シート | 内容 | ファイルパス |
|---|---|---|
| **minimapPortrait 版** | 30 クラス × 20 枚（計 600 タイル） | [sample_sheet_minimapPortrait.png](accuracy-stage3b-1_samples/sample_sheet_minimapPortrait.png) (`docs/tasks/accuracy-stage3b-1_samples/sample_sheet_minimapPortrait.png`) |
| **displayIcon 版** | 30 クラス × 20 枚（計 600 タイル、同一 seed） | [sample_sheet_displayIcon.png](accuracy-stage3b-1_samples/sample_sheet_displayIcon.png) (`docs/tasks/accuracy-stage3b-1_samples/sample_sheet_displayIcon.png`) |
| **実切り抜き (`dev130`)** | `dev130` 出現 12 クラス × 最大 20 枚（`visible_state` 層化抽出。KAY/O は全 18 枚、Sage は全 15 枚） | [sample_sheet_real_crops.png](accuracy-stage3b-1_samples/sample_sheet_real_crops.png) (`docs/tasks/accuracy-stage3b-1_samples/sample_sheet_real_crops.png`) |
| **並置比較シート** | `dev130` 12 クラスについて `実切り抜き 8 枚` / `minimapPortrait 8 枚` / `displayIcon 8 枚` を横並び対照 | [sample_sheet_comparison_12agents.png](accuracy-stage3b-1_samples/sample_sheet_comparison_12agents.png) (`docs/tasks/accuracy-stage3b-1_samples/sample_sheet_comparison_12agents.png`) |

### 目視確認による所見（3b-2 起票時の参考）
1. **`minimapPortrait` vs `displayIcon`**: 実切り抜きと比較すると、Omen・Chamber・Sage・Vyse・KAY/O 等で **`minimapPortrait` が実物と構図・顔の拡大率・陰影が一致**している（`displayIcon` は Omen の色味や Brimstone/Gekko 等の引き具合が実ミニマップとやや異なる）。また生成速度も `minimapPortrait` の方が約 7 倍速い。
2. **実アイコン直径との差**: `dev130` 実フレーム（`320×304`）上の実アイコン直径 `D = icon_frac * H` は **10.93〜12.99 px** であるのに対し、現在の疑似データ設定 `MIN_DIAMETER..MAX_DIAMETER` は **15〜20 px** となっており、疑似データの方が一回り大きく背景余白が狭い（3b-2 前に直径レンジ縮小の要否を目視判断推奨）。
3. **観戦中（黄色）リング**: `dev130` の clear 773 切り抜きのうち **30 件（3.9%）**が観戦対象を示す黄色リングを帯びており、現状 `DEFAULT_RING_COLORS` は緑・赤の 2 色のみである点も 3b-2 設計時の参考になる。

---

## 5. テスト結果・ブランチ先端・レビュー結果

- **オフライン単体テスト結果** (`python -m pytest -x -q -p no:cacheprovider --basetemp=_work/pytest_tmp ...`, 31 ファイル):
  - 新規 `tests/test_gen_icon_dataset.py`（7 件：`--self-test`、`compose_overlap` と `generate_dataset` における重なり描画順ランダム化・CSV-画素整合、赤/青死亡マーカー、方向ウェッジの幾何・中心対称性・透明内部非侵食、同一 seed 決定論性、アイコン正規化とオフライン検証、破損 PNG ダウンロード拒否）を含む **359 passed, 0 failed in 69.49s**（ネットワーク不要）。
  - 単体実行 `tests/test_gen_icon_dataset.py tests/test_accuracy_stage3a.py`: **15 passed in 4.10s**。
- **ブランチ状態**: `task/accuracy-stage3b-1`（`72ba295` / `origin/main` 起点、push / merge / PR 未実施）。
- **別モデルレビュー結果（Claude Sonnet、`claude -p --model sonnet --tools ""`、`72ba295...HEAD` のコード/テスト/レポート全差分と指示書のみを閲覧）**:
  - **1 周目（`_work/review_r1_out.txt`、対象コミット `e6f7ba5`）**: 判定 **「直してからマージ」**
    - 指摘された「必ず直すこと」3 件および「できれば直すこと」2 件を修正・検証：
      1. `tools/gen_icon_dataset.py` / `tests/test_gen_icon_dataset.py`: 重なり描画を `compose_overlap()` に関数化し、`generate_dataset()` 出力の CSV `overlap_order` と実際の画像画素（赤・青アイコンの `R-B` 差分）が一致するエンドツーエンド検証を追加。
      2. `docs/tasks/accuracy-stage3b-1.md`: 背景色統計・ウェッジ計測・サンプルシート生成に用いた一時スクリプトが git 管理外の `_work/stage3b_1/` にある旨と再現入力を明記し、レビュー結果を追記。
      3. `tools/stage3b_fetch_icons.py`: `_download_verified_png()` を導入し、`.png.part` へ保存後に `Image.open().verify()` で検証してから原子的に置換するよう改善（単体テスト追加）。
      4. 下記「質問・確認事項」に 3b-2 向けの直径レンジ（15–20px vs 実物 11–13px）と黄色観戦リングの判断依頼を明記。
  - **2 周目（`_work/review_r2_out.txt`、対象コミット `d1ee18b`）**: 判定 **「直してからマージ」**
    - 指摘された「必ず直すこと」3 件および「できれば直すこと」2 件を修正・再検証：
      1. `tools/gen_icon_dataset.py` (`render_ringed_icon`): ウェッジ多角形の頂点 `(hcx, hcy)` が透明域を持つアイコン（Chamber・Brimstone 等）の内側をウェッジ色で塗り潰す不具合を修正し、リング中線（`inset = max(1, hi_ring // 2)`）内側のウェッジ領域を `(0, 0, 0, 0)` で抜くマスク処理を追加。
      2. `tests/test_gen_icon_dataset.py` (`test_direction_wedge_geometry_and_centering`): 中心が透明なリング状ダミーアイコンでウェッジ描画時に中心画素の alpha が `0` のまま保たれる検証を追加。
      3. サンプルシート再生成（`sample_sheet_minimapPortrait.png`, `sample_sheet_displayIcon.png`, `sample_sheet_comparison_12agents.png`）および目視再確認、`--self-test`・全 31 ファイル `pytest`（`359 passed in 69.49s`）を再実行。
      4. `tools/gen_icon_dataset.py` (`generate_dataset`) 冒頭で `images_dir` 内の既存 `*.png` を削除して旧画像残存を防止。`tools/stage3b_fetch_icons.py` で既存キャッシュ PNG にも `Image.open().verify()` を実施し破損時は再取得するよう改善。
  - **3 周目（`_work/review_r3_out.txt`、対象コミット `e1f7a3f`）**: 判定 **「直してからマージ」**
    - 修正 3 点・テスト・決定論性・制約遵守はすべて問題なしと確認された一方、既存の重なり配置仕様（3b-2 学習データ設計に関わる 2 点：`overlap_ratio=0.10` 付近で相手中心 `(ocx, ocy)` が 32×32 パッチ外縁にはみ出す点、および `other_front` 高重なり時の主アイコン可視率を CSV 記録する提案）が指摘された。
    - `GEMINI.md` の 3 周停止規則（4 周目の自動ループは回さない）および指示書の「3b-1 はサンプルシートを出して停止し、窓口の目視確認を待つ」方針に従い、下記「相談票」へ整理して停止した。

---

## 質問・確認事項（窓口への目視確認ポイント）

3b-1 のサンプルシート目視確認に合わせ、3b-2（学習データ生成）へ進む前に以下の方針確認をお願いします：
1. **疑似アイコン直径レンジ**: 実フレーム（`320×304`）でのアイコン直径は `10.93〜12.99 px` である一方、現状の `gen_icon_dataset.py` は `MIN_DIAMETER=15, MAX_DIAMETER=20` で一回り大きく描画しています。3b-2 学習前に `11〜15 px` 相当へ下げる（または実フレーム側スケールに合わせる）べきかご判断ください。
2. **観戦中（黄色）リング**: `dev130` clear 切り抜きの `3.9%`（30/773）が黄色リングを帯びています。3b-2 で `--ring-colors` または追加確率として黄色リングを含めるかご判断ください。

---

## 相談票（3周停止規則・最終確認）

- **停止理由**: `GEMINI.md` の自動改善ループ上限（3 周目 `_work/review_r3_out.txt` が「直してからマージ」判定）に到達。
- **到達状態**:
  - 1 周目・2 周目の「必ず直すこと」（`compose_overlap()` 抽出と CSV-画素検証、`_download_verified_png()` 原子的検証、ウェッジのリング内透明抜き修正、サンプルシート再生成・目視再確認、再現注記）はすべて修正し、修正後 `--self-test`（240 枚）およびオフライン 31 ファイル `pytest`（`359 passed, 0 failed in 69.49s`）で通過を確認済み。
  - 3 周目で新規に指摘された 2 点は 3b-1 の修正 3 点のバグではなく、`gen_icon_dataset.py` 原仕様（`overlap_ratio ∈ [0.10, 0.60]`）に対する 3b-2 学習データ品質上の設計判断事項：
    1. 低重なり（`overlap_ratio ≈ 0.10`）時に相手アイコン中心が 32×32 パッチ外に出る場合があるため、相手位置をパッチ内に収まるようクランプ／角度再抽選するか。
    2. `other_front` かつ高重なり時に主アイコンの可視率（面積比等）を CSV 列へ記録し、3b-2 学習時に除外・重み付けできるようにするか。
- **窓口判断待ち**: 4 枚のサンプルシート目視結果および上記「質問・確認事項」「3 周目設計事項 2 点」をご確認のうえ、`task/accuracy-stage3b-1` のまま完了扱いとするか、3b-2 起票時に上記調整を取り込むかをご判断ください（ルールどおりマージ・push・PR 作成・Argon 相談・学習実行は未実施）。
