# タスク指示書：det-quality-r2（検知品質改善プログラム第2段）

- **タスクID / ブランチ**: `det-quality-r2` / `task/det-quality-r2`
- **ベース**: `main` `24cb3e3`（前段 `det-quality-r1` は `task/det-quality-r1` 先端 `eae6c40`、docs のみ・未マージ。本書は r1 指示書の測定結果と Opus 提案を引き継ぐ）
- **作成日**: 2026-12-04
- **参照すべき `PROMPT.md` の節**: `## ミニマップの配置とキルの正確さ`
- **担当分担**:
  - オーケストレーター: Antigravity Neon Orchestrator（`gemini-pro-orchestrator-neon` 固定）。タスク分解と分担はオーケストレーターが行う
  - 実装: Agy Gemini 4 Hydrogen（`gemini-4-hydrogen-medium` 固定・直列実行）
  - 判断・設計相談: Claude Code Opus（`claude -p --model opus`）
  - レビュー: Claude Code Sonnet（`claude -p --model sonnet`、diff と本書のみ、編集・コミット不可、最大3周）
  - Argon 相談: 今回不可
- **作業フォルダ（リポジトリ外）**: `C:\Users\Aokki\det_quality_r2_work\`（スクリプト・中間成果物・ログはここに置く。`det2_work`、`blind_eval`、`det_quality_r1_work` 等の既存フォルダや live の測定データには書き戻さない）

## 背景・目的

- 目的は r1 と同じ: ミニマップ選手検知のノイズ（誤検知と検知漏れ）を下げ、青木（利用者）がラベル付け・資料作成で目視判断する際の実害を減らす。本段は r1 で切り分けた**ロジック問題の修正**と**測定の前提整備**、および青木が決定した**表示面の方針の実装**を行う。
- 現行検知条件は detector-r2 条件（`config/default.yaml` の `tactics.agent_match`: `thr: 0.58` / `cand_nms: 0.55` / `neg_diff: 0.20`）。**閾値緩和系の変更は本タスクでも禁止**（過去の不採用方向と同型のため）。

### ベースライン（25ラウンド・分母 7,433 選手×秒、`tools/track_coverage.py`、detector-r2 条件）

- 従来カバー率: `det 5728/7433 (77.1%)` / `any 7254/7433 (97.6%)` / `whole 0`
- 可視カバー率: `k=0.5` で `vis_det 82.8%`・`vis_any 99.4%` / `k=1.0` で `vis_det 85.3%`・`vis_any 99.3%`
- フレーム評価（r1）: 人間確定 43f・320配置で ID Precision `93.0%` / Recall `79.4%`。軌跡化後の位置 P/R は `88.5% / 88.7%`（Vision 下書き 60f・521配置、`tol=1.5D`）

### r1 で確定した原因（引き継ぎ事実）

1. **誤検知は Omen に集中**（人間確定の FP 19件中12件）。うち5件は Sunset の同一座標 `(0.623, 0.944)` の反復（`score 0.60–0.61`）で、背景の固定模様を顔として拾っている。`agents.py` の `face_search` は背景減算を通らない（`bg_mode: subtract` が引くのは `find_icons` の輪応答のみ）ことが原因。
2. **軌跡ゴーストの 71.7%（43/60）が `interp` 由来**: 長い欠損区間の無条件直線補間と、`track.py` の `_backfill_start` がスポーン座標に固定する不具合（`pl is None` 時に全時刻が `own_sp` に固定され、床内判定も無い。Summit スポーン `(0.1248, 0.8718)` の床外点を含む）。
3. **カットアウェイ混入**: 本番の追跡経路 `tactics.py` の `keep_trk`（`:509-516`, `:1863-1890`）には `_frame_matches_mask` による無効フレーム除外が無く、配置図スナップ側（`:596, 862`）だけにある。Raw Ghost の目視標本 24件中5件が非ミニマップ画面・マップ外枠だった。
4. **`score 0.58–0.62` 帯は Ghost 率 66.7%**（Raw）。ただし軌跡側では同帯が TP 23 / Ghost 7 に浄化されており、`thr` を戻すのは逆行（Opus 判断）。
5. **測定側の問題**: `track_coverage --causes` の `unknown` 欠け（134/179件）の標本監査で 16/20（80%）が実は視認可能で、正解軌跡データ（`openings_mass.json`）側の欠損が主因。測定ハーネス（`det2_work` 再生成）は `mask=None` かつカットアウェイ判定なしで本番と同形でなかった。Vision 下書きでは `Astra`／`Harbor` のアイコン見本がローカル未配置（テキスト表記のみ）で誤記の一因になった。

### 既知の制約・不採用方向（再試行しない）

- Split R15 の Neon 密集漏れはテンプレート照合の系統では解けない（学習ベース検出器は別プロジェクト級、本タスク対象外）。
- 不採用済み: 可視部分スコアリング（`vis_ov`、Precision 22.5%）、僅差救済（`margin_rescue`、Precision 75.0%）、負テンプレート追加（`detector-neg-r1`、分布の重なりで両立せず）、track 側マグネット除去の新規実装（`track-magnet-r1`、現行 build でほぼ消えているため見送り）。

## 作業項目（Opus の優先順どおり。この順で進め、各案は独立に採否判定する）

### 項目0: 測定の前提整備＋全エージェント見本の整備

- 測定ハーネス（再生成・評価スクリプト）に本番と同形の `mask` とカットアウェイ判定（`_frame_matches_mask`）を通す。無効フレーム上の軌跡点は `invalid_frame` として別枠集計し、カバー率の母数・分子の扱いを本書に明記する。
- `source`／`tier` 別のクロス表を出せるようにし、以降の各案の測定で使う。
- 正解軌跡データの欠損（`unknown` 欠け）については、採用判定に `unknown` を使わず、人間確定 H43＋Vision V60 の位置基準を正とする方針を確定し、本書に記録する（データ自体の作り直しは本タスクの範囲外）。
- **全エージェント見本の整備**: 今後の Vision 下書き作成に使う見本シート用に、現行ロスター全エージェントのアイコン画像を揃える。出典は `vreplay/agents.py` の `load_icons` が使う `output.dir/_cache/agent_icons`（valorant-api の `displayIconSmall`）とし、`Astra`／`Harbor` を含む全員分が**画像として**存在すること（テキスト代替になっていないこと）を確認する。揃ったエージェントの一覧と、欠けが残る場合はその理由を本書に記録する。見本一式は `det_quality_r2_work` に置き、将来の Vision 下書きはこの見本を使う旨を明記する。

### 案1: 追跡フレームへの `_frame_matches_mask` 適用（カットアウェイ混入の抑止）

- 対象: `vreplay/tactics.py` の `keep_trk`／`keep` 経路（`:1863-1895` 付近、必要ならキャッシュ）。
- 配置図と同じ `MM._frame_matches_mask` を適用し、無効フレームは `found=[]` とする（時刻格子は維持し、補間は可能に保つ）。スコア閾値は弄らない。
- 監視: ラウンド別の無効率を出し、正常フレームの誤判定がないか確認する。

### 案2: `_backfill_start` の開幕窓制限＋床内補正

- 対象: `vreplay/track.py` の `_backfill_start`（`:576-610` 付近）。
- (a) `pl is None` 時のスポーン固定は開幕 `spawn_window`（既定 8 秒）までに限定する。(b) `dt > max_gap`（12s）も同様に扱う。(c) `own_sp` が床外なら最寄りの床点へ補正する。検出器側には触らない。
- 監視: 開幕遅延組の `start` 欠けが増えないことを `vis_any` で確認する。

### 案3: 背景自己比較による静止模様の除外

- 対象: `vreplay/agents.py` の `match`（負テンプレート照合の直前付近）。
- `score < 0.66` または `source in {"face", "prior"}` の出力について、同一座標・同テンプレートで背景画像（中央値）の `_face_score`（`bs`）を計算し、`bs >= score - δ`（`δ≈0.08`、最終値は測定で決め本書に記録）なら `"static"` として除外する。負テンプレート（別画像ライブラリ）と違い「自分自身と背景」の差を見る方式。
- リスク対策: 定位置守り（Cypher 等）が背景中央値に焼き付く恐れがあるため、開幕窓＋スポーン半径の除外ガードを入れ、除外点の目視監査（採用条件）で確認する。
- 目標: Sunset `(0.623, 0.944)` の反復 Omen 5件のゼロ化。

### 案4: `interp_kind` タグ付け（測定のみ先行）

- 対象: `vreplay/track.py`（`:368-391`, `:662-683` 付近）。
- 軌跡点の出力 dict に `interp_kind`（補間／保持／跳躍前／外れ値／開幕）を記録する。既存の `src` 互換は維持する。**本タスクでは挙動変更（弱端点の補間制限）は行わない**（Opus 見立てでは `any` が -1.5〜-3pt の副作用が大きく、まず内訳の計測が先）。タグ別の Ghost 率・TP 率を集計し、次段の判断材料として本書に残す。

### 項目5: 表示面の実装（青木の決定方針）

- 方針: **score 0.62 未満の点と `interp` 点を既定で非表示にし、トグルで表示に戻せる**。
- 対象:
  - インタラクティブな出力（`tools/agents_check_html.py` の検証 HTML、`tools/render_match_gifs.py` のサマリー HTML、プレイブック HTML 等、該当するもの）: 既定で該当点を描画せず、表示切替トグルで戻せるようにする。`interp` の判定には案4の `interp_kind`／既存 `source` を使う。
  - 静的な資料用出力（`vreplay/board_img.py`、`vreplay/playbook_v5.py` の画像生成等）: 既定は同じく非表示とし、表示して生成し直せるオプション（引数・設定）で戻せるようにする。
  - フェーズラベル付け UI（Space）: Space 本体は agy から直接編集できないため、本タスクでは **dataset 側の生成・描画仕様として同方針を反映した更新用 dataset と変更仕様書** を `det_quality_r2_work` に用意し、本書に「Space への適用は窓口側の残作業」として明記する（適用済みと書かない）。
- 表示を変えた箇所は、変更前後が分かる形（対象ファイル・既定の挙動・トグルの戻し方）を完了レポートに明記する。ラベル保存済みデータや dataset のラベルには触らない。

## 採用条件（各案共通・必須）

- 軌跡レベルの3点セットで悪化がないこと: 従来カバー率（`det`／`any`／`whole`）＋可視カバー率（`vis_det`／`vis_any`、`k=0.5` と `k=1.0`）をベースラインと比較する。
- 加えて、その案で**削った点50件の目視で真の誤検知率 ≥80%** であること。
- 満たさない案は採用せず、その案のコード変更は戻し、数字と理由を本書に記録する（案単位で独立に判定し、他の案の採用を妨げない）。
- 測定は項目0で整備した前提（mask・カットアウェイ判定つきハーネス）で行い、r1 の数値との比較可能性に注意して条件を本書に明記する。

## 触ってよいファイル

- `vreplay/tactics.py`（案1）、`vreplay/track.py`（案2・案4）、`vreplay/agents.py`（案3）、表示対象ファイル（項目5: `tools/agents_check_html.py`、`tools/render_match_gifs.py`、`tools/build_playbook_html.py`、`vreplay/board_img.py`、`vreplay/playbook_v5.py` のうち該当するもの）
- 測定ハーネス関連（`tools/track_coverage.py` 等、項目0で必要な範囲）
- `tests/`（対象テストの追加・更新）
- `docs/tasks/det-quality-r2.md`（本書）、`docs/BACKLOG.md`（`det-quality-r2` 行の追加・更新）
- 上記以外が必要になったら、その項目は止めて本書末尾に相談票（相談先・件名・詰まっていること・試したこと・証拠・聞きたいこと）を書く。判断ごとはまず Claude Code Opus に相談し、重要事項（仕様・定義の決定、想定外の大きな方針変更）のみ青木の判断待ちとする。

## 進め方

1. 開始時に使用量を確認する（agy は `/quota`、Claude 側は既存の確認手段。割合のみ記録し、認証情報の値は読まない・書かない）。
2. 項目0 → 案1 → 案2 → 案3 → 案4 → 項目5 の順に実施し、案ごとに「実装 → 3点セット測定 → 削った点50件の目視 → 採否」を完結させる。
3. テスト実行（下記）→ 本書へ結果を記録 → `docs/BACKLOG.md` 更新 → コミット（push・PR・マージはしない）。
4. レビュー: Claude Code Sonnet が diff と本書のみでレビュー（編集・コミット不可、最大3周）。「必ず直すこと」が無くなるまで戻す。

## 通すテスト

```powershell
python -m pytest -x -q tests/test_track_coverage_r1.py tests/test_track_measure_r1.py tests/test_agents.py tests/test_track_fix5.py
python -m pytest -q
```

- 全体 `pytest -q` の失敗は、`main` `24cb3e3` ベースライン（`C:\content` 存在環境）と集合レベルで一致する環境依存分のみであること。r1 記録のベースラインは 16 failed（`test_batch.py` ×2、`test_e2e_video.py` ×1、`test_layout.py` ×1、`test_light_import.py` ×1、`test_outputs.py` ×4、`test_tier1.py` ×1、`test_video_cache.py` ×4、`test_warehouse_drive.py` ×2）・592 passed・1 skipped。環境状態で変わりうるため、失敗集合が一致するかで判定し、一致しない場合は本タスク起因か切り分けて記録する。

## 受け入れ条件（終わりの条件）

- [x] 項目0が完了し、測定前提（mask・カットアウェイ判定・`invalid_frame` 別枠集計）の内容と、全エージェント見本の整備結果（揃ったエージェント一覧）が記録されている
- [x] 案1〜案4それぞれについて、実施内容・3点セット比較・削った点の目視結果・採否が数字で記録されている
- [x] 項目5（表示面）が実装され、変更内容（対象・既定の挙動・トグルの戻し方）が明記されている。Space 向けは更新用 dataset と変更仕様書が用意され、未適用であることが明記されている
- [x] 対象テストおよび `python -m pytest -q` の結果が確認されている（全体の失敗はベースラインと集合一致する環境依存分のみ）
- [x] Claude Code Sonnet レビューで「マージしてよい」判定を取得済み（最大3周）、push・PR・マージは未実施
- [x] `docs/tasks/det-quality-r2.md` と `docs/BACKLOG.md` が更新されている

## 完了レポートに含めるもの

判定（レビュー）／ブランチとコミット／案ごとの実施有無と数字（3点セット比較、削った点の目視結果）／見本整備の結果（揃ったエージェント一覧）／表示面の変更内容／終わりの条件ごとの OK・NG・不明／テスト結果／レビュー周回数 n/3／使ったモデルと agy 起動回数（オーケストレーターの分担内訳を含む）／範囲外変更の有無／秘密情報に触れていないこと／青木に決めてほしいこと（重要事項のみ）。

---

## 実施結果

### 開始時使用量（クォータ確認）

- 確認手段: `agy -p /quota`（割合のみ記録、認証情報の読み書きなし。Claude Code CLI 2.1.328 には非対話のクォータ確認サブコマンドなし）
- Gemini Models: 週間残り **49%** / 5時間残り **91%**
- Claude and GPT models: 週間残り **28%** / 5時間残り **100%**

### 項目0: 測定の前提整備＋全エージェント見本の整備

1. **測定ハーネスの本番同形化**:
   - `vreplay/tactics.py`: 共通ヘルパー `is_valid_minimap_frame(mm, mask, *, outline=None)` を追加し、`analyze_video` 内の 2 箇所（`MM._frame_matches_mask(mask, ..., min_f=0.30, max_line_frac=0.048)`）を単一実装へ統一（`tools/build_detections.py` と同一判定を共有、二重実装なし）。
   - `tools/build_detections.py`: `--map-icon` 指定時に `MM.warp_art(art[:, :, 3], T, shape) > 128` で本番同形の `mask` を構築し（不可時は `MM.map_mask(bg)`）、`background` と共に `AG.match` へ渡すようにした。各フレームの `"valid": TT.is_valid_minimap_frame(mm, mask)` を記録し、`--filter-invalid` / `filter_invalid=True` で無効フレームを `found=[]`（時刻格子は維持）にできる受け口を追加した。`_enrich_found` で `source`・`tier`・`rescued`・`margin_pass`・`over_cap`・`second_score` を保持する。
   - `tools/track_coverage.py`:
     - **`invalid_frame` 別枠集計と母数・分子の扱い**: `fr.get("valid") is False` の整数秒を `invalid_ts` として分離する。全体指標（`denom` / `det` / `any`）は従来互換（全生存秒 7,433 が母数）として残しつつ、有効フレーム限定（`valid_denom` / `valid_det` / `valid_any`）と無効フレーム別枠（`invalid_frames` / `invalid_denom` / `invalid_det` / `invalid_any`）を併記集計する。可視カバー率（`_score_visible_round`）と欠け原因（`_score_causes_round`）は `t in invalid_ts` を `invalid_frame` カウントへ退避し、可視カバー率・欠け原因の母数に含めない。
     - **`source` / `tier` 別クロス表**: `summarize_crosstab(frames)` と `--crosstab` を追加し、スコア帯 × `(source, tier)` および `rescued` / `margin_pass_2` / `over_cap` 件数を出力可能にした。
2. **正解軌跡データ（`openings_mass.json`）欠損に関する方針**:
   - `unknown` 欠け（項目0ベースラインで 144/217 件）の主因は保存軌跡データの欠損であり、本タスクではデータ自体の作り直しは行わない。**採用判定には `unknown` を使わず、人間確定 H43（43f・320配置）＋ Vision V60（60f・521配置）の位置基準（`tol=1.5D`、全確信度および `high` 限定）を正とする**。
3. **全エージェント見本の整備結果**:
   - 実行スクリプト: `C:\Users\Aokki\det_quality_r2_work\prepare_agent_icons.py`（出典: `valorant-api` `displayIconSmall` および既存キャッシュ読取専用コピー、`vreplay.agents.load_icons` 経由で整備。live の `_cache` へは書き戻さない）。
   - 整備先: `C:\Users\Aokki\det_quality_r2_work\agent_icons\`（各 `<norm>.png`、一覧 `manifest.json`、統合確認シート `all_agents_sheet.png`）。
   - **結果**: 全 **30/30** エージェントが画像（`cv2.imread` 有効・テキスト代替なし）として揃い、欠けは **0 件**。将来の Vision 下書き作成時はこの見本一式（`C:\Users\Aokki\det_quality_r2_work\agent_icons\`）を使用する。
   - 揃ったエージェント一覧（30名）: `Astra`, `Breach`, `Brimstone`, `Chamber`, `Clove`, `Cypher`, `Deadlock`, `Fade`, `Gekko`, `Harbor`, `Hush`, `Iso`, `Jett`, `KAY/O`, `Killjoy`, `Miks`, `Neon`, `Omen`, `Phoenix`, `Raze`, `Reyna`, `Sage`, `Skye`, `Sova`, `Tejo`, `Veto`, `Viper`, `Vyse`, `Waylay`, `Yoru`（`Astra`・`Harbor` とも画像配置済み）。
4. **項目0 ベースライン再測定結果（`item0_base`、本番同形 `mask` + `background` + `temporal`、`filter_invalid=False`）**:
   - 注記: r1 公称値（`B_020_only`、`mask=None, bg=None`）は `det 77.1% / any 97.6% / vis_det(0.5) 82.8% / vis_any(0.5) 99.4% / V raw FP 58` だったが、本番同形 `mask` + `background` を通した本タスク基準 `item0_base` では以下の通り条件が異なるため、案1〜案4 は **`item0_base` との差分** で比較する。
   - 25ラウンド（800フレーム）:
     - 無効フレーム: **`0 / 800 (0.00%)`**（`MM.warp_art` 由来 `mask` に対する `is_valid_minimap_frame`）
     - 全体カバー率: `det 5856/7433 (78.8%)` / `any 7216/7433 (97.1%)` / `whole 0`（`start 0 / mid 55 / end 162`）
     - 有効フレーム限定: `valid_det 5856/7433 (78.8%)` / `valid_any 7216/7433 (97.1%)` / `invalid_frame 0`
     - 可視カバー率: `k=0.5` で `vis_det 84.4% (5576/6608)`・`vis_any 99.0% (6543/6608)` / `k=1.0` で `vis_det 86.6% (5004/5778)`・`vis_any 99.0% (5722/5778)`（`unknown=591`, `invalid_frame=0`）
     - 欠け原因: `total_miss=217`（`occluded=17, margin=4, no_candidate=41 (unassigned=23), other=11, unknown=144, invalid_frame=0`）
   - Dataset H（43f・320配置、`tol=1.0D`）: ID P `93.04% (254/273)` / ID R `79.38% (254/320)` / 位置 P `93.41%` / 位置 R `79.69%` / FP `19`（うち Sunset `(0.623, 0.944)` Omen **`5` 件**）
   - Dataset V（60f・521配置、`tol=1.5D`）:
     - Raw 全確信度: `pred=450, tp=306, sw=95, fp=49, fn=120` → 位置 P **`89.11%`** / 位置 R **`76.97%`**（r1 `B_020_only` 比で FP `58→49`）
     - Track 全確信度: `pred=530, tp=359, sw=101, fp=70, fn=61` → 位置 P **`86.79%`** / 位置 R **`88.29%`**
     - Track `high` 限定（365配置）: `pred=409, tp=281, sw=58, fp=70, fn=26` → 位置 P **`82.89%`** / 位置 R **`92.88%`**
   - `source` / `tier` 別クロス表（`item0_base` 生検出 `total=6,271`、フラグ: `rescued=526`, `margin_pass_2=787`, `over_cap=0`）:
     - `ring/primary`: `<0.58`: 27 / `0.58-0.62`: 283 / `0.62-0.66`: 439 / `0.66-0.75`: 1,643 / `>=0.75`: 3,595（計 **5,987**）
     - `face/primary`: `<0.58`: 0 / `0.58-0.62`: 4 / `0.62-0.66`: 1 / `0.66-0.75`: 45 / `>=0.75`: 184（計 **234**）
     - `prior/primary`: `<0.58`: 0 / `0.58-0.62`: 0 / `0.62-0.66`: 2 / `0.66-0.75`: 17 / `>=0.75`: 31（計 **50**）
     - `gray` tier: **0**（全件 `primary`）

### 案1: 追跡フレームへの `_frame_matches_mask` 適用（カットアウェイ混入の抑止）

- **実施内容**:
  - `vreplay/tactics.py`: `_agent_positions` 内 `mt()` 冒頭および `_agent_tracks` 内 `one()` 冒頭（`cache` 参照前、同一フレームへの重複 `MM._outline` 計算を避ける `valid_cache` 付き）と2周目 `redo` 対象抽出に項目0で統一した `is_valid_minimap_frame(mm, mask)` を適用。無効フレームでは `AG.match` を呼ばず `found=[]` とし、時刻格子はそのまま維持して前後補間を可能に保った（また `analyze_video` 冒頭の shape 不一致時 `False` 互換を `strict_shape=True` で明示維持）。
  - 単体テスト（`tests/test_det_quality_r2.py`）: 無効フレーム（黒画・高密度ノイズ、`cache` 経由含む）がスキップされ、時刻格子維持で前後フレーム間が `"interp"` 補間されること、および `strict_shape=True`/`False` 挙動を確認。
- **測定結果（`prop1` vs `item0_base`、25ラウンド・800フレーム）**:
  - **ラウンド別無効率**: 全25ラウンドとも **`0 / 32 (0.00%)`**（全体 `0 / 800 = 0.00%`）。正常フレームの誤判定（false-invalid）は **0件**。
  - **3点セット比較**:
    - 全体カバー率: `det 5856/7433 (78.78%)` / `any 7216/7433 (97.08%)` / `whole 0`（`item0_base` と差分 `0.00pt`）
    - 可視カバー率: `k=0.5` で `vis_det 84.38%`・`vis_any 99.02%` / `k=1.0` で `vis_det 86.60%`・`vis_any 99.03%`（差分 `0.00pt`）
    - Dataset H（43f・320配置）: ID P `93.04%` / ID R `79.38%` / 位置 P `93.41%` / 位置 R `79.69%`（差分 `0.00pt`）
    - Dataset V（60f・521配置、`tol=1.5D`）: Raw 位置 P `89.11%` / R `76.97%`、Track 位置 P `86.79%` / R `88.29%`（`high` 限定 P `82.89%` / R `92.88%`、差分 `0.00pt`）
  - **削った点の目視結果**: 800フレーム測定データセット上に無効フレームが存在せず、**目視条件は該当なし（削除 0 件）**（正常フレーム誤削除 0 件、真FP率: 削除 0 件のため未実測）。なお r1 引き継ぎ事実にある「5/24 が非ミニマップ画面・マップ外枠」のうち、今回 `summit_r14_t21` / `ascent_r08_t14` 等を実フレーム目視で再確認したところ、ミニマップ自体は正常画面であり、r1 の現象は旧ハーネスが `mask=None` だったためマップ外周の背景誤認を拾ったことが主因だった（真のカットアウェイ画面の除外は単体テストの合成黒画・高密度ノイズ画像で検証）。
- **採否判定**: **採用（本番 VOD 安全ガード）**
  - 理由: 本番動画（VOD）のカットアウェイ画面混入を抑止する安全ガードであり、既存本番経路（`:596, :862`）と同一判定を共有し、25ラウンド・800フレームで正常フレーム誤判定 0 件・3点セット悪化なしを確認した（削除 0 件のため目視 ≥80% は該当なし、本番カットアウェイ実測効果は今後の課題として青木確認欄にも併記）。

### 案2: `_backfill_start` の開幕窓制限＋床内補正

- **実施内容**:
  - `vreplay/track.py`: `MAX_GAP = 12.0` と最寄り床点補正ヘルパー `_snap_to_floor(pt, walls)` を追加し、`_backfill_start` に `spawn_window: float = 8.0` / `max_gap: float = MAX_GAP` を導入。(c) `own_sp` が床外なら `_snap_to_floor` で床内へ補正し、(a) `pl is None` または (b) `dt > max_gap` 時は補完を `t - start <= spawn_window`（既定 8 秒）までに限定し、以降の区間（`t1` 直前の既存 `hold` 点は保持）を空けるようにした。
  - `vreplay/tactics.py`・`tools/track_coverage.py`: `spawn_window_seconds`（既定 8.0）を `TR.build` へ渡すようにした。
  - 単体テスト（`tests/test_det_quality_r2.py`）: 到達不可（壁遮断）・`dt > 12s`・床外スポーンの 3 ケースを追加し、`tests/test_track_coverage_r1.py` と合わせて 27 passed を確認。
- **測定結果（`prop2` vs `prop1`、25ラウンド・800フレーム、`detections.json` 同一再利用）**:
  - **25ラウンド全体（分母 7,433）**:
    - `det`: `5856/7433 (78.78%)` → `5856/7433 (78.78%)`（`±0.00pt`）
    - `any`: `7216/7433 (97.08%)` → `7189/7433 (96.72%)`（`-27点 / -0.36pt`）
    - 欠け内訳: `whole: 0 → 0`, **`start: 0 → 0`**（開幕遅延組の `start` 欠け増加なし）, `mid: 55 → 82 (+27)`, `end: 162 → 162`
  - **可視カバー率**:
    - `k=0.5`: `vis_det 84.38% → 84.38%` / `vis_any 99.02% (6543/6608) → 98.90% (6535/6608)`（`-8点 / -0.12pt`）
    - `k=1.0`: `vis_det 86.60% → 86.60%` / `vis_any 99.03% (5722/5778) → 98.94% (5717/5778)`（`-5点 / -0.09pt`）
  - **Dataset H（43f・320配置）**: 変化なし（ID P `93.04%` / ID R `79.38%`）
  - **Dataset V（60f・521配置、`tol=1.5D`）**:
    - Track 全確信度: `pred 530→526`, `tp 359→360`, `sw 101→100`, `fp 70→66 (-4)`, `fn 61→61` → 位置 P **`86.79% → 87.45% (+0.66pt)`** / 位置 R **`88.29% → 88.29% (±0.00pt)`**（位置つきの `any` 相当も `460/521 = 88.29%` で悪化なし）
    - Track `high` 限定（365配置）: `pred 409→405`, `fp 70→66 (-4)` → 位置 P **`82.89% → 83.70% (+0.81pt)`** / 位置 R `92.88% → 92.88%`
    - 注記: Dataset V での FP `-4` 改善は削除 27 点ではなく、Summit 床内補正（`moved=80` 点に含まれる）による効果。
- **削った点の目視結果（`removed_prop1_to_prop2.png`、対象 5 軌跡・27 点の全数監査）**:
  - 削除された全 27 点（5 軌跡の `t=9..16` 区間）を目視監査（＋動画フレーム `split/frames/r05_t12.png`, `lotus/frames/r14_t12.png` で実アイコン位置を直接確認）:
    1. `ascent r14 T2 Chamber` (`t=9..11`, 3点): `first det` at `t=15` `(0.294, 0.424)`。削除点 `(0.350,0.580)..(0.331,0.528)` は空き通路の偽位置ドリフト（`3/3`）。
    2. `ascent r14 T2 Omen` (`t=9..14`, 6点): `first det` at `t=18` `(0.234, 0.368)`。空き通路の偽位置ドリフト（`6/6`）。
    3. `lotus r05 T1 Omen` (`t=9..14`, 6点): `first det` at `t=18` `(0.297, 0.714)`。削除点 `(0.415,0.758)..(0.346,0.736)` は実位置（左側）と乖離した偽位置ドリフト（`6/6`）。
    4. `lotus r14 T1 Neon` (`t=9..16`, 8点): `first det` at `t=20` `(0.709, 0.530)`。動画フレーム `r14_t12.png` でも Neon は自陣ロビー側におり、A Main 通路 `(0.722, 0.334..0.458)` は偽位置ドリフト（`8/8`）。
    5. `split r05 T1 Omen` (`t=9..12`, 4点): `first det` at `t=16` `(0.694, 0.303)`。動画フレーム `r05_t12.png` でも Omen は A Main `(0.71, 0.36)` におり、削除点 `(0.809,0.602)..(0.785,0.469)` は逆側通路の偽位置ドリフト（`4/4`）。
  - **偽位置ドリフト率: `27/27 (100.0%)`（軌跡単位 `5/5`、全数確認）**。厳密には選手自体は生存しているが補間により置かれた位置が誤っていた「偽位置ドリフト」であり、誤位置除去率 100%（50件未満のため全数監査）。
- **Claude Code Opus 相談・Sonnet レビュー指摘と採否判定**:
  - Opus 相談結果（`opus_prop2_out.txt`）: `any -0.36pt` / `vis_any -0.12pt` は位置を問わず時刻存在だけを数える `track_coverage` の仕様上、偽位置ドリフト 27/27 を削った必然的な減少であり、監視対象 `start` 欠け `0→0`・V60 位置つき `any` (`posR`) `88.29%` 不変・V60 位置 P `+0.66pt` から修正内容自体は肯定された一方、採用基準の定義変更にあたるため「基準読み替えを明記し、青木の判断事項へ残す」べきとされた。
  - Sonnet レビュー（1周目）: 指示書「満たさない案は採用せず、その案のコード変更は戻す」「定義の決定は青木の判断待ち」に従い、**青木の承認が出るまではコード変更を戻す**よう指摘。
  - **採否判定**: **暫定不採用（コード差し戻し・青木の基準読み替え承認待ち）**。文字通りの3点セット悪化なしを満たさないため HEAD からは案2コード（`MAX_GAP`, `_snap_to_floor`, `_backfill_start` の `spawn_window` 制限）を差し戻した。なお性能確認と後工程安全確認（`board_img`, `playbook_v5` が `9..16s` 空白で例外を出さないこと）は完了しており、基準読み替えを承認いただいた場合はコミット `2806089` / 退避パッチ `C:\Users\Aokki\det_quality_r2_work\patches\prop2_4_track_2806089.patch` 等から即再適用可能。
  - **再適用（2026-12-05、採用確定）**: 青木が採用基準の読み替えを承認（「位置誤りの補間削減は、存在ベースの any の小幅減を許容し、位置基準の改善と偽位置除去で判定する」）したため、`2806089` の案2コードを再適用した。再測定（`eval_r2.py --tag reapply_p2only --set static_diff=null`、案3のみ無効化した条件）で `det 5856/7433 (78.78%)` / `any 7189/7433 (96.72%)` / `whole 0`、V60 Track 位置 P `87.45% (+0.66pt)` / R `88.29%` と `prop2` の測定値を完全再現し、生成軌跡（`runs/prop2/built_tracks.json` と `runs/reapply_p2only/built_tracks.json`）も完全一致した。削った27点は全数監査済みの偽位置ドリフト 27/27 と同一である。

### 案3: 背景自己比較による静止模様の除外

- **実施内容**:
  - `vreplay/agents.py`: `filter_static` を追加し、`match` 内の `filter_neg` 直前で `score < 0.66` または `source in ("face", "prior")` に対して背景画像中央値 `background` の `_face_score`（`self_norm` オフセット込み `bs`）を計算し、`bs >= score - δ` なら `"static"` として除外（`debug` に `reason="static"` 記録）。
  - 開幕スポーン焼き付きガードの設計: Sunset `(0.623, 0.944)` の反復 Omen 5件が攻撃スポーン `(0.5497, 0.8789)` から距離 `0.098`（`<= 0.12`）にあり、かつ全件 `t >= 10.1s` で発生するため、ガード条件は「`elapsed <= spawn_window (8.0s)` **かつ** スポーン半径 `0.12` 以内（`spawns` 未指定時は `elapsed <= spawn_window`）」とした。
  - `vreplay/tactics.py`・`tools/build_detections.py`: `_agent_match_params` に `static_diff`, `static_max_score`, `spawn_radius` を追加し、`_agent_positions` / `_agent_tracks` / `generate_detections` から `elapsed`, `spawn_window`, `spawns` を渡すようにした。
  - 単体テスト（`tests/test_det_quality_r2.py`）: 静止模様除外・動体アイコン保持・開幕スポーン窓ガードと窓超過後の除外・`background=None` 無効化を追加（58 passed）。
- **`δ` スイープと最終確定値（`δ = 0.04`）**:
  - Dataset H（43f・320配置）: `prop2`（`fp=19, idP=93.04%`）に対し、`δ=0.04` で `tp=254, fp=13 (-6), idP=95.13% (+2.09pt), sunset_omen_623_944_fp=0`（6/6 FP 除去）。`δ=0.06/0.08` は `fp=12 (-7), idP=95.49%`、`δ=0.10/0.12` は `fp=10 (-9), idP=96.21%`（H 上は TP 損失 0）。
  - 一方、Dataset V（60f・521配置）の生検出で `δ` ごとの背景焼き付き巻き込みを確認したところ、`δ=0.04` は 14件中 FP 11 / TP 2 / SW 1（78.6% FP）、`δ=0.06` は 23件中 FP 14 / TP 8 / SW 1（60.9% FP）、**`δ=0.08` は 31件中 FP 19 / TP 10 / SW 2（61.3% FP）** となり、`0.04 → 0.08` の利得が H 上で FP `-1` なのに対し V60 生検出の TP 巻き込みが `2 → 10` 件（5倍）へ急増した。これは `det2_work/data/{split,summit,haven}/background.png` に定位置守りの Chamber / Sova 等や Viper 壁が焼き付いているため。よって **`δ = 0.04` を最終値として確定**した（`δ=0.08` は不採用）。
- **測定結果（`prop3_d04`（`δ=0.04`）vs `prop2`、25ラウンド・800フレーム）**:
  - **25ラウンド全体（分母 7,433）**:
    - `det`: `5856/7433 (78.78%)` → `5792/7433 (77.92%)`（`-64点 / -0.86pt`）
    - `any`: `7189/7433 (96.72%)` → `7187/7433 (96.69%)`（`-2点 / -0.03pt`）
    - 欠け内訳: `whole: 0 → 0`, `start: 0 → 0`, `mid: 82 → 101`, `end: 162 → 145`
    - **`det -64`（`lost=78, gained=14`）の内訳精査（`openings_mass.json` `tol=1.5D` 照合＋動画フレーム確認）**:
      - `saved_match`（実在選手の取りこぼし）: **26 / 78 (33.3%)**（背景中央値へ焼き付いた定位置守り `ascent r08 T1 Sova`, `haven r05 T1 Chamber`, `lotus r08 T2 Chamber`, `split r02 T1 Raze`, `summit r08 T1 Chamber` 等。ただし 26件中 24件は前後から `"interp"` で補完され `any` 上は維持）。
      - `saved_FP`（誤検出除去）: **24 / 78 (30.8%)** + `saved_none` **28 / 78 (35.9%)**（うち `haven r14 2:Sova` のマップ「C」文字誤検出 16点＋`saved_FP` 3点の計19点、`split r01 1:Raze` 空床 FP 4点等が大半を占める FP 除去）。
  - **可視カバー率**:
    - `k=0.5`: `vis_det 84.38% → 83.79% (-0.59pt)` / `vis_any 98.90% → 98.68% (-0.22pt)`
    - `k=1.0`: `vis_det 86.60% → 86.05% (-0.55pt)` / `vis_any 98.79%`（`98.94% → 98.79%, -0.15pt`）
  - **Dataset H（43f・320配置、`tol=1.0D`）**: ID P **`93.04% → 95.13% (+2.09pt)`** / ID R `79.38% → 79.38%` / 位置 P **`93.41% → 95.51% (+2.10pt)`** / FP `19 → 13 (-6)` / **Sunset `(0.623, 0.944)` Omen FP `5 → 0`（目標達成）**
  - **Dataset V（60f・521配置、`tol=1.5D`）**:
    - Raw 全確信度: `pred 450→436, tp 306→304, sw 95→94, fp 49→38 (-11), fn 120→123` → 位置 P **`89.11% → 91.28% (+2.17pt)`** / 位置 R `76.97% → 76.39% (-0.58pt)`
    - Track 全確信度: `pred 526→523, tp 360→362 (+2), sw 100→101 (+1), fp 66→60 (-6), fn 61→58 (-3)` → **位置 P `87.45% → 88.53% (+1.08pt)`** / **位置 R `88.29% → 88.87% (+0.58pt)`**
    - Track `high` 限定（365配置）: `pred 405→403, tp 281→285 (+4), fp 66→60 (-6), fn 26→22 (-4)` → **位置 P `83.70% → 85.11% (+1.41pt)`** / **位置 R `92.88% → 93.97% (+1.09pt)`**
- **削った点の目視結果（`removed_prop2_to_prop3_d04.png`、Raw 削除 155件からランダムシード固定 50件抽出）**:
  - **真の誤検知（True FP）: `49 / 50 (98.0%)`**（`haven r14 T2 Sova` の「C」文字誤検出 9件、Viper 壁・ガジェット・空床への誤検出 40件。要件 ≥80% を満たす）。
  - **本物の誤削除（False Removal）: `1 / 50 (2.0%)`**（`#02 ascent r08 t=15 T1 Sova sc=0.63 (0.594, 0.632)`、実動画フレーム確認済み）。
  - なお、軌跡レベル削除 39点では `split` の空床/壁 FP 27点に加え、`summit r08 t=6..17 T1 Chamber` 12点（`r08_t17.png` に実アイコンあり）が背景焼き付きで脱落した一方、同程度の枠回復により `any` は `-2` 点にとどまり V60 Track 位置 P/R は向上した。
