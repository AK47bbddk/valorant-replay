# タスク指示書：検知器診断・改善 r1（Split 再生成再現度と Neon 検知漏れの切り分け・修正）

- **タスクID / ブランチ**: `tracking-detector-r1` / `task/tracking-detector-r1`
- **作成日**: 2026-12-03
- **ベース**: `main` (`7f98388`)

## 背景・目的

- 追跡カバー率の目標は、選手×秒（同定込み）で **単一フレーム（`det`）95% / 補完後（`any`）99.5%**。
- `r4` で `haven` / `lotus` / `split` の 3 ユニットの `detections.json` を本番相当に再生成した状態（旧パラメータ）で全体は `det 75.1% / any 95.4% / whole 32`（`whole` の正体は再生成で消えた `split` R15 team2 `Omen`）となった後、青木判断で `split` の測定データのみ原本（`.bak_r4`）へ戻され、現在の `live` 状態（`det 75.3% / any 95.8% / whole 32`、`whole` の正体は `split` R15 攻撃 `Neon`）になった。残る壁は検知器（`vreplay/agents.py` 等）そのものにある。
- 本タスクでは、次の 2 つの診断を行い、**原因が特定でき、かつ修正の効果が測定で裏付けられる場合のみ**、許可ファイルの範囲で修正実装・効果検証を行う。

## 前提確認の結果（2026-12-03 実施）

