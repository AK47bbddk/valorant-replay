# タスク指示書：追跡カバー率の改善 r2（丸ごと欠けの診断＋可能な範囲の回収）

- **タスクID / ブランチ**: `tracking-coverage-r2` / `task/tracking-coverage-r2`
- **作成日**: 2026-12-02
- **ベース**: `main` (`7f98388`)

## 背景・目的

- 追跡カバー率の目標は、選手×秒（同定込み）で **単一フレーム（`det`）95% / 補完後（`any`）99.5%**。
- PR #23（`tracking-coverage-r1`）にて `vreplay/track.py` の `build()` に `rescue_missing`・`anchor_teams`・`backfill_start` を追加し、`config/default.yaml` の `tactics.track` で有効化済み。
- 生検知が保存されている 25 ラウンド（6 マップ、分母 7,433 選手×秒）での現在値は **単一（`det`）69.3% / 補完後（`any`）92.6%**。残る丸ごと欠けは **115 選手×秒** であり、「生検知が 1 つも無い選手」と切り分けられたが、その内訳（本当に検知器が見落としたのか、前段の割当て・照合や保存形式で落ちたのか）は未診断。
- 243 ラウンド全体での過去測定では、マップ別で Haven が最悪（補完後 86.6%）であった。

本タスクの目的は、以下の 2 点である。
1. **診断**: 25 ラウンドで残る丸ごと欠け（115 選手×秒）の発生段（(a) 検知そのもの / (b) 前段の割当て・照合 / (c) 保存形式）と分布（マップ・エージェント・ラウンド・攻守）を特定する。
2. **回収**: (b) や (c) のうち `vreplay/track.py` 等の範囲で直せるものがあれば実装し、同一 25 ラウンド・同一物差し（`tools/track_coverage.py`）で悪化なく回収する。(a) の検知器側の残りは件数・特徴を数値で切り分け、次タスク候補として記録する。

## 触ってよいファイル

- `docs/tasks/tracking-coverage-r2.md`
- `docs/BACKLOG.md`
- （回収が必要な場合のみ）`vreplay/track.py`, `tools/track_coverage.py`, `tests/test_track_coverage_r2.py`（または診断スクリプト）

## 診断手順

1. `tools/track_coverage.py` と同一の 25 ラウンド（`C:\Users\Aokki\trackr1\data\<map>\detections.json`, `report.json`, `background.png` および `C:\Users\Aokki\barrier_v2_data`）を対象に、`TR.build(..., rescue_missing=True, anchor_teams=True, backfill_start=True)` 実行後の丸ごと欠け（軌跡が空）となる `(round, team, agent)` をすべて抽出する。
2. 各欠け選手について、マップ・エージェント・ラウンド・攻守・生存秒数（`alive_ts`）の分布を集計する。
3. 各欠け選手の生検知データ（`detections.json` の各フレーム `found`）を走査し、以下を確認して発生段を切り分ける:
   - **(a) 検知そのもの**: 生検知データ内にその選手に対応する候補点（未割当て点や別エージェント名義の点など）が全く無い。
   - **(b) 前段の割当て・照合**: 生検知データ内に点・候補点が存在するが、`build()` までの経路（正規化・フィルタ・`drop_early_enemy`・`deaths` カット・`chain_and_jumps` 閾値・別名義誤割当など）で落ちた。
   - **(c) 保存形式**: 保存された生検知自体が間引かれている・欠落している等。
4. 選手×秒と件数（選手×ラウンド）の両方で内訳を出す。
5. (b)/(c) で `track.py` 等の範囲で安全に直せるものがあれば修正し、`tools/track_coverage.py` で変更前（`main` / `7f98388` 相当）と変更後（`new`）を比較測定する（`det%`・`any%` ともに悪化させないこと）。
6. (a) と判明した分について、マップ（Haven 集中か等）・エージェント・開幕位置や状況の特徴を数値でまとめ、検知器側タスクとして切り分けて記録する。

## 通すテスト

```powershell
python -m pytest -x -q tests/test_track_coverage_r1.py tests/test_track.py tests/test_track_metrics.py tests/test_temporal.py tests/test_tactics.py tests/test_track_fix4.py
python -m pytest -q
```

## 完了条件

- [x] 25 ラウンドの丸ごと欠け（115 選手×秒）について、マップ・エージェント・ラウンド・攻守の分布と発生段 (a)/(b)/(c) の内訳（件数および選手×秒）が特定されている
- [x] (b)/(c) で回収可能なものがあれば実装され、`tools/track_coverage.py` で変更前後の比較（`det%`・`any%` ともに悪化なし）が記録されている（本診断では `track.py` 内で安全に回収可能な件数は 0 件と切り分けられたため、コード変更なし・悪化なし）
- [x] (a) の検知器側残存分の特徴（数値）と次タスク候補が指示書に切り分けて記録されている
- [x] 対象テストおよび全テストが通り、既知の Windows 環境依存失敗 5 件（`e2e_video`, `layout`, `light_import`, `warehouse_drive` ×2）以外の失敗が増えない
- [x] 結果が本指示書および `docs/BACKLOG.md` に記録され、コミットされている

