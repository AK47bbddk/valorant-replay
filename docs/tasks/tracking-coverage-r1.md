# タスク指示書：追跡カバー率の改善 r1（同定の救済・スポーン側の所属固定・開始側の後方補完）

- **タスクID / ブランチ**: `tracking-coverage-r1` / `task/tracking-coverage-r1`
- **作成日**: 2026-12-02
- **参照すべき `PROMPT.md` の節**: 軌跡・照合に関する節のみ（必要な範囲だけ読むこと）

## 背景・目的

青木さんが設定した追跡精度の目標（2026-12-02、物差し確定済み）:

- 単位は「選手×秒」（同定まで含む）。開幕 0〜31 秒を対象とする
- **単一フレーム（実検知のみ）で 95%**、**ラウンド全体（時系列補完後）で 99.5%** を追えること

ベースライン実測（`barrier_v2_data` の保存済み軌跡 243 ラウンド・7 マップ）:

| 指標 | 現在値 | 目標 |
|---|---|---|
| 単一フレーム（`det` の秒） | 73.6%（52,024 / 70,734） | 95% |
| 補完後（点が存在する秒） | 92.1%（65,111 / 70,734） | 99.5% |

補完後も残る欠け 5,623 選手×秒の内訳:

1. **選手ごと丸ごと欠け 3,168（56%）** — 67/243 ラウンドで 1〜3 人の軌跡自体が無い。同定・照合の段階で落ちている
2. **開始側の空白 1,783（32%）** — 最初の検知点が出るまでの開幕数秒。補完は前方向に効かない
3. 中間の長い途切れ 992（18%）

このタスクの範囲は **主因 1 と 2 の解消** に絞る。検知器そのものの改善と Haven 個別対策は後続タスクとする。

青木さんの指示（2026-12-02）: **攻守の分離は初手バリア位置からの予測で行う**。開始時点のバリア側（スポーン側）で所属を決め、同一性の連続性で追う。テレポートで防衛側の同エージェントと位置が被っても、所属はスポーン側で固定する（攻撃 Harbor が防衛 Harbor の位置に被った実例あり）。

## 触ってよいファイル

- `vreplay/track.py`（本体）
- `vreplay/tactics.py`（`_track_params` への読み取り追加と `TR.build` への引き渡しのみ。それ以外は触らない）
- `config/default.yaml`（`tactics.track` への 3 キー追加のみ）
- `tools/track_coverage.py`（新規。測定ハーネス）
- `tests/test_track_coverage_r1.py`（新規）
- `docs/tasks/tracking-coverage-r1.md`（この指示書。作業記録・完了レポートを追記する）
- `docs/BACKLOG.md`（このタスクの状態だけ）

`valorant-replay-v5` 作業ツリーには触らない。push・PR・マージはしない（コミットまで）。

## 変更内容

対象は `vreplay/track.py` の `build()`。新規キーワード引数を 3 つ追加し、いずれも **既定は従来動作**（`False`）とする。`tactics.py` の `_track_params` が `config/default.yaml` の `tactics.track` から同名キーを読み、`TR.build` に渡す。config の初期値は測定結果を見て決める（下記「測定」を参照）。

### 1. 同定の救済パス（`rescue_missing`）

主ループの後、`_dets_by_key` に検出があるのに軌跡が得られなかったキー（鎖が空、または点が 0）について、緩和条件で鎖を組み直す。

- 第 1 段: `drop_lone_weak` を通さずに `chain_and_jumps` を組み直す
- 第 2 段: それでも空なら `chain_and_jumps` の `min_score` を下げて（例 0.45）再試行する
- 救済でも `deaths` のカットと `drop_early_enemy` は維持する（死後の点・敵陣の偽点まで復活させない）
- 救済で得た軌跡は通常と同じ形式 `(t, x, y, conf, src)` で返す（実検知なので `src` は通常どおり付く）
- 救済したキーは、既存の `fixed` / `jumps` と同じ流儀で、任意引数 `rescued`（dict）に `{(team, agent): 段数}` を記録できるようにする
- 検出が 1 つも無い選手は対象外（照合段の損失で、このタスクでは扱わない。完了レポートにその旨を書く）

