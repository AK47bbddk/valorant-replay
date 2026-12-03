# tracking-measure-r1 指示書: 可視カバー率と Precision 併記の測定基盤

- ブランチ: `task/tracking-measure-r1`（ベース = detector-r2 先端 `0ac29e5`）
- 担当: 実装 = Agy Gemini 4 Hydrogen（`gemini-4-hydrogen-medium` 固定）／レビュー = Agy 側 Claude Sonnet 5.5 Medium（`claude-sonnet-5-5-medium` 固定、diff と指示書だけ、編集・コミットしない）／目視分類 = 窓口（Muse）
- push・PR・マージはしない（コミットまで）

## 背景

- `tracking-detector-r3` の `vis_ov` は、カバー率が `det 81.8%`／`any 99.1%` に見えたが、Precision 目視検証で新規回復分の本物率が 22.5% しかなく不採用になった（最終結果は `docs/tasks/tracking-detector-r3.md` 参照）。教訓: `track_coverage` の `det`／`any` は点の存在で数えるため、誤同定でも上がる。
- 現在の到達点は detector-r2 条件（全 6 マップ再生成同士で `det 77.1%`／`any 97.6%`／`whole 0`、25 ラウンド・分母 7,433 選手×秒）。
- 青木の判断基準（2026-12-03）: アイコンが重なって人間の目でも見えないものは検知できなくてよく、見える範囲で検知できればよい。
- 本タスクは検知器本体には触らず、測定の物差しを先に直す。以後の検知タスクの採用判定は、カバー率＋可視カバー率＋Precision サンプルの 3 点セットで行う。

## 最初に読むもの