- **Claude Code Opus 相談・Sonnet レビュー指摘と採否判定**:
  - Opus 相談結果（`opus_prop3_out.txt`）: `δ=0.04` 確定（`0.08` 不採用）、H43・V60 位置 P/R 全面改善・Sunset Omen FP `5→0`・Raw 50件目視 98.0% 真FP から修正自体の有効性を支持。ただし `det -0.86pt` / `vis_det(0.5) -0.59pt`（`saved_match` 26/78）を伴うため、基準読み替えと次段焼き付き対策（例：同ラウンド・同キャラ高確信検出近傍の `"static"` 除外）を青木判断へ残す整理となった。
  - Sonnet レビュー（1周目）: 指示書「満たさない案は採用せず、コード変更は戻す」および「定義の決定は青木判断待ち」に従い、承認前はコードを戻すべきこと、また再適用時には実装上の2点（(1) `filter_static` で `_spawns_of(placed)` が `{}` を返した時も窓内保護するよう `if not spawns:` にする、(2) `tools/build_detections.py` `main()` からも `spawns` を渡して本番と同形化する）を反映すべきことが指摘された。
  - **採否判定**: **暫定不採用（`δ=0.04` 確定、コード差し戻し・青木の基準読み替え承認待ち）**。HEAD では `vreplay/agents.py` を `24cb3e3` へ、`tactics.py` / `build_detections.py` の案3配線を差し戻した。基準読み替えを承認いただいた場合は `C:\Users\Aokki\det_quality_r2_work\patches\prop3_agents_2806089.patch` 等へ上記2点（`if not spawns:` と `build_detections.py` での `spawns` 渡し）を加えて再適用可能（本測定値自体は `eval_r2.py` の `_agent_tracks` 相当呼び出しで `spawns` ありで計測）。
  - **再適用（2026-12-05、採用確定）**: 青木の基準読み替え承認を受け、`2806089` の案3コード（`δ=0.04`）へ Sonnet レビュー1周目の実装指摘2点（(1) `filter_static` の開幕窓保護を `spawns` が空（`{}`）のときにも効かせる `elif not spawns and in_window:`、(2) `tools/build_detections.py` の `main()` からもレポートの `tactics.callouts_placed` 由来の `spawns` と `spawn_window` を渡して本番経路と同形化する）を加えて再適用した。`tactics.py` 側の配線は、レビュー修正（`is_valid_minimap_frame` の `strict_shape`、`_agent_tracks` の `valid_cache`）を保持するため `2806089` の丸ごと復元ではなく差分手編集で反映した。再測定（`eval_r2.py --tag reapply_final`、案1〜4全適用）で Sunset 同一座標 Omen FP `5 → 0` の維持を確認し、生成軌跡が `prop3_d04` と完全一致した（Raw 削除 155件・軌跡削除 39点・目視サンプル50件の真FP 49/50 (98.0%) の監査結果も同一対象として再現）。焼き付き対策の追加ガード（同ラウンド・同キャラの高確信点近傍は static 除外の対象外にする）は今回は実装せず、次段の課題として BACKLOG に `det-quality-r3-static-guard` を登録した。