### 2. スポーン側の所属固定（`anchor_teams`）

`spawns` と `attack_team` が与えられた場合のみ働く。両チームに同名エージェントがいるペア `(1, A)` / `(2, A)` について:

- 各キーの開幕数秒（目安 5 秒、`start + 5` まで）の検出重心と、自陣・敵陣スポーンへの距離を比べる
- **ペアの両方が「自分の所属と逆側に著しく近い」交差パターン** のときだけ、2 キーの検出リストを入れ替えてから鎖を組む。片側だけの証拠では入れ替えない（テレポート等の片側の飛びを誤って反転させないため）
- 「著しく」の閾値は `drop_early_enemy` の流儀（敵側距離 < 自陣距離 × 0.55）を目安に、重心ベースで判定する
- 入れ替えは任意引数 `swapped`（dict）に `{(team, agent): 相手チーム}` の形で記録できるようにする

### 3. 開始側の後方補完（`backfill_start`）

`spawns` と `attack_team` が与えられた場合、軌跡の最初の点が `t = 0`（ラウンド開始）より後にあるとき、自分のスポーン位置から最初の点へ向けて、格子時刻 `0 <= t < t_first` に `src = "interp"` の点を前に足す。

- `walls` がある場合: 床の道（`walls.path`、`resample` が使う `_floor_path` と同じ流儀）に沿って進める。道が無い区間はスポーン位置に留まる
- `walls` が無い場合: スポーンから最初の点までの直線距離が `run_reach(t_first)` 以内のときだけ直線補間し、届かない場合はスポーン位置に留まる点にする
- **壁を越える補完にしない**（上記の経路規則がその担保）
- conf は既存の補間・保持と同じ割引（×0.7〜0.8）
- 死亡カットには影響しない（開始側のみ）。`resample` の既存の `hold`（最初の点の前 3 秒）より手前を埋めるもので、重なる区間は後方補完側を優先して二重に点を出さない

### 4. 測定ハーネス `tools/track_coverage.py`

変更前後のカバー率を同じ物差しで測る。再生成に使う生検知は、検出が保存されている **25 ラウンド**（batch2 の 6 マップ）に限る（batch3 の 117 ラウンドは照合を回し直して作られており生検知が保存されていない。再照合はこのタスクの範囲外）。