- `docs/tasks/tracking-detector-r3.md`（特に「最終結果: vis_ov 不採用」セクション）
- `docs/tasks/tracking-detector-r2.md`（r1／r2 条件の定義: r1 条件 = `thr 0.58`・`cand_nms 0.55`・`neg_diff 0.15`、r2 条件 = それに `neg_diff 0.20`）
- `tools/track_coverage.py` と `tools/track_measure.py` の現行実装
- VM 側の `~/workspace/valo-check/det3-final/precision_classification.md` と `det3_work/precision/cases_extract.py`（今回一般化する手作業の進め方。デスクトップ側の控えは `C:\Users\Aokki\det3_work\precision\` にある）

## データの所在（すべて既存の作業コピー。live の測定データには書き戻さない）

- r2 条件の再生成: `C:\Users\Aokki\det3_work\runs\off_r2`（マップ別に `detections.json`／`report.json`／`background.png`）
- r1 条件の再生成: `C:\Users\Aokki\det2_work\runs\A_r1`
- r2 条件の再生成（det2 側）: `C:\Users\Aokki\det2_work\runs\B_020_only`
- 正解側の保存済み軌跡: `C:\Users\Aokki\barrier_v2_data\tracks\openings_mass.json`（`track_coverage.py --saved` の既定値）
- フレーム画像: `C:\Users\Aokki\r4_work\<map>\frames\r<RR>_t<TT>.png`（haven／lotus／split）、`C:\Users\Aokki\det2_work\vod\<map>\frames\`（ascent／summit／sunset）

## やること

### 1. 可視カバー率の定義と実装（`tools/track_coverage.py` の拡張）

- `--visible` フラグを追加する。既定の出力表と `--json` の既存フィールドは壊さない（追加は任意フィールドとして足す）。
- 対象の player-second は現行の分母（生存秒）と同じ集合。条件（base／new(config) 等）の軌跡について、player-second ごとに次を判定する。
  - 正解位置: 保存済み軌跡の当該 (team, agent) の点のうち、当該秒 t（整数秒）に最も近い点ではなく、軌跡点の時刻を整数秒に丸めて t と一致する点を使う。無ければその player-second は「判定不能」とし、可視分母から外して件数を別掲する。
  - 遮蔽: 同一 (map, round, t) で、他の生存選手（正解位置が当該秒にある者）との中心間距離の最小値が `k * D` 未満なら遮蔽とする。`D` は測定対象データの `detections.json` の `icon_frac`。距離は検出・保存軌跡と同一座標系のユークリッド距離。`k` は **0.5 と 1.0 の 2 水準**を併記する。
  - 可視カバー率: 遮蔽でない player-second のうち `det`（可視 det）／`any`（可視 any）が取れた割合。遮蔽分の det／any、判定不能の件数も併記する。全体＋マップ別に出す。
- 定義の根拠と限界を本指示書の「定義メモ」に書いたとおりにし、実装側で変えない。変える必要が出たら止めて相談票。
- 単体テストを追加する（合成データで遮蔽判定・可視集計・判定不能の扱いを検証）。

### 2. 欠けの原因別内訳（`tools/track_coverage.py` の拡張）

- `--causes` フラグを追加する。対象は指定条件（既定は `new(config)`）の軌跡で `any` が取れなかった player-second（欠け）。
- 各欠けを、当該フレームの生検出（測定対象データの `detections.json`）と正解位置から、次の優先順位で 1 つに分類する。
  1. **遮蔽**: 上記 1.0D 基準で遮蔽されている。
  2. **僅差 margin**: 正解位置から 1.0D 以内に、他エージェント名義の `found` がある（候補は正しい場所に立ったが他エージェントに割り当てられた）。
  3. **候補未生成**: 正解位置から 1.0D 以内に `found` が無い。うち「1.0D 以内に `unassigned` ドットがある」件数を内訳として別掲する。
  4. **その他**: 当該 (team, agent) の `found` が当該フレームにあるのに軌跡で落ちた、等。
  - 正解位置が無い欠けは「判定不能」として別掲する（4 分類に押し込まない）。
- 集計は選手×秒で、全体＋マップ別。`--json` にも含める。
- 単体テストを追加する（合成データで 4 分類と優先順位を検証）。

### 3. Precision サンプル実測ツール（新規 `tools/precision_sample.py`）

`det3-final` の手作業（`cases_extract.py`）を一般化する。

- 引数: `--base-data`（条件 A の runs ディレクトリ）、`--cand-data`（条件 B）、`--n`（既定 40）、`--seed`（既定 20261203）、`--out`（出力ディレクトリ）、`--aggregate`（集計モード）。
- 差分抽出: `(map, round, t, team, agent)` が cand にあって base に無い `found` を母集団とする。
- サンプル: seed 固定の無作為抽出。再実行で同じサンプルになること。
- パネル生成: ケースごとに 1 枚の PNG を作る。内容は (a) フレーム全体に全 `found` のマーカー（対象は赤で強調）、(b) 対象周辺のズーム切り抜き、(c) 証拠テキスト（主張エージェント、`score`、最寄りの他検出のエージェント名・`score`・距離）。あわせて 4 件ごとのコンタクトシート PNG も作る。
  - フレーム画像の所在は「データの所在」のとおり。ファイルが無いケースはパネル無しとして `cases.json` にその旨を記録し、落とさない。
- 出力: パネル群、コンタクトシート、`cases.json`（id・map・round・t・team・agent・パネルパス・証拠）、分類テンプレート `classification.csv`（`id,verdict,note`、verdict は空）。
- `--aggregate`: 記入済み `classification.csv`（verdict ∈ 本物／誤同定／偽位置／重複）から Precision = 本物／分類済み総数 と内訳を集計し、表示＋JSON 保存する。
- 単体テストを追加する（差分抽出、seed 再現性、集計を合成データで検証。パネル描画そのものはテスト対象外でよい）。

### 4. 現在の到達点（detector-r2 条件）の再評価

- まず `off_r2` に対して従来測定（`new(config)`）が公称値（`det 5728`／`any 7254`／`whole 0`、分母 7433）と一致することを確認する。一致しなければ止めて相談票（以降の数字の前提が崩れるため）。
- 可視カバー率（2 水準）と原因別内訳を `off_r2` で実施し、結果を本指示書に記録する。
- Precision: `--base-data A_r1 --cand-data B_020_only` で差分→40 件サンプル→パネル生成まで行い、パネル・コンタクトシート・`cases.json`・`classification.csv` を VM の `~/workspace/valo-check/measure-r1/` へコピーする。**分類は窓口が行うので、ここで Phase 1 完了として報告する**（Precision の集計と最終記録は分類後に Phase 2 で行う）。
- r2 増分の Precision が著しく低い場合は、その事実をそのまま報告する（数字を丸めない）。

## 定義メモ（可視カバー率の根拠と限界）

- アイコンは直径 `D`（= `icon_frac`、幅比で約 0.036）の円として扱う。2 つの円は中心間距離 < `D` で重なり始め、< `0.5D` では相手の中心まで覆う水準の重なりになる。この 2 点を水準とする。
- 限界 1: 描画順（どちらが手前に描かれるか）はデータから決められない。重なっている側が常に隠れるわけではないので、遮蔽は「見えにくさ」の幾何学的な上限側の近似である。
- 限界 2: 敵味方を区別せず幾何学だけで判定する。同チーム同士の重なりも遮蔽として扱う。
- 限界 3: 正解側は保存済み軌跡であり、真の位置そのものではない。保存軌跡自体の欠けは「判定不能」に、誤りは遮蔽判定の誤りに混入しうる。
- 限界 4: 遮蔽判定は当該秒の正解位置だけで行い、前後フレームの動きは見ない。

## 触ってよいファイル

- `tools/track_coverage.py`、`tools/precision_sample.py`（新規）、`tools/` 配下の測定補助（必要な場合のみ）
- `tests/` の測定関連テスト（新規追加・既存の測定テストの追随）
- `docs/tasks/tracking-measure-r1.md`（本指示書）、`docs/BACKLOG.md`（measure-r1 行の追加と更新）
- 検知器本体（`vreplay/agents.py`、`vreplay/tactics.py`、`vreplay/track.py`、`config/`）は触らない。`tools/build_detections.py` は本ブランチに無いため、再生成が必要になったら既存 runs で足りない理由を相談票に書いて止まる（勝手に他 worktree から持ち込まない）。
- 外のファイルが必要になったら止めて、本指示書の末尾に相談票を書く。

## 進め方

- Phase 1（Hydrogen）: 項目 1〜3 の実装と単体テスト、項目 4 の再評価（公称値の一致確認、可視カバー率、原因別内訳、Precision のパネル生成と VM へのコピーまで）。`docs/BACKLOG.md` に measure-r1 行を追加する。完了したら止めて報告する。
- Phase 2（窓口）: コンタクトシートを見て 40 件を分類し、`classification.csv` に記入する。
- Phase 3（Hydrogen、短い起動）: `--aggregate` で Precision を集計し、結果を本指示書と BACKLOG に記録する。全体テストを実行する。
- Phase 4: Sonnet レビュー（diff と指示書だけ）。「必ず直すこと」だけ Hydrogen に戻して最大 3 周。

## 通すテスト

- 対象テスト: `tests/test_track_coverage_r1.py` と本タスクで追加した測定テスト。
- 全体: `python -m pytest -q`。失敗は既知の Windows 環境依存 5 件のみであること（`test_e2e_video`、`test_layout`、`test_light_import`、`test_warehouse_drive` ×2）。それ以外の失敗が出たら止めて相談票。

## 完了レポートの形（Phase 4 終了時）

判定（レビュー）／ブランチとコミット／可視カバー率の定義（閾値と根拠）／変えた・作ったファイルごとの 1 行／再評価の結果（可視カバー率、欠けの原因別内訳、r2 増分の Precision）／終わりの条件ごとの OK・NG・不明／テスト結果／周回数 n/3／使ったモデルと回数／範囲外変更の有無／秘密情報に触れていないこと／青木に決めてほしいこと。

---

## Phase 1 記録（2026-12-03）

### 1. 公称値との一致確認（`off_r2`）
- 対象: `C:\Users\Aokki\det3_work\runs\off_r2`（25 ラウンド）
- `new(config)`: `denom=7433`, `det=5728 (77.1%)`, `any=7254 (97.6%)`, `miss_whole=0`, `miss_start=0`, `miss_mid=46`, `miss_end=133`
- 判定: 公称値（`det 5728 / any 7254 / whole 0`、分母 7433）と **完全一致**。

### 2. 可視カバー率（`off_r2`、`new(config)`）
- 全体（`unknown=591`）:
  - `k=0.5`: `vis_denom=6608`, `vis_det=5473 (82.8%)`, `vis_any=6567 (99.4%)` / `occ_denom=234`, `occ_det=122 (52.1%)`, `occ_any=230 (98.3%)`
  - `k=1.0`: `vis_denom=5778`, `vis_det=4931 (85.3%)`, `vis_any=5740 (99.3%)` / `occ_denom=1064`, `occ_det=664 (62.4%)`, `occ_any=1057 (99.3%)`
- マップ別（`new(config)`）:
  - `ascent` (`unk=79`): `k=0.5` `vis 1450 (det 87.4% / any 99.7%)`, `occ 44 (54.5% / 100.0%)`; `k=1.0` `vis 1225 (90.9% / 99.7%)`, `occ 269 (65.8% / 100.0%)`
  - `haven` (`unk=109`): `k=0.5` `vis 806 (det 82.0% / any 99.4%)`, `occ 10 (50.0% / 100.0%)`; `k=1.0` `vis 728 (82.8% / 99.3%)`, `occ 88 (71.6% / 100.0%)`
  - `lotus` (`unk=74`): `k=0.5` `vis 776 (det 80.0% / any 99.6%)`, `occ 38 (55.3% / 100.0%)`; `k=1.0` `vis 665 (83.0% / 99.5%)`, `occ 149 (60.4% / 100.0%)`
  - `split` (`unk=185`): `k=0.5` `vis 1512 (det 78.2% / any 98.5%)`, `occ 37 (54.1% / 100.0%)`; `k=1.0` `vis 1366 (80.8% / 98.5%)`, `occ 183 (54.1% / 98.9%)`
  - `summit` (`unk=90`): `k=0.5` `vis 1067 (det 84.4% / any 99.5%)`, `occ 65 (46.2% / 100.0%)`; `k=1.0` `vis 917 (87.9% / 99.6%)`, `occ 215 (58.1% / 99.5%)`
  - `sunset` (`unk=54`): `k=0.5` `vis 997 (det 84.3% / any 99.9%)`, `occ 40 (55.0% / 90.0%)`; `k=1.0` `vis 877 (85.7% / 99.9%)`, `occ 160 (68.8% / 97.5%)`

### 3. 欠けの原因別内訳（`off_r2`、`new(config)`）
- 全体: `total_miss=179` / `occluded=7`, `margin=3`, `no_candidate=28`（うち `unassigned=10`）, `other=7`, `unknown=134`
- 注記: 欠け 179 件のうち判定不能（`unknown`、保存済み軌跡に当該秒の正解位置無し）が 134 件（約 75%）を占めており、原因分類できたのは残りの 45 件のみ。
- マップ別:
  - `ascent`: `miss=6` (`occl=0, margin=0, no_cand=4 (unass=3), other=0, unk=2`)
  - `haven`: `miss=26` (`occl=0, margin=3, no_cand=2 (unass=0), other=0, unk=21`)
  - `lotus`: `miss=4` (`occl=0, margin=0, no_cand=3 (unass=2), other=0, unk=1`)
  - `split`: `miss=99` (`occl=2, margin=0, no_cand=15 (unass=4), other=6, unk=76`)
  - `summit`: `miss=34` (`occl=1, margin=0, no_cand=3 (unass=1), other=1, unk=29`)
  - `sunset`: `miss=10` (`occl=4, margin=0, no_cand=1 (unass=0), other=0, unk=5`)

### 4. Precision サンプル生成（`A_r1` vs `B_020_only`）
- 母集団（`cand - base` の `found` 差分）: 86 件
- サンプル: `n=40`, `seed=20261203`
- 出力先: `C:\Users\Aokki\measure_r1_out\`（パネル 40 枚、コンタクトシート 10 枚、`cases.json`、`classification.csv`）
- Phase 2（窓口による目視分類）待ち。

## Phase 2・3 記録（2026-12-03）

### 1. Precision 集計結果（`A_r1` vs `B_020_only`、40 件サンプル）
- 集計コマンド: `python tools/precision_sample.py --out C:\Users\Aokki\measure_r1_out --aggregate`（出力: `C:\Users\Aokki\measure_r1_out\precision.json` / `precision_summary.json`）
- 分類済み: `40/40`（`unclassified=0`）
- **Precision: `7.5%` (`3/40`)**
- 内訳:
  - 本物: `3`
  - 誤同定: `10`
  - 偽位置: `27`
  - 重複: `0`

### 2. 分類の方法と成果物の所在
- 窓口がコンタクトシート（`contact_*.png`）および個別パネル（`panels/*.png`）を目視確認して 4 区分（本物・誤同定・偽位置・重複）に分類し、保存済み軌跡（`openings_mass.json`）の位置とも照合したうえで `classification.csv` を記入した。
- Precision の成果物（パネル、コンタクトシート、`cases.json`、記入済み `classification.csv`、`precision.json`）は、窓口が VM の `~/workspace/valo-check/measure-r1/` へコピー済み。

### 3. 事実の整理
- r1 条件（`A_r1`）から r2 条件（`B_020_only`）への生検出の増分（母集団 86 件、40 件サンプル）における Precision 実測値は `7.5%`（`3/40`、本物 3 / 誤同定 10 / 偽位置 27 / 重複 0）だった。
- Phase 1 で `off_r2` における従来カバー率の公称値（`det 5728 / any 7254 / whole 0`、分母 7433）が再現されたことは、今回 `A_r1` の軌跡カバー率を測っていないため、`A_r1` から `B_020_only` への増分とは別の話として切り分ける。
- Phase 1 の欠けの原因別内訳は、欠け 179 件のうち判定不能（`unknown`）が 134 件（約 75%）を占め、分類できたのは 45 件のみだった。

### 4. Phase 3 全体テスト結果
- `python -m pytest -q`: `5 failed, 592 passed, 1 skipped`
- 失敗 5 件はいずれも既知の Windows 環境依存のみ:
  - `tests/test_e2e_video.py::test_analyze_video_on_real_hud`
  - `tests/test_layout.py::test_riot_scores_not_mixed_with_seed`
  - `tests/test_light_import.py::test_upsert_only_runs_with_workflow_packages_only`
  - `tests/test_warehouse_drive.py::test_drive_db_is_written_back_atomically`
  - `tests/test_warehouse_drive.py::test_broken_db_is_moved_aside_and_rebuilt`

### 5. 修正後の全体テスト結果
- `python -m pytest -q`: `5 failed, 596 passed, 1 skipped`
- 失敗 5 件はいずれも既知の Windows 環境依存のみであり、それ以外の失敗はなし:
  - `tests/test_e2e_video.py::test_analyze_video_on_real_hud`
  - `tests/test_layout.py::test_riot_scores_not_mixed_with_seed`
  - `tests/test_light_import.py::test_upsert_only_runs_with_workflow_packages_only`
  - `tests/test_warehouse_drive.py::test_drive_db_is_written_back_atomically`
  - `tests/test_warehouse_drive.py::test_broken_db_is_moved_aside_and_rebuilt`

## 今後の検知タスクの採用判定フロー

今後の検知器・追跡改善タスクにおける採用判定は、以下の **3 点セット** で測定して行う。

1. **従来カバー率**: `det` / `any` / `whole`（`tools/track_coverage.py`）
2. **可視カバー率**: `k=0.5` と `k=1.0` の 2 水準（`tools/track_coverage.py --visible`）
3. **Precision サンプル実測**: 候補条件でのみ増えた生検出（`cand - base`）から 40 件を `seed` 固定で無作為抽出し、目視分類して算出（`tools/precision_sample.py`）