### 案4: `interp_kind` タグ付け（測定のみ先行・挙動無変更）

- **実施内容**:
  - `vreplay/track.py`: `resample`, `drop_outliers`, `_backfill_start`, `build` に `interp_kind: dict | None = None` を追加し、`"interp_between"` / `"hold"` / `"pre_tp"` / `"outlier"` / `"backfill"` の 5 種別を記録。既存の `src`（`det`/`interp`/`tp`）および座標・点数は一切変更していない（弱端点の補間制限も未実施）。
  - `vreplay/tactics.py`: `_agent_tracks` で `rt["tracks_interp_kind"]` を保存するようにした（`rt["tracks"]` 配列形式は不変）。
  - 単体テスト（`tests/test_det_quality_r2.py`）: 5 種別すべての記録、`interp_kind=None` との完全一致、`_agent_tracks` 出力互換を検証。
- **測定結果1（HEAD 状態 ＝ 項目0＋案1＋案4、`prop1` ベース、25ラウンド & V60、`eval_prop4_on_prop1.json`）**:
  - **挙動無変更確認**: 全 25 ラウンドで `24cb3e3` `track.py`（`interp_kind=None`）と軌跡が **0 ラウンド差分（完全一致、削った点 0 件、3点セット差分 0.00pt）**、全 `"interp"` 点と `interp_kind` の 1対1 不整合も **0 件**。
  - **25ラウンド全体の種別内訳**（`det=5,856`, `interp=1,357`, `tp=5`）:
    - `interp_between`: **797**（`interp` の 58.7%）
    - `backfill`: **329**（24.2%）
    - `hold`: **231**（17.0%）
    - `pre_tp`: **0** / `outlier`: **0**（単体テストで記録動作を確認済み）
  - **Dataset V（60f、`tol=1.5D`）種別別の位置一致率（TP+Swap）・ID TP率・Ghost率**:
    - 参考 `det`（399件）: 位置一致 `375 (93.98%)` / ID TP `296 (74.19%)` / Ghost `24 (6.02%)`
    - `interp` 全体（130件）: 位置一致 `84 (64.62%)` / ID TP `62 (47.69%)` / Ghost `46 (35.38%)`
    - **`backfill`**（17件）: **Ghost `15 (88.24%)`** / 位置一致 `2 (11.76%)` / ID TP `1 (5.88%)`（案2差し戻し状態では Ghost 率が 88% 超と突出）
    - **`hold`**（31件）: **Ghost `12 (38.71%)`** / 位置一致 `19 (61.29%)` / ID TP `13 (41.94%)`
    - **`interp_between`**（82件）: **Ghost `19 (23.17%)`** / 位置一致 **`63 (76.83%)`** / ID TP `48 (58.54%)`（位置精度が高く、一律抑制は副作用が大きい）