- データ配置（デスクトップ）: `C:\Users\Aokki\trackr1\data\<map>\` に `detections.json` / `report.json` / `background.png`（map は ascent / haven / lotus / split / summit / sunset）
- 対象ラウンド: 各マップの `detections.json` に frames があるラウンド（Ascent 5、Haven 3、Lotus 3、Split 6、Summit 4、Sunset 4 = 計 25）
- 各ラウンドの組み立て（`tools/track_measure.py` と `tools/openings_eval.py` の流儀に合わせる）:
  - frames は当該ラウンドの `found` を相対秒 `t` のリストにする
  - report から `deaths`（相対秒）・`ults`・`callouts_placed`（`spawn_scale` とスポーン座標）・`attack_team` を取る
  - `TR.build(found, 0.0, 31.0, scale, every=1.0, aspect=320/304, deaths=..., ults=..., icon_frac=detections の icon_frac, lone_* / early_enemy_sec / spawns / attack_team は本番 config と同じ値, walls=可能な範囲で構築し、無理なら None を両条件で統一)`
- 2 条件を比べる:
  - **base**: `git show 730bf54:vreplay/track.py` を読み込んだモジュール（`tools/track_measure.py` の `load_base` と同じ方法）。新規引数は渡さない（＝従来動作）
  - **new**: 作業ツリーの `vreplay/track.py`。新規引数を有効にして組む
- 物差し（分母は条件間で固定）:
  - ラウンド × 選手（report `players` の 10 人）ごとに、生存秒 `{t ∈ 0..31 : t < min(death, 32)}` を分母とする（死亡が無ければ 32 秒）
  - 分子: その秒に点があるか（`det` のみ / 全 src）
  - 欠け分解: 丸ごと欠け（軌跡なし）/ 開始側（最初の点より前）/ 中間（最初と最後の点の間）/ 末尾（最後の点より後）
  - 参考列として、保存済み軌跡（`C:\Users\Aokki\barrier_v2_data\tracks\openings_mass.json`）の同 25 ラウンドの値も出す
- 出力: 条件ごとの det% / any% と欠け分解を表で表示し、`--json` でファイルにも書く

参考値（窓口が同じ物差しで先行測定した保存済み軌跡の値）:

| 範囲 | 分母 | det | any |
|---|---|---|---|
| 対象 25 ラウンド（保存済み軌跡） | 7,433 | 74.7% | 92.0%（欠け内訳: 丸ごと 64・開始側 216・中間 185・末尾 126） |
| 全 243 ラウンド（保存済み軌跡） | 70,734 | 73.6% | 92.1% |

- config の初期値の決め方: まず 3 機能とも config で `true` にして測る。new の det% が base を下回る、または any% の改善が欠け分解で説明できない場合は、その機能の config を `false` に戻し、理由を完了レポートに書く

## 通すテスト

```powershell
python -m pytest -x -q tests/test_track_coverage_r1.py tests/test_track.py tests/test_track_metrics.py tests/test_temporal.py tests/test_tactics.py
python -m pytest -q
```

新規テスト（`tests/test_track_coverage_r1.py`）に最低限入れること:

- 救済: 孤立した弱い検出だけの選手が、主ループでは落ち、`rescue_missing=True` で軌跡になる。`False` では従来どおり落ちる
- 救済の歯止め: 死亡時刻より後の検出は救済でも復活しない
- 所属固定: 両チーム同名エージェントが交差して始まる合成データで `anchor_teams=True` のとき所属がスポーン側に直る。片側だけ逆の場合は入れ替わらない。`False` では従来どおり
- 後方補完: 最初の点が遅い軌跡で、t=0 から点が付き、位置がスポーンから最初の点の間にある（壁ありの場合は壁の向こうに直線で出ない）。`False` では従来どおり
- 空入力・検出なしでも例外で落ちない

## 受け入れ条件

- [ ] `tools/track_coverage.py` で new の any% が base を明確に上回り、改善分が欠け分解（丸ごと欠け・開始側の減少）で説明できる
- [ ] new の det% が base を下回らない
- [ ] 新規テストが通り、既存テスト（test_track / test_track_metrics / test_temporal / test_tactics 等）を壊さない
- [ ] 全テストで既知の Windows 環境依存 5 件（e2e_video、layout、light_import、warehouse_drive×2）以外の失敗が増えない
- [ ] 新規引数・config キーの仕様と、測定の前後値（det / any / 欠け分解）を完了レポートに記録する
- [ ] 実装と別モデルのレビューで「マージしてよい」判定を取得済み（窓口側で実施）

## 質問・ブロッカー / 相談票（3周で解決しない・仕様判断が必要な場合）

- **相談先希望**: 司令塔（Orchestrator）
- **件名**: `vreplay/tactics.py` の `_track_params` 変更と既存テスト `tests/test_track_fix4.py::test_track_params_defaults_and_null` の衝突
- **詰まっていること**:
  指示書どおり `vreplay/tactics.py` の `_track_params` に `rescue_missing` / `anchor_teams` / `backfill_start` の 3 キーを追加すると、既存テスト `tests/test_track_fix4.py::test_track_params_defaults_and_null` が失敗する。しかし `tests/test_track_fix4.py` は本指示書の「触ってよいファイル」に含まれていない。
- **試したこと**:
  - `python -m pytest -x -q tests/test_track_coverage_r1.py tests/test_track.py tests/test_track_metrics.py tests/test_temporal.py tests/test_tactics.py` → 55 passed（すべて通過）
  - `python -m pytest -q` → 573 passed, 1 skipped, 6 failed
- **証拠（失敗したテストと該当箇所）**:
  - 既知の Windows 環境依存 5 件（`test_analyze_video_on_real_hud`, `test_riot_scores_not_mixed_with_seed`, `test_upsert_only_runs_with_workflow_packages_only`, `test_drive_db_is_written_back_atomically`, `test_broken_db_is_moved_aside_and_rebuilt`）以外に 1 件増加：
    ```text
    FAILED tests/test_track_fix4.py::test_track_params_defaults_and_null - AssertionError
    ```
  - `tests/test_track_fix4.py` L151-157:
    `assert TT._track_params({}) == {"death_grace": 1.0, "lone_gap": None, "lone_score": None, "lone_hold": None, "lone_span": None, "early_enemy_sec": None}` と dict 完全一致で比較している。
- **聞きたいこと**:
  1. `tests/test_track_fix4.py` を「触ってよいファイル」に追加して期待値（3 キー追加分）を更新してよいか？
  2. あるいは `_track_params` の返り値（6 キー）は維持し、`tactics.py` 側で別ヘルパー（例：`_track_flags(cfg)`）または `cfg["tactics"]["track"]` から直接 3 キーを読んで `TR.build` に渡す形にするか？
- **窓口の判定（2026-12-02）**: 1 を採用。`_track_params` の返り値に 3 キーを足すのが仕様の正しい形であり、dict 完全一致を見ている `tests/test_track_fix4.py` 側の期待値を更新する（窓口が実施）。別ヘルパーへの分離はしない。

## レビュー結果・修正履歴

<!-- Round 1〜3 の判定と対応内容を記録する -->

## 完了レポート

### 変更したファイル
- `vreplay/track.py`: `build()` に `rescue_missing`, `anchor_teams`, `backfill_start`, `rescued`, `swapped` を追加（既定 `False`/`None` で従来動作）。ヘルパー `_anchor_teams()`, `_backfill_start()` を追加。
- `vreplay/tactics.py`: `_track_params()` に 3 キーの読み取りを追加し、`TR.build()` 呼び出しに引き渡し。
- `config/default.yaml`: `tactics.track` に `rescue_missing: true`, `anchor_teams: true`, `backfill_start: true` を追加。
- `tools/track_coverage.py`（新規）: 25 ラウンド（6 マップ）を対象に `base`（`730bf54`）・`new`・`saved`（`openings_mass.json`）を比較する測定ハーネス。
- `tests/test_track_coverage_r1.py`（新規）: 7 件の単体テスト（救済・死亡後不復活・所属固定と片側無視・後方補完と壁迂回・空入力・`_track_params`）。
- `docs/tasks/tracking-coverage-r1.md`: 本相談票と完了レポートを追記。

### 測定の前後値（`python tools/track_coverage.py --ablation`、25 ラウンド・6 マップ）
| 条件 | 分母 | det% | any% | 丸ごと欠け (`whole`) | 開始側 (`start`) | 中間 (`mid`) | 末尾 (`end`) |
|---|---|---|---|---|---|---|---|
| `base` (`730bf54`) | 7,433 | 68.7% | 85.8% | 370 | 326 | 139 | 223 |
| `new(config)` / `new(all_on)` | 7,433 | 69.3% (+0.6pt) | 92.6% (+6.8pt) | 115 (-255) | 0 (-326) | 151 (+12) | 281 (+58) |
| `only_rescue` | 7,433 | 69.3% | 87.6% | 115 | 376 | 151 | 281 |
| `only_anchor` | 7,433 | 68.7% | 85.8% | 370 | 326 | 139 | 223 |
| `only_backfill` | 7,433 | 68.7% | 90.2% | 370 | 0 | 139 | 223 |
| `saved` (`openings_mass.json`) | 7,433 | 74.7% | 92.0% | 64 | 216 | 185 | 126 |

- `saved` は指示書の参考値（7,433 / 74.7% / 92.0% / 欠け 64・216・185・126）と完全一致。
- `new(all_on)` で救済 `rescued` は 8 件（ascent 4, haven 3, summit 1）、`swapped` は 0 件。全 6 マップで `any` が向上。
- 検出が 1 つも無い選手は `rescue_missing` の対象外（照合段の損失であり、本タスクの範囲外。残る `whole=115` は生検出 0 件等に起因）。
- `config/default.yaml` の初期値：3 機能とも `det%` を悪化させず、`any%` の改善（+6.8pt）が丸ごと欠け（370→115）・開始側（326→0）の減少で明確に説明できるため、3 キーとも `true` とした（`anchor_teams` は 25 ラウンド中では発火 0 件だが悪化もなし）。

### テスト結果
- 窓口が `tests/test_track_fix4.py` の期待値を更新済みであり、その時点での全テスト結果は **574 passed, 1 skipped, 5 failed**（失敗は既知の Windows 環境依存 5 件のみ）。
- レビュー修正ラウンドでテストを 2 件追加した後の実行結果は以下の「レビュー修正ラウンド」節を参照（対象スイート **57 passed**、全テスト **576 passed, 1 skipped, 5 failed**）。

### 窓口検証（2026-12-02、窓口が独立に再実行）

- `tools/track_coverage.py` を再実行し、Agy 報告と完全一致を確認（base det 68.7% / any 85.8%、new det 69.3% / any 92.6%、欠け whole 370→115・start 326→0）
- 対象テスト再実行: `tests/test_track_fix4.py tests/test_track_coverage_r1.py tests/test_track.py tests/test_track_metrics.py tests/test_temporal.py tests/test_tactics.py` → 72 passed
- 全テスト再実行: 574 passed / 1 skipped / 5 failed。失敗は既知の Windows 環境依存 5 件のみで、`test_track_params_defaults_and_null` は期待値更新により通過

## レビュー修正ラウンド（Sonnet レビュー対応）

### 実装・テストの追加修正
- `vreplay/track.py` の `_anchor_teams` に上限ガードを追加：まず入れ替え候補ペアを全て収集し、**3 ペア以上** の場合は誤判定の可能性が高いとしてどのペアも入れ替えない（`swapped` にも記録しない）。2 ペア以内なら従来どおり入れ替える。docstring にも仕様を追記。
- `tests/test_track_coverage_r1.py` に回帰テスト 2 件を追加：
  1. `test_anchor_teams_guard_skips_three_or_more_pairs`: 3 ペア交差時は入れ替わらず `swapped == {}`、2 ペア交差時は両ペアとも入れ替わること。
  2. `test_rescue_missing_respects_drop_early_enemy`: `drop_early_enemy` で落ちた敵側検出を `rescue_missing=True` が復活させないこと（ケース A）、および自陣側の孤立弱検出で救済された軌跡に敵側の点が混ざらないこと（ケース B）。

### 補足・確認事項
1. **保存済み軌跡（`saved`）との関係**:
   - 本番相当は保存済み軌跡（`saved`、`openings_mass.json`）であり、完了レポートの `+6.8pt` は再生成 `base`（`any 85.8%`）との比較値である。
   - 保存済み比では、`new` の `any` は **92.6% 対 `saved` 92.0%（+0.6pt）**、`det` は **69.3% 対 `saved` 74.7%（-5.4pt）**、丸ごと欠け（`whole`）は `saved` 64 に対し `new` 115 で、保存済みの方が少ない。
2. **再生成 `base` が `saved` より単一フレーム（`det`）で約 6pt 低い理由**:
   - **確認できた事実**: `tools/track_coverage.py` では `TR.build(..., every=1.0, ...)` で呼び出しているのに対し、本番 `vreplay/tactics.py`（`config/default.yaml` の `track_every: 5`）では `every=5.0` で呼び出す。`effective_lone_gap(lone_gap, every) = max(lone_gap, every + 1.0)` のため、`lone_gap=4.0` のとき測定側は `gap=4.0`、本番側は `gap=6.0` となり、`drop_lone_weak`・`lone_points` の判定やリサンプリング間隔が異なる。また `tools/track_coverage.py` は `walls`・`lone_*`・`early_enemy_sec`・`spawns`・`attack_team`・`deaths`・`ults`・`icon_frac` を渡している一方、`rules`（`None` 既定）や `fixed`/`jumps` は渡しておらず、本番 `tactics.py` 側では検出生成時に `AG.priors_for` による 2 周目照合も行われる。
   - **推測**: 保存済み軌跡（`openings_mass.json`）は生成時の `every` 設定や照合条件（2 周目 prior 照合や当時の閾値）の違いにより、保存時点の生検出・鎖の残り方が `detections.json` からの 1 秒刻み再生成より多く残っていた可能性が高い。
3. **測定範囲の限定**:
   - 本測定は batch2 で生検知が保存されている **25 ラウンド・6 マップ** のみを対象としており、243 ラウンド全体（batch3 の 117 ラウンドは生検知が無く再生成不可）への外挿はしていない。
4. **欠け分解の悪化分（`mid` +12、`end` +58）の説明**:
   - `only_rescue` の内訳は `whole` 370→115（-255）、`start` 326→376（+50）、`mid` 139→151（+12）、`end` 223→281（+58）である。
   - 救済により従来「丸ごと欠け（`whole`）」だった選手に短い軌跡が生成された結果、その選手のカバーできない生存秒が `whole` から `start` / `mid` / `end` へ再分類されたためであり、全体の `any%` が改善していることと矛盾しない。
5. **測定時の `walls` の有無**:
   - `tools/track_coverage.py` の `--map-icons` 既定パス（`C:\Users\Aokki\barrier_v2_data\map_icons`）に 6 マップ分のアイコンがあり、各マップの `background.png` も存在するため、`load_walls` は **6 マップ（ascent / haven / lotus / split / summit / sunset）全てで `None` でない**（`walls` 有り）ことを確認した。
   - `backfill_start` は `walls` 有りのときは床の道（`_floor_path`）に沿って補間し、無しのときは直線補間またはスポーン留置になる。
6. **`anchor_teams` の限界**:
   - 青木さんの実例（攻撃 Harbor が防衛 Harbor の位置に被った）は開幕以外でのテレポートで起きる事象であり、開幕 5 秒の重心判定では救えない（本測定でも `swapped` は 0 件）。中盤以降のテレポートは同一性の連続性での対応が別途必要であり、本タスクの範囲外である。
7. **`TR.build` 呼び出し元の確認結果**:
   - `git grep -n "TR\.build\|\.build(" vreplay/ tests/ tools/` で再確認した結果、本番コードの呼び出し元は `vreplay/tactics.py` L1933 付近の 1 か所のみで、`config` の `tactics.track` から 3 フラグを明示的に読んで渡している。
   - その他の呼び出し元は全てテスト（`tests/test_track.py`, `test_track_fix1.py`, `test_track_fix4.py`, `test_track_fix5.py`, `test_track_guard.py`, `test_track_jump_split.py`, `test_track_walls.py`, `test_track_coverage_r1.py`）および測定スクリプト（`tools/track_coverage.py`, `tools/track_measure.py`）であり、新規引数を渡さない箇所は既定 `False` で従来動作に影響しない。
8. **下流回帰の確認（`tools/openings_eval.py`）**:
   - `python tools/openings_eval.py --data C:/Users/Aokki/barrier_v2_data --out C:/Users/Aokki/trackr1_openings_eval.json` を実行した（`n_rounds=243`, `n_attack_labeled=156`）。
   - 実測結果：`attack.all.v2` = **117/156（75.0%）**、`attack.all.v1` = **123/156（78.8%）**、`attack.batch3.v2` = 85/117、`defense.v2.numeric` = 21/43、`defense.v2.key_lane` = 19/21（指示書記載の参考値 127/156 とは現時点の `openings_eval.py` / `barrier_v2_data` の出力で差異がある）。
   - なお、`openings_eval.py` は `barrier_v2_data` の保存済み軌跡を読むため `vreplay/track.py` の変更は直接は効かず、本確認は保存済み軌跡ベースのものである（軌跡を再生成しての再評価は本タスクの範囲外）。
9. **レビュー修正後のテスト結果**:
   - `python -m pytest -x -q tests/test_track_coverage_r1.py tests/test_track.py tests/test_track_metrics.py tests/test_temporal.py tests/test_tactics.py`: **57 passed**
   - `python -m pytest -q`: **576 passed, 1 skipped, 5 failed**（失敗は既知の Windows 環境依存 5 件：`test_analyze_video_on_real_hud`, `test_riot_scores_not_mixed_with_seed`, `test_upsert_only_runs_with_workflow_packages_only`, `test_drive_db_is_written_back_atomically`, `test_broken_db_is_moved_aside_and_rebuilt` のみ）