## 質問・ブロッカー / 相談票

（なし）

## レビュー結果・修正履歴

（未実施）

## 完了レポート

### 1. 診断結果：丸ごと欠け（4 件 / 115 選手×秒）の分布

対象 25 ラウンド（6 マップ・250 選手×ラウンド、分母 7,433 選手×秒）において、`new(config)`（`rescue_missing=True`, `anchor_teams=True`, `backfill_start=True`）実行後に丸ごと欠けとなった全件を抽出した。

#### 個別ケース一覧（全 4 件・計 115 選手×秒）
| # | マップ | ラウンド | チーム（攻守） | エージェント | 生存秒 (`alive_sec`) | 死亡時刻 | 生検知 (`detections.json`) | 同名ミラー有無 | 保存済み軌跡 (`openings_mass.json`) | 生検知内の別名義近接点（`saved` 位置から `dist < 0.05`） |
|---|---|---|---|---|---:|---:|---:|---|---|---|
| 1 | `haven` | R14 | T2 (`DEF`) | `Yoru` | 32 | 37.1s | 0 / 32 | なし (`raw=0`) | `pts=32, det=32` | **16 / 32 フレーム**に別名義で存在（`T1 Chamber` ×14, `T1 Sova` ×2、`d=0.023..0.040`、相手側 `saved` は `0.31..0.73` 離反） |
| 2 | `lotus` | R5 | T1 (`ATK`) | `Neon` | 32 | 61.6s | 0 / 32 | なし (`raw=0`) | `pts=26, det=7` | **1 / 7 フレーム**に別名義で存在（`t=22` `T2 Fade`、`d=0.0396`、`0.053..0.074` 含めると計 5/7）。`t=9,10` は `d<0.08` に候補なし |
| 3 | `lotus` | R8 | T1 (`ATK`) | `Neon` | 19 | 18.1s | 0 / 32 | なし (`raw=0`) | `pts=19, det=13` | **5 / 13 フレーム**に別名義で存在（`t=0,6,7,12,15`、`T2 Viper`/`T1 Vyse`/`T1 Viper`/`T2 Omen`/`T1 Omen`、`d=0.023..0.044`）。残余フレームは候補なし |
| 4 | `split` | R15 | T2 (`ATK`) | `Neon` | 32 | 39.7s | 0 / 32 | なし (`raw=0`) | `pts=0, det=0` | `saved` 自体も 0 点（生検知では `t=3` 攻撃スポーン付近に `T1 Raze` 誤ラベル疑い 1 点のみ） |

#### 属性別分布（件数 / 選手×秒）
- **マップ別**: `lotus` 2 件 / 51 秒（44.3%）、`haven` 1 件 / 32 秒（27.8%）、`split` 1 件 / 32 秒（27.8%）、`ascent`・`summit`・`sunset` 各 0 件 / 0 秒
- **エージェント別**: `Neon` **3 件 / 83 秒（72.2%）**、`Yoru` 1 件 / 32 秒（27.8%）
- **攻守別**: `ATK` **3 件 / 83 秒（72.2%）**、`DEF` 1 件 / 32 秒（27.8%）
- **ラウンド別**: `haven R14` (32s)、`lotus R5` (32s)、`split R15` (32s)、`lotus R8` (19s)

### 2. 発生段の内訳（(a) / (b) / (c)）