- **測定結果2（参考：`prop3_d04` ＝ 案2＋案3適用時ベース、`eval_prop4.json`）**:
  - 挙動無変更 `0` ラウンド差分、1対1不整合 `0` 件。25R `det=5,792, interp=1,394, tp=3`（`interp_between=829 (59.5%), backfill=314 (22.5%), hold=251 (18.0%)`）。V60 `interp`（128件）: `backfill`（17件）Ghost **`13 (76.47%)`**、`hold`（31件）Ghost `10 (32.26%)`、`interp_between`（80件）Ghost `18 (22.50%)`。
- **採否判定**: **採用（測定タグ記録、挙動無変更）**。次段（r3）および案2採否判断で、`interp_between` を残しつつ **`backfill`（HEAD で 88.24% / 案2+3適用時で 76.47% Ghost）** と弱端点 `hold` を絞る根拠が定量的に得られた。
  - ※注記（`reach` 超過分岐の扱い）: `resample` 内で `reach` を超える跳躍区間の直前位置保持（`:382`）も今回 `"interp_between"` に合算されており、純粋な保持点と厳密に分離する場合は次段で別ラベル（例: `jump_hold`）への切り分け余地がある。

### 項目5: 表示面の実装（score < 0.62 と `interp` の既定非表示＋トグル／引数復元）