- `C:\Users\Aokki\trackr1\data\split\detections.json`:
  - SHA256: `71C49451EE92F09C04DA2CD2685488220AFBD76AD32D7B3007AA73075AD48F7A`
  - `detections.json.bak_r4` SHA256: `71C49451EE92F09C04DA2CD2685488220AFBD76AD32D7B3007AA73075AD48F7A`
  - **判定**: **一致**（並行タスクにより原本 `.bak_r4` へ戻し済み）。`r4_work\split\detections_new.json`（SHA256: `72C332114266645AA2999CFC4A889C5D1AD384C688063EC6EE51A590A0C53D26`）を再生成版として比較に用いる。
  - `live` の測定データ（`C:\Users\Aokki\trackr1\data\`）は一切書き換えない。再生成検証や前後測定はリポジトリ外の作業用コピー（`C:\Users\Aokki\det_work\data` 等）で行う。
- `C:\content`: **存在しない**（`C:\content_r4_stray` に退避済み）。テスト前に再確認し、本タスクで作成された場合は退避する。

## やること

1. **診断 A（Split 再生成の再現度）**:
   - 原本（`detections.json.bak_r4`）と再生成版（`r4_work\split\detections_new.json`）で、`split` R15 team2 `Omen` の点をフレーム単位で比較する。
   - 原本で何フレーム・どの位置に点があるか、再生成版では `found` / `unassigned` / `second_score` に何が残っているかを確認する。
   - 点が消えた段を候補ごとに数字で切り分ける:
     1. フレーム抽出の時刻対応・ROI の差
     2. アイコンキャッシュ／テンプレートの差（`C:\content` 等、アイコンの出所が原本生成時と違う可能性）
     3. `agent_temporal`（2 周目）の有無による差（`--temporal` なしでも再現するか）
     4. `AG.match`（`vreplay/agents.py`）の閾値・候補生成・チーム枠色判定・負テンプレート・人数キャップのどこか
2. **診断 B（Neon 検知漏れ & Haven/Lotus 残課題内訳）**:
   - `split` R15 攻撃 `Neon`（team2、本番保存軌跡でも 0 点）について、`r4_work\split\frames`（R15 の 32 フレーム）上で Neon のドットがどう見えているかを調べ、`AG.match` のどの段で落ちるか（候補生成 `agent_dots`、顔スコア閾値、チーム／リング色判定、割当ての競合、負テンプレート却下）をフレームごとに証拠を出して特定する。
   - あわせて、再生成後の `haven` / `lotus` で `det` が 72〜74% に留まる残りの内訳（どのエージェント・ラウンドで `det` 秒が落ちているか）を集計し、共通要因があれば記録する（範囲はこの集計まで）。
3. **実装（条件付き）**:
   - 診断で原因が特定でき、修正の効果が測定で裏付けられる場合のみ、許可ファイルの範囲で修正する。
   - 効果検証は対象ユニットの再生成（作業用コピー上）＋ `tools/track_coverage.py` の前後比較で行い、対象以外のマップで悪化が無いことを確認する。
   - 原因が特定できない、または修正が全体を悪化させる場合は、無理に実装せず、診断結果と次の打ち手を本指示書に数字つきで残して止める。
4. **テスト**:
   - 対象テストと `python -m pytest -q` を実行する。全体の失敗は既知の Windows 環境依存 5 件（`e2e_video`, `layout`, `light_import`, `warehouse_drive` ×2）のみであること。
   - 全テストの前に `C:\content` の有無を確認し、自分が作ったものなら `C:\content_det_r1_stray` へ退避して記録する。

## 触ってよいファイル

- `vreplay/agents.py`
- `vreplay/tactics.py`（照合呼び出し部のみ・必要な場合のみ理由を明記）
- `config/default.yaml`（検知関連パラメータのみ・必要な場合のみ）
- 検知・照合関連の `tests/`
- `tools/build_detections.py`
- `docs/tasks/tracking-detector-r1.md`
- `docs/BACKLOG.md`
- ※ `config/kb/` の YAML と `tests/fixtures/` の画像は変更禁止。測定データの直接差し替え禁止（作業用コピーのみ可）。`valorant-replay-v5` 作業ツリー不接触。秘密情報不接触。

## 質問・ブロッカー / 相談票

（なし）

## 診断 A 結果（Split R15 team2 Omen 再生成再現度）

- **実行スクリプト・出力**: `C:\Users\Aokki\det_work\diag_a.py` (`diag_a_out.txt`), `diag_a_repro.py` (`diag_a_repro_out.txt`), `diag_a_detail.py` (`diag_a_detail_out.txt`), `diag_a_check.py` (`diag_a_check_out.txt`)
- **原本 (`detections.json.bak_r4`) vs 再生成版 (`r4_work\split\detections_new.json`)**:
  - `bak` は R15 T2 `Omen` が **7/32** (`t=3, 6, 16, 21, 22, 28, 29`, score `0.62〜0.71`, `rim=None`, `temporal` キーなし)。
  - `new` は R15 T2 `Omen` が **0/32**。
- **4 候補の切り分け**:
  1. **フレーム抽出の時刻・ROI 差**: `bak` の座標は `new` (`r4_work\split\frames`) の `dt=+1` 秒フレームと `0.000〜0.014` で一致する選手が多く（例: `t=6` T1 Omen `(0.184, 0.365)` が `new t=7` と完全一致）、抽出時刻が約 +0.5〜+1 秒ずれている。また `bak` には `rim` フィールドが無く旧版 `AG.match` で生成されている。
  2. **アイコンキャッシュ／テンプレート差**: `icon_frac` は `bak` / `new` とも `0.03596760011757307` で完全一致。`C:\content_r4_stray\drive\MyDrive\valorant-replay` から全 6 名（Fade, Neon, Omen, Raze, Viper, Yoru）を読み込み済み。
  3. **`agent_temporal` の有無**: `diag_a_repro.py` で `force_temporal=False` (Cond 1) / `True` (Cond 2) ともに R15 T2 `Omen` は **0/32** であり、2 周目の有無は原因ではない。
  4. **`AG.match` のどこで落ちたか**: **`filter_neg`（`yoru_tether`, `neg_diff=0.15`）による全件却下**。`diag_a_detail.py` により、現行コードでも R15 の 8 フレーム（`t=3, 5, 6, 24, 26, 28, 30, 31`）で T2 `Omen` が score `0.62〜0.70` で一度検出されているが、**全 8 件が `reason="neg"` で却下**されていた。`neg_diff=None` (`Cond 3`) にすると 7/32 フレーム（`t=3, 5, 6, 26, 28, 30, 31`）が `found` に残る。

## 診断 B 結果（Split R15 Neon 検知漏れ & Haven/Lotus 残課題内訳）

- **実行スクリプト・出力**: `C:\Users\Aokki\det_work\diag_b_neon.py` (`diag_b_neon_out.txt`), `diag_ab_inspect.py` (`diag_ab_inspect_out.txt`), `diag_b_hl.py` (`diag_b_hl_out.txt`), `diag_reasons.py` (`diag_reasons_out.txt`)
- **1. Split R15 T2 `Neon` 検知漏れ**:
  - `self_score(Neon) = 0.8987`（他エージェント `0.880〜0.931` と同等）であり、テンプレート自体は正常。
  - `AG.match` 1 周目 (`diag_b_neon.py`) では `t=01` のみ `found=1`（`diag_ab_inspect.py` では `(0.256, 0.612) s=0.658`）。残り 31 フレームは `found=0`。
  - 落ちている段の証拠:
    - **顔スコア閾値 (`reason="thr"`, `thr=0.61`)**: `t=00` (`0.58`), `t=06` (`0.55`), `t=08` (`0.55`, `cand_best=0.605`), `t=10` (`0.54`), `t=14` (`0.55`), `t=15` (`0.56`) などで、T2 集団近傍 `(0.19〜0.26, 0.50〜0.61)` の `warm` 候補上で `Neon` が 1 位スコアを出しているが、`0.54〜0.605` で `thr=0.61` 未満となり却下。
    - **味方密集・候補未生成**: `t=02, 11, 24, 26, 28, 30, 31` 等では `Neon` が上位に来る候補自体が無く（`Fade`/`Viper`/`Yoru` と重なりまたはリング弱）、全画面テンプレート検索 (`full_peak`) でも `0.14〜0.58` と低い。
- **2. Haven / Lotus 再生成後 `det` 残り内訳**:
  - **Haven** (`alive=925, det=669 [72.3%], any=893 [96.5%]`):
    - 低 `det` エージェント: `Sova 57.1%` (`108/189`, drop=81), `Neon 58.2%` (`110/189`, drop=79), `Chamber 72.7%` (`128/176`, drop=48), `Omen 78.1%` (`75/96`)。
    - ワーストケース: `R14 T2 Neon 6.2% (2/32)`, `R14 T2 Sova 21.9% (7/32)`, `R08 T1 Sova 34.4% (11/32)`, `R05 T1 Chamber 46.9% (15/32)`。
  - **Lotus** (`alive=888, det=653 [73.5%], any=858 [96.6%]`):
    - 低 `det` エージェント: `Neon 48.2%` (`40/83`, drop=43), `Fade 65.4%` (`123/188`, drop=65), `Omen 66.7%` (`110/165`, drop=55)。
    - ワーストケース: `R05 T1 Omen 28.0% (7/25)`, `R14 T1 Neon 37.5% (12/32)`, `R05 T1 Neon 43.8% (14/32)`, `R14 T2 Fade 46.9% (15/32)`。
  - **共通要因 (`diag_reasons.py`)**:
    1. `neg` (`yoru_tether`) 却下が `Omen` に集中（Split `48/55` 件、Lotus `14/15` 件、Haven `5/8` 件）。
    2. `thr` (`< 0.61`) と `flat` が全マップで支配的（Haven `thr=1305, flat=1165`、Lotus `thr=1252, flat=1456`、Split `thr=2396, flat=2093`）。

## パラメータスクリーニング結果（第3回・10条件）

- **実行スクリプト・記録**: `C:\Users\Aokki\det_work\exp_params_fast.py`, `exp_params_add.py` / `C:\Users\Aokki\det_work\exp_results.jsonl`, `C:\Users\Aokki\det_work\exp_fp_metrics.jsonl`
- **評価条件**: 対象 3 ユニットの部分範囲（Haven R14 / Lotus R5, R8 / Split R15、計 4 ラウンド・128 フレーム、`alive=1198`）、`--temporal` なし再生成（1 周目のみ）で測定。
  - **範囲の限界**: サンプルが狭く（4 ラウンド・`--temporal` なし）、`thr=0.58` と `thr=0.56` の差（`excess 4 vs 6` 等）は件数が小さく有意差とは言いにくい。本番設定としての採用根拠の中心は、後述の 25 ラウンド本番条件（`--temporal` あり）での前後比較にある。
  - **誤検出代理指標の限界**: `excess` / `over_fr` / `dup_ta` / `dup_a` は候補数・重複数の代理指標であり、「Yoru のデコイ・テザー・設置物そのものを選手として誤採用していないか」を直接見てはいない。`dup_ta=0` のみを根拠とせず、Yoru 在籍マップでの実誤採用確認が別途必要である。

| 条件 (`agent_match` 上書き) | `det` | `any` | `whole` | `Neon` (`det`/`any`/147) | `Omen` (`det`/`any`/187) | 誤検出代理 (`found/fr`, `excess`, `over_fr`, `dup_ta`, `dup_a`) | 所要時間 |
|---|---:|---:|---:|---:|---:|---|---:|
| `baseline(no_temp)` | 764 (63.8%) | 1107 (92.4%) | 32 | 42 / 112 | 95 / 148 | `6.57`, `2`, `2`, `0`, `172` | 184.8s |
| `thr=0.58` | 818 (68.3%) | 1130 (94.3%) | 0 | 53 / 113 | 99 / 169 | `7.17`, `4`, `3`, `0`, `208` | 176.7s |
| `thr=0.56` | 821 (68.5%) | 1130 (94.3%) | 0 | 55 / 113 | 100 / 169 | `7.31`, `6`, `4`, `0`, `217` | 174.9s |
| `cand_nms=0.55` | 763 (63.7%) | 1120 (93.5%) | 32 | 42 / 113 | 94 / 150 | （記録なし） | 182.1s |
| `gray_floor=0.52,ring=0.25,m=0.10` | 777 (64.9%) | 1107 (92.4%) | 32 | 42 / 112 | 95 / 148 | （記録なし） | 178.4s |
| **`thr=0.58,cand_nms=0.55` (採用)** | **818 (68.3%)** | **1150 (96.0%)** | **0** | **55 / 116** | **98 / 171** | `7.13`, `4`, `3`, `0`, `207` | 177.6s |
| `neg_diff=0.10` | 756 (63.1%) | 1105 (92.2%) | 32 | 42 / 112 | 95 / 148 | `6.48`, `2`, `2`, `0`, `166` | 184.4s |
| `neg_diff=0.05` | 739 (61.7%) | 1081 (90.2%) | 64 | 42 / 112 | 94 / 148 | `6.36`, `1`, `1`, `0`, `163` | 180.0s |
| `thr=0.58,cand_nms=0.55,neg=0.10` | 802 (66.9%) | 1124 (93.8%) | 32 | 55 / 116 | 95 / 150 | `6.96`, `3`, `2`, `0`, `194` | 182.8s |
| `neg_diff=None` | 767 (64.0%) | 1139 (95.1%) | 0 | 42 / 112 | 97 / 180 | `6.73`, `3`, `3`, `0`, `186` | 176.2s |

- **選定理由**: `thr=0.58, cand_nms=0.55` は `any 96.0%` と最高かつ `whole=0` を達成し、`thr=0.56` より過剰検出代理指標（`excess=4 vs 6`, `over_fr=3 vs 4`, `dup_a=207 vs 217`）が穏やかで `dup_ta=0` を維持したため採用。ただし `dup_a` は baseline 比で `172→207`（約 +20%）増えており、重複候補増加のリスクとして記録する。また `cand_nms=0.55` 単独では `any 93.5% (+1.1pt)` に留まり `thr=0.58` との併用で効くため、**`thr` と `cand_nms` は併用前提とし、片方だけ戻す運用は行わない**。
- **`neg_diff` の挙動と向き**: `filter_neg`（`vreplay/agents.py` `drop_negative` L868）は `best_neg >= score + neg_diff` で却下するため、**`neg_diff` を下げるほど却下が増え、`neg_diff` を上げる／`None` にすると却下が減る**。実測でも `neg_diff=0.10 / 0.05`（しきい値引き下げによる却下増）は悪化し、`neg_diff=None`（却下なし）では Omen が `any 148→180/187`（`det 95→97/187`）へ回復した。一方、Neon には効かず全体 `det` も `764→767` とほぼ動かなかったため、本タスクでは `neg_diff` は変更せず次期課題へ分離した。

## 完了レポート

### 1. 実装内容（コミット `adbba49`）

- `config/default.yaml` の `tactics.agent_match` 2 パラメータを最小変更（**併用前提**：片方だけ戻す運用はしない）:
  - `thr`: `0.62` → `0.58`（Neon 等の `thr` 落ち救済。なお `0.62` は `recall4`（2026-11-14）で `face_inner 0.38`・`self_norm` 導入により点が全体に上がるぶん `0.58→0.62` へ上げていた値であり、`config/default.yaml` 上では該当コメントが本タスクのコメントへ置き換わっているためここに経緯を記録する）
  - `cand_nms`: `0.8` → `0.55`（密集アイコンの候補分離）
- パラメータ変更に伴う既存テスト期待値の変更は不要だった（対象テスト 64 件すべて無修正でパス）。

### 2. 診断 A・B の結論

- **診断 A（Split R15 T2 Omen 再生成再現度）**: 原本（`detections.json.bak_r4`）との差はフレーム抽出時刻ズレ（約 +0.5〜+1s）＋旧版 `AG.match` 以降の仕様変更によるもので、現行コードで Omen が落ちている直接原因は `filter_neg`（`yoru_tether` との `best_neg >= score + neg_diff`、`neg_diff=0.15` による 8/8 件全件却下；`neg_diff` を上げる／`None` にすると却下が減る）。`agent_temporal` の有無やアイコンキャッシュ差ではない。
- **診断 B（Split R15 T2 Neon 検知漏れ & Haven/Lotus 残課題）**: Neon のテンプレート自体は正常（`self_score=0.8987`）。脱落要因は (1) `thr=0.61` 未満の顔スコア却下（`0.54〜0.605`）と (2) 味方密集・リング弱による候補未生成。Haven / Lotus でも `thr`・`flat` 却下と `Omen` への `neg`（`yoru_tether`）集中が支配的。

### 3. 効果検証：前後測定（`--temporal` あり再生成・`tools/track_coverage.py`）

- 基準値確認: `live` データ（`C:\Users\Aokki\trackr1\data`）上の `track_coverage.py` 実行結果が `C:\Users\Aokki\det_work\cov_before.json`（`det 5599/7433 = 75.3%`, `any 7119/7433 = 95.8%`, `whole 32`）と完全一致することを確認。
- 作業用コピー（`C:\Users\Aokki\det_work\data`）上で対象 3 ユニット（Haven / Lotus / Split・12 ラウンド・384 フレーム）を `verify_effect.py` で `--temporal` あり再生成し、25 ラウンド全体を測定（`C:\Users\Aokki\det_work\cov_after.json`）。
- **比較条件の交絡に関する重要な注記**:
  - `r4` の全体値 `det 75.1% / any 95.4% / whole 32` は、**`haven` / `lotus` / `split` の 3 ユニット全てを再生成した状態（旧パラメータ）**で測定された値である（この時点の `whole 32` の正体は、再生成で消えた `split` R15 team2 `Omen`）。
  - その後、青木判断で `split` の測定データだけが原本（`.bak_r4`）へ戻され、現在の `live` 状態（`cov_before.json`：`det 75.3% / any 95.8% / whole 32`、この時点の `whole 32` の正体は `split` R15 攻撃 `Neon`）になった。したがって `75.1% / 95.4%` と `75.3% / 95.8%` の差（`det +0.2pt`, `any +0.4pt`）は、**旧パラメータにおける `split` の再生成版と原本の差**である。
  - 本タスクの変更後値（`cov_after.json`：`det 76.1% / any 96.3% / whole 0`）は **3 ユニット再生成＋新パラメータ**であり、`r4` 値（3 ユニット再生成＋旧パラメータ）との差（`det +1.0pt / any +0.9pt / whole -32`）は「**再生成データ同士でのパラメータ効果の参考値**」と位置づける。
  - ただし `cov_before.json`（`split` は原本）との比較、特に `split` のラウンド単位の差分（対原本）には依然として再生成効果が混ざっており、パラメータ単独の効果とは言えない。**パラメータ単独効果として最も信頼できるのは、同一フレーム同士のスクリーニング（`baseline` `det 764→818`, `any 92.4%→96.0%`）と `haven` / `lotus` の同一フレーム前後比較**である。
  - `haven` / `lotus` は同一フレームの再生成同士の比較であり妥当だが、`haven` の `det +5.0pt` は `haven_R14` 1 ラウンド（`+9.0pt`）に集中している。
  - 「`whole 32→0`」についても、実質 `split_R15 T2:Neon` の `any` が `0→5/32`（`det 0→1/32`）になったに留まるため、Neon 検知の実質的改善は限定的である。
  - 非対象マップ（`ascent` / `summit` / `sunset`）の「変更なし」は再生成を行っていないため当然の結果であり、**パラメータ変更による悪化がないことの証拠にはなっていない**（過剰適合の有無を確認するには本番全マップの再生成比較が必要）。
  - `split_R15` の Omen 後退（`T2:Omen` `any 29→12`, `T1:Omen` `any 17→12`）と全体の `miss_end` 増加（`175→205`）は、主因が再生成側（`neg` 却下と約 +0.5〜+1s のフレーム時刻ズレ）でありパラメータ変更による悪化ではないと考えられるが、「再生成の副作用」と「`thr`/`cand_nms` の影響」を完全に切り分けた測定値は存在しない。

#### 全体（25 ラウンド、`denom=7433`、`new(config)`）

| 状態 | `det` | `any` | `whole` | `start` | `mid` | `end` | `rescued` | `swapped` |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 参考：`r4` 3ユニット再生成・旧パラメータ | 75.1% | 95.4% | 32 | — | — | — | — | — |
| 変更前 (`cov_before.json`・`split` 原本戻し後) | 5599 (75.3%) | 7119 (95.8%) | 32 | 0 | 107 | 175 | 5 | 0 |
| **変更後 (`cov_after.json`・3ユニット再生成＋新パラメータ)** | **5655 (76.1%, 対before +0.8pt / 対r4参考 +1.0pt)** | **7155 (96.3%, 対before +0.5pt / 対r4参考 +0.9pt)** | **0 (-32)** | **0** | **73 (-34)** | **205 (+30)** | **9** | **0** |

#### マップ別（`new(config)`）

| マップ | `denom` | 変更前 `det` / `any` / `whole` | 変更後 `det` / `any` / `whole` | 差分 |
|---|---:|---|---|---|
| `haven`（対象） | 925 | 669 (72.3%) / 893 (96.5%) / 0 | **715 (77.3%) / 897 (97.0%) / 0** | `det +5.0pt`, `any +0.5pt` |
| `lotus`（対象） | 888 | 653 (73.5%) / 858 (96.6%) / 0 | **653 (73.5%) / 884 (99.5%) / 0** | `det ±0.0pt`, `any +2.9pt` |
| `split`（対象） | 1734 | 1212 (69.9%) / 1613 (93.0%) / 32 | **1222 (70.5%) / 1619 (93.4%) / 0** | `det +0.6pt`, `any +0.4pt`, `whole -32` |
| `ascent`（非対象・未再生成） | 1573 | 1290 (82.0%) / 1546 (98.3%) / 0 | 1290 (82.0%) / 1546 (98.3%) / 0 | 変更なし（未再生成のため悪化なしの証拠ではない） |
| `summit`（非対象・未再生成） | 1222 | 909 (74.4%) / 1132 (92.6%) / 0 | 909 (74.4%) / 1132 (92.6%) / 0 | 変更なし（未再生成のため悪化なしの証拠ではない） |
| `sunset`（非対象・未再生成） | 1091 | 866 (79.4%) / 1077 (98.7%) / 0 | 866 (79.4%) / 1077 (98.7%) / 0 | 変更なし（未再生成のため悪化なしの証拠ではない） |

#### 対象ラウンド別（`C:\Users\Aokki\det_work\round_details.json`）

| ラウンド / 選手 | `alive` | 変更前 `det` / `any` / `whole` | 変更後 `det` / `any` / `whole` |
|---|---:|---|---|
| `haven_R14` | 320 | 222 (69.4%) / 306 (95.6%) / 0 | **251 (78.4%) / 316 (98.8%) / 0** |
| `lotus_R5` | 312 | 239 (76.6%) / 312 (100.0%) / 0 | **240 (76.9%) / 312 (100.0%) / 0** |
| `lotus_R8` | 261 | 186 (71.3%) / 260 (99.6%) / 0 | **191 (73.2%) / 260 (99.6%) / 0** |
| `split_R15` | 305 | 169 (55.4%) / 257 (84.3%) / 32 | **171 (56.1%) / 253 (83.0%) / 0** |
| └ `split_R15 T2:Neon` | 32 | 0 (0.0%) / 0 (0.0%) | **1 (3.1%) / 5 (15.6%)**（`whole=32` 解消） |
| └ `split_R15 T2:Omen` | 32 | 3 (9.4%) / 29 (90.6%) | 1 (3.1%) / 12 (37.5%) |
| └ `split_R15 T1:Omen` | 17 | 13 (76.5%) / 17 (100.0%) | 8 (47.1%) / 12 (70.6%) |

### 4. テスト結果と環境確認

- `C:\content`: テスト前後とも存在せず（退避不要）。
- 対象テスト（`tests/test_agents.py`, `tests/test_tactics.py`, `tests/test_track_coverage_r1.py`）: **64 passed**。
- 全テスト（`python -m pytest -q`）: **587 passed, 1 skipped, 5 failed**（失敗は既知の Windows 環境依存 5 件のみ：`test_analyze_video_on_real_hud`, `test_riot_scores_not_mixed_with_seed`, `test_upsert_only_runs_with_workflow_packages_only`, `test_drive_db_is_written_back_atomically`, `test_broken_db_is_moved_aside_and_rebuilt`）。

### 5. 残課題と次の打ち手（`tracking-detector-r2` へ引継ぎ）

1. **`neg` フィルタ（`yoru_tether`）による Omen 誤却下とフレーム時刻ズレ**: `split_R15` の `T2:Omen`（`29/32 -> 12/32`）・`T1:Omen`（`17/17 -> 12/17`）や Lotus/Haven の Omen で `neg`（`yoru_tether`）誤却下が依然残る。`filter_neg`（`drop_negative`）は `best_neg >= score + neg_diff` で却下するため、**`neg_diff` を上げる／`None` にすると却下が減り、下げるほど却下が増える**。スクリーニングで `neg_diff=None` とした場合、Omen は `any 180/187`（`det 97/187`）まで回復したものの全体の `det` は `764→767` とほぼ動かなかった。Omen 回復だけでは `split_R15` は元に戻らず、再生成側のフレーム時刻ズレ（約 +0.5〜+1s）が主因の可能性がある。次期では「Yoru 不在試合での `yoru_tether` 適用スキップ、Omen 候補に対する `neg_diff` 引き上げ／無効化・負テンプレート見直し」と「再生成のフレーム時刻ズレの扱い」を検証する。
2. **Neon 等の候補未生成分（味方密集・リング弱・`flat` 落ち）**: `split_R15 T2:Neon` は `whole=32` を脱したものの `det 1/32, any 5/32` に留まる。味方密集でドットが重なる場面や `min_face_std`（`flat`）・リング弱の場面で候補自体が立たない点に対し、`agent_dots` / `temporal` 2 周目補完や密集時の候補分離ロジック拡張を検討する。また、Neon の `thr` 却下（`0.54〜0.605`）をさらに救う場合の誤検出リスク（Yoru デコイ等）の測り方も併せて整備する。
3. **全体目標（`det 95% / any 99.5%`）へのギャップと全マップ再生成検証**: 現状 `det 76.1% / any 96.3%` であり、特に `split`（`det 70.5% / any 93.4%`）と `summit`（`det 74.4% / any 92.6%`）の `det` 底上げが次期課題。また、本タスクで未再生成の `ascent` / `summit` / `sunset` を含む本番全マップでの再生成比較および `dup_a` 増加（`172→207`）と Yoru 在籍試合でのデコイ誤採用チェックを行う。

### 6. レビュー差し戻し対応（`det_review1.txt`）

- 効果検証の交絡（`cov_before.json` の `split` は原本、`cov_after.json` は再生成であり、全体値・`split` 差分に再生成効果とパラメータ効果が混在する点）を明記し、`r4` 再生成・旧パラメータ値（`det 75.1% / any 95.4% / whole 32`）を併記した。また `split_R15` Omen 後退・`miss_end` 増の切り分け限界、Haven R14 集中、`whole 32→0` の控えめな位置づけ（Neon `any 0→5/32`, `det 1/32`）を追記した。
- `filter_neg`（`best_neg >= score + neg_diff`）の向きを「`neg_diff` を上げる／`None` にすると却下が減る」で統一し、`neg_diff=None` の結果（Omen `any 180/187` 回復・全体 `det 764→767`）とフレーム時刻ズレが主因の可能性を残課題へ追記した。
- スクリーニング範囲の狭さ（採用根拠は 25 ラウンド本番条件）、非対象マップ未再生成の注記、誤検出代理指標の限界と `dup_a` 増加リスク（`172→207`）、`thr`・`cand_nms` 併用前提、`recall4` 時の `thr`（`0.58→0.62`）変更経緯、および `docs/BACKLOG.md` 対象ファイル欄の実態合わせを実施した。

### 7. レビュー差し戻し対応2回目（`det_review2.txt`）

- `r4` 値（`det 75.1% / any 95.4% / whole 32`）の前提事実を整理・訂正した：`r4` 値は `haven` / `lotus` / `split` の 3 ユニット全てを再生成した状態（旧パラメータ、`whole 32` は再生成で消えた `split` R15 team2 `Omen`）での測定値であり、その後に `split` のみ原本（`.bak_r4`）へ戻されたため `cov_before.json`（`det 75.3% / any 95.8% / whole 32`、`whole 32` は `split` R15 攻撃 `Neon`）となったこと、したがって `75.1` と `75.3` の差（`det +0.2pt`, `any +0.4pt`）は旧パラメータにおける `split` の再生成版と原本の差であることを「背景・目的」と「効果検証」に明記した。
- 変更後値（`det 76.1% / any 96.3% / whole 0`、3 ユニット再生成＋新パラメータ）と `r4` 値との差（`det +1.0pt / any +0.9pt / whole -32`）を「再生成データ同士でのパラメータ効果の参考値」と位置づけ、`split` のラウンド単位の差分（対原本）には再生成効果が混ざる点、およびパラメータ単独効果として最も信頼できるのは同一フレーム同士のスクリーニング（`baseline` `det 764→818`, `any 92.4%→96.0%`）と `haven` / `lotus` の同一フレーム前後比較である点を明記した。
- `docs/BACKLOG.md` の `tracking-detector-r1` 成果欄も同じ趣旨に訂正した（コード変更なし）。