| 発生段 | 該当ケース | 件数 | 選手×秒 | 詳細 |
|---|---|---:|---:|---|
| **(a) 検知そのもの**（純粋な未検知） | `split R15 T2 Neon` | 1 件 | 32 秒 (27.8%) | `detections.json` にも `openings_mass.json` にも 0 点 |
| **(a)+(b) 複合**（前段の誤同定＋一部フレームの未検知） | `lotus R5 T1 Neon`, `lotus R8 T1 Neon` | 2 件 | 51 秒 (44.3%) | `saved` には計 20 `det` 点（7+13）が存在。生検知では一部（`R5` 1/7、`R8` 5/13）が他エージェント名義へ誤割当て、残りは候補点なし |
| **(b) 前段の割当て・照合**（`detections.json` 生成時の誤同定） | `haven R14 T2 Yoru` | 1 件 | 32 秒 (27.8%) | `saved` に 32/32 `det` 点あり。生検知でも 16/32 フレームで点が検出されているが、`T1 Chamber`/`T1 Sova` に誤同定され `(2, Yoru)` としては 0 件 |
| **(b') `track.py::build()` 内の落ち** | — | 0 件 | 0 秒 (0.0%) | `rescue_missing=True` により、生検知が 1 点でもある選手は 100% 軌跡化済み |
| **(c) 保存形式**（間引き・欠落） | — | 0 件 | 0 秒 (0.0%) | 全 25 ラウンドとも `32` フレーム（`t=0.0..31.0`, `1.0s` 刻み）が欠落なく保存済み。`extra=0`（未割当て点なし） |

### 3. 回収可否の判断とカバー率測定（`tools/track_coverage.py`）

- **判断**: 残る 4 件はいずれも `detections.json` 上で `own_raw = 0`・`mirror_raw = 0`・`extra = 0`（未割当て点や第 2 候補スコアなし）であり、点は他エージェント名義（例：`T1 Chamber`, `T2 Fade`, `T1 Vyse` 等）に分散して誤ラベルされている。`vreplay/track.py::build()` は視覚特徴を持たず `(team, agent)` 付き検出のみを受け取るため、他エージェントの点を欠け選手へ安全に付け替えることはできない（誤割当リスクが高い）。よって **`track.py` での回収は 0 件（コード変更なし）** とした。
- **測定結果（25 ラウンド・分母 7,433 選手×秒、`base`=`730bf54`, `new`=`HEAD` 変更なし）**:
  - `base`: `det 68.7%` / `any 85.8%`（`whole=370, start=326, mid=139, end=223`）
  - `new(config)`: `det 69.3%` / `any 92.6%`（`whole=115, start=0, mid=151, end=281`）
  - `saved`（参考）: `det 74.7%` / `any 92.0%`（`whole=64, start=216, mid=185, end=126`）
- **マップ別 `new(config)` 参考値**:
  - `ascent`: `det 82.0% / any 98.3%` (`whole=0, mid=8, end=19`)
  - `sunset`: `det 79.4% / any 98.7%` (`whole=0, mid=1, end=13`)
  - `split`: `det 69.9% / any 93.0%` (`whole=32, mid=40, end=49`)
  - `summit`: `det 74.4% / any 92.6%` (`whole=0, mid=26, end=64`)
  - `lotus`: `det 49.2% / any 84.0%` (`whole=51, mid=41, end=50`)
  - `haven`: `det 47.0% / any 83.5%` (`whole=32, mid=35, end=86`)

### 4. 検知器・照合器側の残存分と次タスク候補（切り分け）

目標（単一 `det` 95% / 補完後 `any` 99.5%）に対し、`track.py` 側の救済（`whole` 370→115, `start` 326→0）で `any 92.6%` まで到達したが、残るギャップは **検知器・前段照合器側の課題** である。

1. **丸ごと欠け 115 選手×秒の特徴**:
   - **エージェント偏重**: `Neon` が **3/4 件・83/115 秒（72.2%）** で全て攻撃側（Lotus R5/R8, Split R15）。`Yoru` が 1/4 件・32 秒（Haven R14 防衛側）。
   - **前段誤同定の寄与**: 3/4 件（83 秒: `haven R14 Yoru`, `lotus R5/R8 Neon`）では `openings_mass.json`（本番 `tactics.py` の 2 周目 `priors_for` 等を含む経路）で `det` が取れており、`detections.json`（単パス相当）では別名義へ吸い込まれていた。
   - **マップ偏重（`det%` 低下）**: `haven`（`det 47.0%`, `any 83.5%`, `end=86`）と `lotus`（`det 49.2%`, `any 84.0%`, `whole=51, mid=41, end=50`）が突出して悪い（`ascent`/`sunset` は `det ~80%, any >98%`）。
2. **次タスク候補（検知器・前段照合側）**:
   - **候補 1（前段照合の再実行 / 2 周目 `priors_for`・未割当て候補保存）**: `detections.json` 生成時に 2 周目 `priors_for` 照合を通す、または `found` に未割当てドット・第 2 候補スコアを残すことで、`haven R14 Yoru` や `lotus R5/R8 Neon` のような誤同定（最大 83 秒）を回収できる可能性が高い（再検知不要で照合やり直しのみ）。
   - **候補 2（検知器側の閾値・アイコン照合改善、`Neon`/`Haven`/`Lotus` 対策）**: `split R15 Neon`（`saved` でも 0 点）および `haven`/`lotus` の低 `det%`（47〜49%、`mid`/`end` 欠け）に対しては、`Neon` アイコンテンプレート／チーム枠色判定や `agent_dots` 閾値・`Haven`/`Lotus` ミニマップ背景とのコントラスト調整（再検知が必要）を検討する。

### 5. テスト結果

- 対象テスト: `python -m pytest -x -q tests/test_track_coverage_r1.py tests/test_track.py tests/test_track_metrics.py tests/test_temporal.py tests/test_tactics.py tests/test_track_fix4.py`
  → **74 passed**（29.63s）
- 全テスト: `python -m pytest -q`
  → **587 passed, 1 skipped, 5 failed**（445.90s）。失敗 5 件は既知の Windows 環境依存のみ（`test_analyze_video_on_real_hud`, `test_riot_scores_not_mixed_with_seed`, `test_upsert_only_runs_with_workflow_packages_only`, `test_drive_db_is_written_back_atomically`, `test_broken_db_is_moved_aside_and_rebuilt`）。