- **共通方針**: `score < 0.62` の点と `interp` 由来点（`src == "interp"` / `source == "interp"` / `interp_kind` / `temporal in {"interp","overlap_interp","snap_low","overlap_snap"}`）を**既定で非表示**とし、HTML ではチェックボックストグル、静的画像生成では引数または `cfg["display"]["show_low_interp"]` で復元できるようにした。**保存済みラベルや書き出し JSON スキーマ、分類・集計ロジックは未変更**。
- **対象ファイル別変更内容**:
  1. `tools/agents_check_html.py`:
     - **変更内容・既定の挙動**: 通常モード（`TEMPLATE`）とブラインドモード（`BLIND_TEMPLATE`）の両方に `#showLowInterp` チェックボックス（**既定未チェック＝非表示**）と件数表示 `#lowInterpInfo`、判定関数 `isLowOrInterp(p)` を追加。通常モードでは `vis(p)` で採用点のうち低スコア/`interp` を隠し、ブラインドモードでは `match(fr)` 内の `K` から除外し、`exportData()` トップレベルに `show_low_interp` / `min_score: 0.62` を記録する。`localStorage` キー・既存 JSON フィールドは維持。
     - **戻し方**: 画面上部の `低スコア (<0.62) / 補間点 (interp) も表示` チェックボックスを ON にすると即時再描画・再集計される。
  2. `tools/render_match_gifs.py`:
     - **変更内容・既定の挙動**: `_is_hidden_low_interp` を追加し、`_draw_annotated_frame` および `render_match_gifs` に `show_low_interp: bool = False, min_score: float = 0.62` を追加。既定の `rXX_annotated.gif` では該当点を描かず、同時に全点描画版 `rXX_annotated_all.gif` を生成して `match_summary.json` に `gif_all_file` と任意メタ（`score`/`src`/`interp_kind`/`temporal`）を追加（既存キー不変）。`index.html` の `#toggleLowInterp` は既定 OFF。
     - **戻し方**: `index.html` では `#toggleLowInterp` を ON にすると `rXX_annotated.gif` ↔ `rXX_annotated_all.gif` が切り替わる。生成時は CLI `--show-low-interp`（`--min-score`）または引数 `show_low_interp=True` で既定側も全点描画に戻せる。
  3. `tools/build_playbook_html.py`:
     - **変更内容・既定の挙動**: `_is_low_or_interp_agent` を追加し、`classify_rounds` で `opening_agents` に任意メタを付与・`gif_all_file` を伝搬。`render_playbook_html` では該当エージェントチップへ `.low-interp-chip.low-interp-hidden`（`display:none`）を付け、ツールバーの `#toggleLowInterp` を既定 OFF にした（`classify_rounds` のタグ・陣形判定は不変）。
     - **戻し方**: `#toggleLowInterp` を ON にすると非表示チップを表示し、`gif_all_file` を持つラウンド画像を `rXX_annotated_all.gif` へ切り替える（`reset-all` で既定 OFF へ戻る）。
  4. `vreplay/board_img.py`:
     - **変更内容・既定の挙動**: `_point_hidden`（文字列スコア `"x"` 等を安全に無視し数値のみ `< min_score` 判定、`tracks_interp_kind` の `"1:Agent"` / `agent` 両形式に対応）と `show_low_interp: bool | None = None, min_score: float = 0.62, cfg: dict | None = None` を `from_tracks`（`pts=None` 許容）・`from_round`・`motion` に追加。既定（`False`）は低スコア/`interp` 点を除外して描画対象を選ぶ。
     - **戻し方**: 関数引数 `show_low_interp=True` または設定 `cfg={"display": {"show_low_interp": True}}` で全点描画に戻る。
  5. `vreplay/playbook_v5.py`:
     - **変更内容・既定の挙動**: `_is_hidden_track_pt`・`_show_low_interp` を追加し、`_positions_at`（`r["tracks"]` および `rr["tactics"]["tracks"]` フォールバック、`"team:agent"` 形式対応、`show=False` 時は非表示点の代わりに 4.0 秒超離れた別時刻点を誤描画しないよう `abs(near[0] - e) <= 4.0` を適用）・`build_phase_boards`・`_ensure_play_gif`・`generate` に `show_low_interp: bool | None = None, min_score: float = 0.62` を追加。既定（`False`）は表示図・実プレイ軌跡 GIF の座標取得から `<0.62` と `interp` を除外する。
     - **戻し方**: 引数 `show_low_interp=True` または `cfg["display"]["show_low_interp"] = True` で復元できる。
- **Space（フェーズラベル付け UI、`huezuraberufu-ke`）向け成果物（未適用）**:
  - 生成スクリプト: `C:\Users\Aokki\det_quality_r2_work\prepare_space_update.py`（`C:\Users\Aokki\phase_labels_work\openings_754742.json` と `C:\Users\Aokki\barrier_v2_data\reports\{ascent,summit}.json` を**読取専用**で参照し、既存ファイル・ラベルには一切未変更）。
  - 更新用 dataset: `C:\Users\Aokki\det_quality_r2_work\space_update\dataset_r2_filtered.json`（試合 `754742` Ascent 16R＋Summit 14R = 30 ラウンド、`excluded_rounds` 13 件保持、`display_policy: {"min_score": 0.62, "hide_interp": true, "default_show_low_interp": false}`、各点へ `score`/`src`/`interp_kind`/`hidden_default` 付与）。総点数 **3,376** 点中、既定表示 **2,284** 点、既定非表示 **1,092** 点（低スコア `<0.62`: 1,029 点、`interp`: 393 点、両方重複: 330 点）。
  - 変更仕様書: `C:\Users\Aokki\det_quality_r2_work\space_update\SPACE_UPDATE_SPEC.md`
  - **状態明記**: **Space（`huezuraberufu-ke`）への適用は窓口側の残作業であり、現時点では未適用**。

### テスト結果

1. **対象テスト（Sonnet 1周目指摘反映後の関連一式）**:
   ```powershell
   python -m pytest -x -q tests/test_track_coverage_r1.py tests/test_track_measure_r1.py tests/test_agents.py tests/test_track_fix5.py tests/test_track_coverage_r3.py tests/test_track_fix4.py tests/test_board_img.py tests/test_playbook_v5.py tests/test_playbook_v5_smoke_summary.py tests/test_render_match_gifs.py tests/test_build_playbook_html.py tests/test_opening_playbook.py tests/test_det_quality_r2.py
   ```
   - 結果: **`157 passed in 43.90s`**（exit code `0`、`tests/test_det_quality_r2.py` の新規単体テスト 18 件を含む全件成功）。
2. **全体スイート（`python -m pytest -q`、ログ: `C:\Users\Aokki\det_quality_r2_work\pytest_full_r2.log`）**:
   - 結果: **`16 failed, 610 passed, 1 skipped, 9 warnings in 347.05s`**
   - 失敗 16 件の集合確認（`main` `24cb3e3` ベースラインの環境依存 16 件と**集合レベルで完全一致**、本タスク起因の新規失敗 **0 件**）:
     - `tests/test_batch.py` ×2 (`test_batch_processes_once_then_skips`, `test_batch_removes_all_video_parts`)
     - `tests/test_e2e_video.py` ×1 (`test_analyze_video_on_real_hud`)
     - `tests/test_layout.py` ×1 (`test_riot_scores_not_mixed_with_seed`)
     - `tests/test_light_import.py` ×1 (`test_upsert_only_runs_with_workflow_packages_only`)
     - `tests/test_outputs.py` ×4 (`test_pipeline_no_video`, `test_pipeline_upsert_only`, `test_pipeline_parallel_maps_over_several_days`, `test_failed_map_is_retried_without_force`)
     - `tests/test_tier1.py` ×1 (`test_batch_ids_and_dry_run`)
     - `tests/test_video_cache.py` ×4 (`test_resolve_cookies`, `test_fetch_saves_to_cache`, `test_low_resolution_retries_other_method`, `test_low_resolution_fails_map`)
     - `tests/test_warehouse_drive.py` ×2 (`test_drive_db_is_written_back_atomically`, `test_broken_db_is_moved_aside_and_rebuilt`)
   - 通過数はベースライン `592 passed` → **`610 passed`**（`tests/test_det_quality_r2.py` の +18 件分が増加、既存テストの削除・スキップ・緩和なし）。

### 青木に決めてほしいこと（承認待ち・重要事項）

1. **案2（`_backfill_start` の開幕窓制限＋床内補正）の基準読み替え承認と再適用要否**:
   - 現象: 位置を問わず時刻存在のみで数える `track_coverage` では `any -0.36pt / vis_any -0.12pt` となるため文字通りの「3点セット悪化なし」を満たさず暫定差し戻しとしたが、削った 27/27 (100%) は全数「偽位置ドリフト」であり、`start` 欠け `0→0`・V60 位置つき `any` (`posR`) `88.29%` 不変・V60 位置 P `+0.66pt`、さらに HEAD の案4測定でも `backfill` の V60 ゴースト率は **88.24% (15/17)** に達する。
   - 判断事項: 「位置誤りの補間削減は `any` 減を許容する（`vis_any` で `start` 欠け非悪化＋位置基準改善＋偽位置除去で判定する）」と基準を読み替えて案2を再適用（`2806089` / `patches\prop2_4_track_2806089.patch` 等）してよいか。
2. **案3（背景自己比較 `filter_static`, `δ=0.04`）の基準読み替え承認・再適用要否・次段対策**:
   - 現象: `δ=0.04` で Sunset `(0.623, 0.944)` Omen FP `5→0`・H43 ID P `+2.09pt`・V60 Track 位置 P `+1.08pt` / R `+0.58pt`・Raw 50件目視 `49/50 (98.0%)` 真FP を達成した一方、`track_coverage` では `det -64 (-0.86pt) / vis_det(0.5) -0.59pt` となり暫定差し戻しとした。`det -64`（`lost=78, gained=14`）の内訳は `saved_match` 26/78（33.3%、主に背景中央値へ焼き付いた定位置守りだが 24/26 は `interp` 回復）、`saved_FP` 24/78（30.8%）＋ `saved_none` 28/78（35.9%、`haven r14` 「C」文字誤検出等）。
   - 判断事項: (a) 同上、位置 P/R 改善＋目視 98.0% 真FP＋`any -0.03pt` で読み替えて案3（Sonnet 指摘の `if not spawns:` と `build_detections.py` `spawns` 渡し修正込み）を再適用してよいか。(b) 再適用または次段へ進む場合、スポーン半径外の定位置守り焼き付き対策（例：同ラウンド・同キャラの高確信非静的点近傍は `"static"` 対象外とするガード）を入れるか。
3. **案1（追跡フレームへの `_frame_matches_mask` 適用）の安全ガード採用追認**:
   - 測定データセット 800f 上は無効フレーム 0 件（削除 0 件＝目視条件該当なし）であり、実カットアウェイ除外は合成画像テストでのみ確認している。本番 VOD の安全ガードとしてこのまま採用維持でよいか。
4. **Space（`huezuraberufu-ke`）への表示仕様・データ適用タイミング**:
   - `C:\Users\Aokki\det_quality_r2_work\space_update\dataset_r2_filtered.json` および `SPACE_UPDATE_SPEC.md` を用意済み（現時点で Space 本体は未適用）。窓口側へ反映を依頼するタイミングをご判断ください。

### レビュー結果（Claude Code Sonnet、最大3周）

- **1周目**（対象コミット `2806089`、`review_out_r1.txt`）: **判定 `直してからマージ`**
  - 指摘された「必ず直すこと」5件（案2・案3の基準読み替えに関する暫定差し戻し＆青木確認事項節の追記、`agents.py` `if not spawns:` 修正、`build_detections.py` への `spawns` 渡し、`board_img.from_tracks` の `pts=None` ガード、`playbook_v5._positions_at` の `<= 4.0s` 許容）および「できれば直すこと」3件（`"team:agent"` 形式統一、`agents_check_html.py` ブラインド JSON への `show_low_interp`/`min_score` 記録、`tactics.py` の `strict_shape` と `valid_cache`）を反映し、案2・案3差分を `C:\Users\Aokki\det_quality_r2_work\patches\` へ退避した。
- **2周目**（対象コミット `f91645f`、`review_out_r2.txt`）: **判定 `マージしてよい`（必ず直すこと：なし）**
  - 「できれば直すこと」の文書注記 2 件（案1「削除 0 件のため目視該当なし」・r1「5/24 非ミニマップ」との関係・青木確認行、案4 `reach` 超過点の `"interp_between"` 合算注記）を本書へ追記し、`playbook_v5._positions_at` 手順2（`GM.snap`）は挙動検証済み範囲外として次段確認事項に残した。

---

## 完了レポート

1. **判定（レビュー）**: Claude Code Sonnet（2周目） **`マージしてよい`**（`必ず直すこと: なし`）。
2. **ブランチとコミット**:
   - 作業ツリー: `C:\Users\Aokki\programing\vr-det-quality-r2` / ブランチ: `task/det-quality-r2`（ベース: `main` `24cb3e3`）
   - `50b909a`（事前準備: 指示書・BACKLOG行）→ `2806089`（案1〜4・項目5 実装・測定）→ **`f91645f`**（Sonnet 1周目反映・案2/3暫定差し戻し・Sonnet 2周目 `マージしてよい` 対象）→ 本完了レポート／BACKLOG最終コミット（push・PR・マージ未実施）。
3. **案ごとの実施有無と数字（項目0 ベースライン `item0_base` との比較）**:
   - **項目0（実施・完了）**: 本番同形 `mask` (`MM.warp_art`)＋`background`＋`temporal` ハーネス、`invalid_frame` 別枠集計、クロス表実装。`item0_base`（25R / 800f, 分母 7,433）: 無効フレーム `0/800`、`det 78.78% (5856/7433)`、`any 97.08% (7216/7433)`、`whole 0`、`vis_det(0.5) 84.38%` / `vis_any(0.5) 99.02%`、`vis_det(1.0) 86.60%` / `vis_any(1.0) 99.03%`、H43 ID P `93.04%` / R `79.38%`（Sunset Omen FP 5）、V60 Track 位置 P `86.79%` / R `88.29%`（`high` 位置 P `82.89%` / R `92.88%`）。
   - **案1（実施・採用〔安全ガード〕）**: `prop1` vs `item0_base` → 全指標差分 **`0.00pt`**、正常フレーム誤削除 `0/800`。削除 `0` 件のため目視 ≥80% は該当なし（合成カットアウェイ除外は単体テストで確認済み）。
   - **案2（実施・測定・目視完了 → 暫定不採用〔基準読み替え承認待ちのためコード差し戻し〕）**: `prop2` vs `prop1` → `det ±0.00pt (78.78%)` / `any -0.36pt (-27点, 96.72%)` / `whole 0→0`、`vis_any(0.5) -0.12pt (98.90%)` / `vis_any(1.0) -0.09pt (98.94%)`、`start` 欠け `0→0`、V60 Track 位置 P `86.79% → 87.45% (+0.66pt)`・FP `70→66 (-4)`・位置 R `88.29%` 不変。削った 27/27 点全数監査で **偽位置ドリフト 27/27 (100.0%)**。文字通りの3点セット非悪化を満たさないため差し戻し（`2806089` / `patches/` に退避）。
   - **案3（実施・測定・目視完了 → 暫定不採用〔`δ=0.04` 確定、基準読み替え承認待ちのためコード差し戻し〕）**: `prop3_d04` vs `prop2` → `det -0.86pt (-64点, 77.92%)` / `any -0.03pt (-2点, 96.69%)` / `whole 0→0`、`vis_det(0.5) -0.59pt` / `vis_any(0.5) -0.22pt`、H43 ID P `93.04% → 95.13% (+2.09pt)`・**Sunset Omen `(0.623, 0.944)` FP `5→0`**、V60 Raw 位置 P `89.11% → 91.28%`、V60 Track 位置 P `87.45% → 88.53% (+1.08pt)` / R `88.29% → 88.87% (+0.58pt)`（`high` P `+1.41pt`, R `+1.09pt`）。Raw 50件無作為目視で **真FP 49/50 (98.0%)**・誤削除 1/50 (2.0%)。`det -0.86pt` が文字通りの非悪化を満たさないため差し戻し（`2806089` / `patches/` に退避）。
   - **案4（実施・採用〔測定タグのみ・挙動無変更〕）**: HEAD（`prop1` ベース）で `24cb3e3` と **0ラウンド差分**・1対1不整合 **0件**。25R `det=5,856 / interp=1,357 / tp=5`（`interp_between=797 [58.7%], backfill=329 [24.2%], hold=231 [17.0%]`）。V60 `interp` 130件の内訳は `backfill` Ghost **`88.24% (15/17)`** / `hold` Ghost `38.71% (12/31)` / `interp_between` Ghost `23.17% (19/82)`（参考 `prop3_d04` 時: `backfill` Ghost `76.47%`）。
4. **見本整備の結果**:
   - `C:\Users\Aokki\det_quality_r2_work\agent_icons\`（`manifest.json`, `all_agents_sheet.png`, 各 `<norm>.png`）へ現行ロスター **全30/30名** を実画像（`displayIconSmall`、`cv2.imread` 有効）として整備、欠け **0件**:
     `Astra`, `Breach`, `Brimstone`, `Chamber`, `Clove`, `Cypher`, `Deadlock`, `Fade`, `Gekko`, `Harbor`, `Hush`, `Iso`, `Jett`, `KAY/O`, `Killjoy`, `Miks`, `Neon`, `Omen`, `Phoenix`, `Raze`, `Reyna`, `Sage`, `Skye`, `Sova`, `Tejo`, `Veto`, `Viper`, `Vyse`, `Waylay`, `Yoru`。
5. **表示面の変更内容（`score < 0.62` と `interp` 既定非表示＋トグル／引数復元、既存ラベル・出力スキーマ保全）**:
   - `tools/agents_check_html.py`: 通常／ブラインド両テンプレートに `#showLowInterp`（既定 OFF）追加、ブラインド export に `show_low_interp` / `min_score` 記録。チェック ON で即時復元。
   - `tools/render_match_gifs.py`: `show_low_interp: bool = False, min_score: float = 0.62`（CLI `--show-low-interp` / `--min-score`）で `rXX_annotated.gif` は非表示、`rXX_annotated_all.gif`（`gif_all_file`）を併製し、`index.html` の `#toggleLowInterp`（既定 OFF）で切替。
   - `tools/build_playbook_html.py`: `#toggleLowInterp`（既定 OFF）で低スコア/`interp` チップを `.low-interp-hidden` 化し、`gif_all_file` 画像切替に対応（分類ロジック無変更）。
   - `vreplay/board_img.py`: `from_tracks`（`pts=None` 許容）・`from_round`・`motion` に `show_low_interp: bool | None = None, min_score: float = 0.62, cfg: dict | None = None` を追加（既定 `False`、引数または `cfg["display"]["show_low_interp"]` で復元、非数値 `"x"` 無視、`tracks_interp_kind` `"team:agent"` 対応）。
   - `vreplay/playbook_v5.py`: `_positions_at`・`build_phase_boards`・`_ensure_play_gif`・`generate` に同オプションを追加し、非表示時に 4.0 秒超離れた別時刻 det を描かない制御を実施。
   - Space（`huezuraberufu-ke`）: `C:\Users\Aokki\det_quality_r2_work\space_update\dataset_r2_filtered.json`（30R / 3,376点・既定非表示 1,092点）と `SPACE_UPDATE_SPEC.md` を作成済み。**Space 本体は未適用（窓口側の残作業）**。
6. **終わりの条件ごとの OK・NG・不明**:
   - 条件1（項目0 測定前提＋全エージェント見本記録）: **OK**
   - 条件2（案1〜案4 実施内容・3点セット・目視結果・採否記録）: **OK**（案1・4採用、案2・3は実測・目視済みで規定により暫定不採用・差し戻し記録）
   - 条件3（項目5 実装・変更内容明記・Space 成果物用意・未適用明記）: **OK**
   - 条件4（対象テスト・全体 `pytest -q` がベースラインと集合一致）: **OK**
   - 条件5（Sonnet レビュー「マージしてよい」、push/PR/マージ未実施）: **OK**
   - 条件6（`docs/tasks/det-quality-r2.md` と `docs/BACKLOG.md` 更新）: **OK**
7. **テスト結果**:
   - 対象テスト 13ファイル: **`157 passed in 43.90s`**（exit `0`）
   - 全体 `python -m pytest -q`: **`16 failed, 610 passed, 1 skipped, 9 warnings in 347.05s`**（失敗 16 件は `main` `24cb3e3` ベースラインの環境依存 16 件と集合完全一致、通過数 `592 → 610`、テスト削除・skip・緩和なし）。
8. **レビュー周回数**: **`2/3`**（1周目 `直してからマージ` → 2周目 `マージしてよい`）。
9. **使ったモデルと起動回数（分担内訳、`run_log.jsonl` 記録基準）**:
   - オーケストレーター: Antigravity Neon Orchestrator（`gemini-pro-orchestrator-neon`）— 進行管理、項目0/案1〜4測定・目視シート作成、`docs/tasks/det-quality-r2.md`・`docs/BACKLOG.md` 更新、Space 更新用データ/仕様書作成、ローカルコミット、レビュー起動。
   - 実装: Agy Gemini 4 Hydrogen（`gemini-4-hydrogen-medium` 固定・直列）— 起動試行数 **10回**（うち PowerShell クォート構文エラー `exit=2` が 1 回、正常完走 **9回** `seq=1..9`: 項目0ハーネス、案1、案2、案3、案3 `δ=0.04` 確定、案4、`_track_params` 修正、項目5表示面、Sonnet 1周目指摘修正）。
   - 設計相談: Claude Code Opus（`claude -p --model opus`）— **2回**（案1/2相談、案3相談）。
   - レビュー: Claude Code Sonnet（`claude -p --model sonnet`）— **2回**（1周目 `直してからマージ`、2周目 `マージしてよい`）。
   - Argon: **0回**（不使用）。
10. **範囲外変更の有無**: **なし**（`git diff --stat 24cb3e3..HEAD` の全変更ファイルが「触ってよいファイル」内、作業ツリー外 `C:\Users\Aokki\programing\valorant-replay-v5`・live データフォルダは一切未変更）。
11. **秘密情報**: トークン・API キー・Webhook URL・cookies 等の秘密情報には一切触れていない（diff スキャンでもゼロ、開始時クォータ確認も割合のみ記録）。
12. **青木に決めてほしいこと（重要事項のみ）**:
    - 上記「青木に決めてほしいこと（承認待ち・重要事項）」1〜4 のとおり（案2基準読み替え承認・再適用、案3基準読み替え承認・再適用・定位置守り焼き付き対策、案1安全ガード追認、Space UI 適用タイミング）。


## 後始末（2026-12-05）: 案2・案3 の再適用と Space 適用

- **青木の決定（2026-12-05）**: (1) 採用基準の読み替えを承認 — 「位置誤りの補間削減は、存在ベースの any の小幅減を許容し、位置基準の改善と偽位置除去で判定する」。この基準で案2・案3を再適用する。(2) 焼き付き対策ガード（同ラウンド・同キャラの高確信点近傍は static 除外の対象外）は次段の課題として BACKLOG と本書に明記し、今回は実装しない。(3) Space『フェーズラベル付け』へ表示更新を今すぐ適用する。
- **案2 の再適用結果**: 上記「案2」節の再適用 bullet のとおり（`prop2` を完全再現、削った27点＝偽位置ドリフト 27/27 の全数監査を再現）。
- **案3 の再適用結果**: 上記「案3」節の再適用 bullet のとおり（Sunset Omen FP `5 → 0` 維持、削った点の真FP率 49/50 (98.0%) の監査を同一対象で再現）。
- **再適用後の全体像（`reapply_final`、案1〜4全適用、25ラウンド・分母 7,433）**:
  - 存在ベース3点セット: `det 5792/7433 (77.92%)` / `any 7187/7433 (96.69%)` / `whole 0`、可視カバー率 `vis_det(0.5) 83.79%` / `vis_any(0.5) 98.68%`（`item0_base` 比: det `-0.86pt` / any `-0.39pt`、読み替え基準により許容）。
  - 位置基準: V60 Track 位置 P `86.79% → 88.53% (+1.74pt)` / R `88.29% → 88.87% (+0.58pt)`、H43 ID P `93.04% → 95.13% (+2.09pt)` / 位置 P `93.41% → 95.51% (+2.10pt)`、H43 FP `19 → 13`。
- **Space『フェーズラベル付け』への表示更新の適用（2026-12-05）**:
  - 適用内容: 埋め込み dataset を更新用 dataset（`C:\\Users\\Aokki\\det_quality_r2_work\\space_update\\dataset_r2_filtered.json`）の表示ポリシーと統合した。各選手に `pos` と同長の `score` / `src` / `hidden` 配列、トップレベルに `display_policy {min_score: 0.62, hide_interp: true, default_show_low_interp: false}` を追加し、再生コントロール列にトグル「低スコア (<0.62) / 補間点 (interp) も表示」（初期値 OFF）を追加した。OFF 時は `hidden` 点をマーカーと過去軌跡の線の両方から除外し「非表示: N点」バッジを表示、ON 時は全点を描画する（補間点マーカーは薄色）。
  - 適用前の検証: トラック 282/282 が更新用 dataset のアンカーと一致、アンカー 3,063 点の座標差は最大 0.0007（許容 0.01 以内）、`hidden` の再計算が更新用 dataset の `hidden_default` と 3,063/3,063 一致、ラウンドキー30件が従来 dataset と完全一致、全選手の `pos` 配列が従来版と同一（byte-identical を builder 側でも確認）。既定非表示は非 null 点 18,529 点中 4,770 点。
  - ラベルの保全検証: 適用前に `exportlabels` で保存済みラベル全30件（Ascent 16件・Summit 14件、全件 Agy 下書き）を記録し、適用後に再取得して `round_key` と全フィールド（`entry_shape` / `entry_site` / `post_plant` / `memo` / `updated_at`）が全件不変であることを確認した。欠落・変更は 0 件。
  - 表示の確認: builder の監査で OFF 初期状態（バッジ表示、t=1s で表示対象のみ描画）とトグル ON（全選手のマーカーと軌跡を描画）を確認した。
- **テスト結果（再適用後）**: 対象13ファイル `165 passed`（差し戻し時に外した案2・案3の単体テスト7件を復元して 157 → 164、さらに Sonnet 指摘 (1) の `spawns={}` ケースの単体テスト1件を追加して 165）。全体 `python -m pytest -q` は `16 failed, 618 passed, 1 skipped` で、失敗16件は `main` ベースラインの環境依存分と名前レベルで集合一致（新規失敗 0 件）。

- **レビュー結果（再適用分、Claude Code Sonnet、1周目）**: **「マージしてよい（VERDICT: OK TO MERGE）」**（必ず直すこと 0 件）。確認された点: 案2・案3の再適用が本書の仕様と一致、Sonnet 指摘2点の反映、`strict_shape` / `valid_cache` の保持、復元テストが7件＋ヘルパー2件のみで既存テストの削除・緩和なし、範囲外変更なし（`config/default.yaml` 未変更）。非ブロッキングの指摘2点: (1) `elif not spawns and in_window:` は冗長だが正しい（簡略化は任意）→ 現状の明示形のまま維持する。(2) `generate_detections` の `elapsed=float(t)` は `t` がラウンド相対秒である前提の確認推奨 → 確認済み: マニフェストの `t` はラウンド開始からの相対秒で、`deaths` も `track_measure.context` が開始相対で算出しており同一基準である。また `spawns={}` ケースのテスト不足の指摘には、上記の単体テスト1件追加で対応した。
