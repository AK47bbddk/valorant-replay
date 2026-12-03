# 検知器改善 r2（neg フィルタの Omen 誤却下対策・Neon 密集救済・全マップ過剰適合確認）

- **タスクID / ブランチ**: `tracking-detector-r2` / `task/tracking-detector-r2`
- **作成日**: 2026-12-03（青木が 2026-12-03 に着手承認）
- **ベース**: `task/tracking-detector-r1` 先端 `203c2dc`
- **Argon 相談**: 不可（Muse 許可なし）
- **起動経路**: Muse（窓口）がタスクスケジューラ /it 経由で agy を起動する試走経路（2026-12-01 決定）

## 背景・目的

- 追跡カバー率の目標は、選手×秒（同定込み）で **単一 `det` 95% / 補完後 `any` 99.5%**（25 ラウンド測定）。
- 現在の live 状態（`C:\Users\Aokki\trackr1\data`、Split は原本・Haven／Lotus は r4 再生成版）: **det 75.3% / any 95.8% / whole 32**（whole の正体は Split R15 攻撃 Neon）。
- r1（`docs/tasks/tracking-detector-r1.md`）で config の `thr 0.62→0.58`、`cand_nms 0.8→0.55` を採用し、対象 3 ユニット再生成同士では det 75.1%→76.1%・any 95.4%→96.3%・whole 32→0。本タスクは r1 が r2 へ分離した 4 点を詰める。

## 前提確認の結果（2026-12-03 窓口確認）

- `vreplay/neg_icons/` の負テンプレートは **`yoru_tether.png` のみ**。neg フィルタ全体が Yoru テザー用である。
- 却下式は `vreplay/agents.py` の `filter_neg`（L858〜、判定は L868）: `best_neg >= score + neg_diff` で却下。`neg_diff` は `config/default.yaml` L151 で現在 **0.15**。**neg_diff を上げると却下されにくくなり、下げると却下が増える**。
- r1 のスクリーニング実績（対象 4 ラウンド・128 フレーム・1 周目のみ・同一フレーム比較）:
  - baseline（thr=0.62 等の旧値）: det 764（63.8%）/ any 1107（92.4%）/ whole 32、found/fr 6.57、excess 2、dup_ta 0、dup_a 172
  - 採用条件（thr=0.58, cand_nms=0.55）: det 818（68.3%）/ any 1150（96.0%）/ whole 0、found/fr 7.13、excess 4、dup_ta 0、dup_a 207
  - `neg_diff=0.10` / `0.05`（**引き下げ**）: det 756 / 739 と悪化（却下増のため。当然の向き）
  - `neg_diff=None`（フィルタ無効）: det 767（ほぼ不動）、Omen any 148→180/187 と回復するが、デコイ誤検出の裏付けが無く r1 では不採用
  - **`neg_diff` の引き上げ（0.20 / 0.25 / 0.30）は未検証**。これが本タスク論点 1(b)。
- neg 却下の分布（r1 診断）: Omen に集中（Split 48/55 件、Lotus 14/15 件、Haven 5/8 件）。
- ユニット別ロスター（`trackr1\data\<map>\report.json` の players、窓口確認）:
  - **Yoru 在籍**: haven（試合 754737、片チーム）、split（試合 754733、両チーム）
  - **Yoru 不在**: ascent（754742）、lotus（754737）、summit（754742）、sunset（754737）
  - つまり Lotus の Omen neg 却下 14/15 件は **Yoru がいない試合**で起きており、論点 1(a) の抑制が直接効く見込み。一方 Split は Yoru 在籍のため 1(a) では解消せず、1(b) と論点 4 が要る。
- 全ユニットの `report.json` に `vod_url` があり、フレーム抽出は r4 の経路（`C:\Users\Aokki\r4_work\process_unit.py`、時刻対応は r4 指示書の記録どおり）が使える。フレーム抽出済みは haven / lotus / split のみ（`r4_work\<map>\frames`）。ascent / summit / sunset は未抽出。
- 測定ハーネスは r1 と同じ構成: 対象ブランチの `vreplay` / `config` を読み、`tools/build_detections.py`・`tools/track_coverage.py`・`tools/track_measure.py` は `C:\Users\Aokki\programing\vr-track-r4` のものを流用する（r1 の `C:\Users\Aokki\det_work\verify_effect.py` が雛形。本ブランチに build_detections.py は存在しない。PR #26 と競合するため本ブランチへの追加はしない）。
- 測定データの live（`C:\Users\Aokki\trackr1\data\`）には**書き戻し禁止**。本タスクの作業コピー・スクリプト・ログは **`C:\Users\Aokki\det2_work\`** 配下に置く（r1 の `det_work` は証拠として触らない）。
- Split の live `detections.json` は原本（SHA256 `71C49451EE92F09C04DA2CD2685488220AFBD76AD32D7B3007AA73075AD48F7A`）。着手時に一致を確認し、変わっていたら止めて報告する。

## やること

進め方は r1 と同じ流儀: **診断 → スクリーニング（同一フレーム・同一範囲） → 採用条件での全体測定**。実装は測定で裏付けられた最小変更のみ（config 値の変更を優先）。全体が悪化する変更は入れない。効果が出ない案は数字つきで不採用記録を残す。

### 1. neg フィルタの Omen 誤却下対策

- **(a) Yoru 不在時の yoru_tether 抑制**: 試合ロスターに Yoru がいないユニットでは neg フィルタ（現状は yoru_tether のみ）を適用しない案を実装・検証する。ロスターの判定材料（report.json の players か、照合対象エージェント集合か）と、実装場所（`agents.py` の `match` / `filter_neg` 周辺か、config の新スイッチか）を決め、理由を本書に記録する。`tactics.py` の変更が必要になったら相談票で止める（本タスクの対象外）。
  - 期待: Lotus（Yoru 不在）の Omen neg 却下 14/15 件の解消。Ascent / Summit / Sunset でも neg 却下があれば同様に効くはずで、件数を数える。
  - 副作用確認: Yoru 不在試合ではテザー自体が存在しないため、誤検出増の経路は「他の設置物・地形を顔と誤る」ケースのみ。その代理指標（found/fr、excess、dup_ta、dup_a）を同条件比較する。
- **(b) neg_diff 引き上げ検証**: 0.20 / 0.25 / 0.30（必要なら None も同条件で再測）をスクリーニングで比較する。対象は Yoru 在籍ユニット（Split / Haven）の Omen 回復と、論点 4 のデコイ指標の両方を見る。1(a) との併用条件も測る（1(a) 採用時、Yoru 不在ユニットでは neg_diff は無関係になる点に注意）。
- **(c) フレーム抽出時刻ズレ（約 +0.5〜1 秒）の扱い**: 原本は旧版 AG.match 製で抽出時刻がずれている（r1 診断 A）。影響範囲を先に数字で示す（再生成同士の比較には混入しない／live 原本との比較と Split 原本基準の数字にだけ効く、の切り分けを再確認）。そのうえで、扱いは原則「比較は再生成同士で統一し、原本混在の数字は参考値と明記する」でよい。ズレ補正（dt オフセット照合等）を実装するのは、補正で数字がどう動くかを測ってから判断し、入れる場合も測定系の話に閉じる（本番コードに時刻補正を入れない）。

### 2. Neon 等の密集・候補未生成の救済

- 代表例: Split R15 攻撃 Neon（r1 採用条件・再生成でも det 1/32、any 5/32）。
- r1 診断 B の残り: 候補未生成フレーム（t=02, 11, 24, 26, 28, 30, 31）では Neon のドットが味方（Fade / Viper / Yoru）と重なるかリングが弱く、全顔テンプレート（full_peak）でも 0.14〜0.58 と低い。`flat`（`min_face_std=12`）却下も全マップで多い。
- まず候補生成がどのモジュール・段で行われるかを特定する（`agents.py` 内か `vreplay/agent_dots.py` か）。**`agent_dots.py` / `temporal.py` は本タスクの対象外ファイル**（BACKLOG の r2 行には候補として挙がっているが、本 dispatch では除外する）。候補生成の本体が対象外にある場合は、その小論点だけ相談票を書いて止め、残りの論点を先に進める。
- `agents.py` 内で完結する案（例: gray 帯の密集時適用条件、`face_search` の候補追加、リング検出の閾値）をスクリーニングで検証し、対象ラウンド（Split R15 Neon）と全体（det / any / 誤検出代理指標）の両方で裏付けられた場合のみ実装する。

### 3. 全マップ再生成での過剰適合確認

- 採用条件（r1 の thr / cand_nms ＋ 本タスクの採用変更）で、**全 6 マップ・25 ラウンド**を作業コピー（`det2_work\data`）上で `--temporal` 再生成し、`tools/track_coverage.py` で測定する。
- あわせて **r1 パラメータのみ（本タスク変更なし）での全マップ再生成値**も測り、本タスク変更の増分を分けて記録する（r1 の 3 ユニット値との接続も示す）。
- ascent / summit / sunset のフレームは `r4_work\process_unit.py` の経路で抽出する（`report.json` の `vod_url` 使用）。VOD が取れないユニットがあれば理由つきで除外し、測定範囲を明記する。
- 非対象マップで悪化が出たら、その変更は不採用に戻すか、マップを問わない形に直して再測する。

### 4. Yoru 在籍試合でのデコイ誤採用の実測

- neg フィルタを弱める変更（1(a) は不在試合のみなので対象外、1(b) 引き上げ／None）を採用する場合は必須。対象は Yoru 在籍ユニット（haven / split）。
- 指標: found/frame と alive の差（excess）、over_fr、dup_ta（同一チーム・同一エージェント重複）、dup_a。r1 スクリーニングと同条件（対象 4 ラウンド・1 周目）で baseline / r1 採用条件 / 本タスク採用条件を並べる。
- 加えて、Yoru のテザーが設置されうるフレームで、テザー位置に選手として誤採用された点が無いかを、再生成 detections と軌跡 GIF（または座標プロット）で目視確認できる範囲で行う。方法と限界（正解ラベルが無い範囲では代理指標止まりであること）を明記する。
- デコイ誤採用が増える条件は採用しない。

## 触ってよいファイル

- `config/default.yaml`
- `vreplay/agents.py`（候補生成・neg フィルタ周辺。変更する場合は理由を本書に明記）
- `tests/` の検知・照合関連テスト
- `docs/tasks/tracking-detector-r2.md`（本書。診断・測定・完了レポートを追記）
- `docs/BACKLOG.md`（r2 行の更新）
- 測定専用スクリプトとデータはリポジトリ外 `C:\Users\Aokki\det2_work\` に置く（リポジトリに含めない）

対象外: `vreplay/tactics.py`、`vreplay/agent_dots.py`、`vreplay/temporal.py`、`tools/build_detections.py`（本ブランチに無い。流用のみ）、`config/kb/`、`tests/fixtures/`、`valorant-replay-v5` 作業ツリー、live 測定データ（`trackr1\data`）。外が必要になったら止めて、本書末尾に相談票（相談先希望・件名・詰まっていること・試したこと・証拠・聞きたいこと 1〜3 問）を書く。

## テスト

- 対象テスト（`tests/test_agents.py`、`tests/test_tactics.py`、`tests/test_track_coverage_r1.py` 等の検知・照合関連）を実行する。
- 全体 `python -m pytest -q`。失敗は既知の Windows 環境依存 5 件（`e2e_video`, `layout`, `light_import`, `warehouse_drive` ×2）のみであること。
- テスト前後に `C:\content` の有無を確認し、本タスクで生成されていたら `C:\content_det_r2_stray` へ退避して記録する。

## 終わりの条件

- 論点 1〜4 それぞれに結論（採用 / 不採用と数字）がある
- 採用条件での全体測定（全体・マップ別・対象ラウンド個別、測定範囲の明記）があり、変更前（live 基準と r1 パラメータ全マップ再生成基準）と比較できる
- テスト結果が条件を満たす
- 本書に完了レポート（下記の形）を追記し、`docs/BACKLOG.md` の r2 行を更新してコミットする（**push・PR・マージはしない**）

## 作業記録（第 1 回: 2026-12-03）

### 着手確認
- `C:\Users\Aokki\trackr1\data\split\detections.json` の SHA256: `71C49451EE92F09C04DA2CD2685488220AFBD76AD32D7B3007AA73075AD48F7A`（指示書記載値と一致を確認）。

### 論点 1(a) 診断: Yoru 不在ユニットの neg 却下集計（live `detections.json`）
- `ascent`（yoru=[]、160 フレーム）: `unassigned=0`（旧版 `detections.json` のため `unassigned` 未記録、フレーム未抽出）
- `lotus`（yoru=[]、96 フレーム、r4 再生成版）: `unassigned=2932`、うち `neg=15`（`Omen: 14`, `Fade: 1`）
- `summit`（yoru=[]、128 フレーム）: `unassigned=0`（旧版、フレーム未抽出）
- `sunset`（yoru=[]、128 フレーム）: `unassigned=0`（旧版、フレーム未抽出）
- （参考）Yoru 在籍: `haven`（yoru=[2]、96 フレーム、r4 再生成版）`neg=8`（`Omen: 5`, `Chamber: 1`, `Neon: 1`, `Sova: 1`）／`split`（yoru=[1,2]、192 フレーム）live は旧版のため `unassigned=0`（`r4_work/split/detections_new.json` では `neg=55`, うち `Omen=48`）。
- 所見: `ascent / summit / sunset` の neg 件数は論点 3 の VOD フレーム抽出・再生成後に初めて判明する。`lotus` では `neg=15` のうち 14 件が Omen。

### 論点 1(b) スクリーニング: `neg_diff` 引き上げ検証（4 ラウンド・128 フレーム・1 周目のみ・`thr=0.58, cand_nms=0.55`）
- 実行スクリプト: `C:\Users\Aokki\det2_work\exp_neg_diff.py`（出力: `C:\Users\Aokki\det2_work\exp_neg_diff.jsonl`）

| 条件 | det | any | whole | Omen det (any) | found/fr | excess | over_fr | dup_ta | dup_a |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `r1 (neg_diff=0.15)` | 818/1198 (68.3%) | 1150/1198 (96.0%) | 0 | 98/187 (171) | 7.13 | 4 | 3 | 0 | 207 |
| `neg_diff=0.20` | 822/1198 (68.6%) | 1161/1198 (96.9%) | 0 | 98/187 (182) | 7.32 | 4 | 3 | 0 | 220 |
| `neg_diff=0.25` | 822/1198 (68.6%) | 1161/1198 (96.9%) | 0 | 98/187 (182) | 7.43 | 4 | 3 | 0 | 227 |
| `neg_diff=0.30` | 822/1198 (68.6%) | 1161/1198 (96.9%) | 0 | 98/187 (182) | 7.46 | 5 | 4 | 0 | 231 |
| `neg_diff=None` | 822/1198 (68.6%) | 1161/1198 (96.9%) | 0 | 98/187 (182) | 7.46 | 5 | 4 | 0 | 231 |

- ユニット別内訳:
  - `haven`（Yoru 在籍）: `0.15` で `det=240/320, neg=4` → `0.20` 以上で `det=243/320 (+3), any=316/320, neg=0, exc=0, over=0, dup_ta=0`。
  - `lotus`（Yoru 不在）: `0.15` で `det=416/573, neg=16, exc=4, over=3` → `0.20` で `det=417/573 (+1), neg=7, exc=4, over=3` → `0.25` で `neg=2, exc=4, over=3` → `0.30/None` で `neg=0, exc=5 (+1), over=4 (+1)`。
  - `split`（Yoru 在籍）: `0.15` で `det=162/305, any=262/305, Omen=10/49(any=33), neg=22` → `0.20` で `any=273/305 (+11), Omen=10/49(any=44, +11), neg=11, exc=0, over=0` → `0.25` で `neg=2, found/fr=6.31` → `0.30/None` で `neg=0, found/fr=6.38`。
- 所見: `neg_diff=0.20` で `det +4 / any +11`（Split Omen `any 33→44`、Haven `det +3`）の回復をすべて獲得しつつ、`excess=4, over_fr=3, dup_ta=0` を維持。`0.25` 以上ではカバー率の追加改善はなく `found/fr` が増え、`0.30 / None` では `lotus` で `excess` が +1 増える。

### 論点 1(c) フレーム抽出時刻ズレ（約 +0.5〜1 秒）の影響範囲切り分け
- 原本（旧版 `AG.match` 製: live `split` 等）は `r4_work` 抽出フレームと約 +0.5〜+1 秒の時刻ズレがある（r1 診断 A: `bak` の座標は `new` の `dt=+1` 秒フレームと `0.000〜0.014` で一致）。
- 影響範囲の切り分け:
  - **再生成同士の比較**（同一フレーム・同一抽出経路、例: スクリーニング 4 ラウンド・全マップ r1 再生成 vs r2 再生成）には時刻ズレは混入しない。
  - **live 原本との比較**（特に live `split` は原本）および **Split 原本基準の数字**にのみ、時刻ズレ＋旧版 `AG.match` 差が混入する。
- 扱い: 比較は再生成同士で統一し、原本混在の数字（live 基準との差）は参考値として明記する（本番コードへの時刻補正は入れない）。

### 論点 2 準備: 候補生成のモジュール・段の特定
- 現行パイプラインの候補生成は **`vreplay/agents.py` 内**で行われており、`vreplay/agent_dots.py` は `agents.py` から一切参照されていない（対象外ファイルに触れる必要なし）。
- 具体的な段（`vreplay/agents.py` `match()` 内）:
  1. **一次候補生成**: `find_icons()`（L231–254、L442–444 で呼出）。`_ring_response` + `_peaks`（`thr=0.15`, `nms=cand_nms`, `per_color=cand_per_color`）でチーム色の輪を検出。
  2. **顔直接探索（`face_search`）**: L724–766。未検出エージェントを全フレームのテンプレート照合で探索。
  3. **時系列探索（`prior_search`）**: L769–815（`--temporal` 時）。前後フレームの `prior` 周辺を探索。

## 作業記録（第 2 回・第 3 回: 2026-12-03）

### 引き継ぎ確認・1(a) 設計記録・テスト
- 第 2 回は開始直後に interrupted で終了し、`vreplay/agents.py` に 1(a) 実装が残っていた（`git diff` で確認）。
- **1(a) 設計（`vreplay/agents.py` `match()`）**:
  - 引数 `neg_roster_gate: bool = True` を追加。既定を `True` にしたのは、本タスクで `vreplay/tactics.py`（対象外ファイル）を変更せずに本番・`build_detections.py` の両方へ即適用するため、および Yoru 不在試合で Yoru 専用負テンプレート（`yoru_tether`）を適用しないのが本来仕様として自然であるため。（※第 4 回の全マップ再生成結果を受け、最終決定で既定を `False` に変更した。詳細は第 4 回「最終採用の決定と不採用記録」参照）
  - ロスター判定は `match()` に既に渡されている `teams`（`{1: [...], 2: [...]}`）から `{str(a).lower() for t in (1, 2) for a in (teams.get(t) or [])}` を取る方式を採用。`report.json` への直接依存を増やさず `agents.py` 内で完結する。
  - `"yoru"` がロスターに無ければ `yoru_` で始まる負テンプレートのみ `filter_neg` 対象から外し、将来他エージェント用の負テンプレートが増えても影響しないようにしている。
- **テスト結果**:
  - `python -m pytest -x -q tests/test_agents.py tests/test_tactics.py tests/test_track_coverage_r1.py` → **64 passed**（36.38s）。
  - `tests/test_track_fix5.py` に `test_neg_roster_gate_skips_yoru_tether_when_yoru_absent`（Yoru 不在時の `gate=True` 保持 / `gate=False` 却下 / Yoru 在籍時の `gate=True` 却下）を追加し、`python -m pytest -x -q tests/test_track_fix5.py` → **6 passed**（1.16s）。
  - テスト前後の `C:\content` 有無: `False`（生成なし）。

### 論点 1 の 4 条件スクリーニング（対象 4 ラウンド・128 フレーム・1 周目・`thr=0.58, cand_nms=0.55`）
- 実行スクリプト: `C:\Users\Aokki\det2_work\exp_issue1_4cond.py`（出力: `C:\Users\Aokki\det2_work\exp_issue1_4cond.jsonl`）。`vr-detector-r2` の `vreplay/agents.py` を確実に読むよう import 順を固定（`assert AG.__file__` 確認済み）。

| 条件 | det | any | whole | Omen det (any) | found/fr | excess | over_fr | dup_ta | dup_a |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| (i) `r1 (0.15, gate=False)` | 818/1198 (68.3%) | 1150/1198 (96.0%) | 0 | 98/187 (171) | 7.13 | 4 | 3 | 0 | 207 |
| (ii) `gate only (0.15, True)` | 819/1198 (68.4%) | 1150/1198 (96.0%) | 0 | 98/187 (171) | 7.26 | 5 | 4 | 0 | 219 |
| (iii) `0.20 only (0.20, False)` | 822/1198 (68.6%) | 1161/1198 (96.9%) | 0 | 98/187 (182) | 7.32 | 4 | 3 | 0 | 220 |
| (iv) `gate+0.20 (0.20, True)` | 822/1198 (68.6%) | 1161/1198 (96.9%) | 0 | 98/187 (182) | 7.38 | 5 | 4 | 0 | 226 |

- ユニット別内訳:
  - `haven`（Yoru 在籍）: (i)(ii) `det=240/320, neg=4, exc=0` → (iii)(iv) `det=243/320 (+3), any=316/320, neg=0, exc=0, dup_ta=0`。
  - `lotus`（Yoru 不在）: (i) `det=416/573, neg=16, exc=4, over=3, dup_a=97` → (ii) `det=417/573 (+1), neg=0, exc=5 (+1), over=4 (+1), dup_a=109` / (iii) `det=417/573 (+1), neg=7, exc=4, over=3, dup_a=103` / (iv) `det=417/573 (+1), neg=0, exc=5 (+1), over=4 (+1), dup_a=109`。
  - `split`（Yoru 在籍）: (i)(ii) `det=162/305, any=262/305, Omen=10/49(any=33), neg=22` → (iii)(iv) `any=273/305 (+11), Omen=10/49(any=44, +11), neg=11, exc=0, over=0`。
- **暫定採用条件と根拠**:
  - 暫定採用候補は **`(iv) neg_roster_gate=True + neg_diff=0.20`**（次点で `(iii) neg_roster_gate=False + neg_diff=0.20`）。（※第 4 回全マップ測定の結果、最終決定は **`(iii) neg_diff=0.20` のみ（条件 B、`neg_roster_gate=False`）** となった）
  - 根拠: `neg_diff=0.20` により Yoru 在籍試合（Haven `det +3`、Split `Omen any +11`）と Lotus `det +1` の改善をすべて獲得でき、`dup_ta=0` を維持する。`(iv)` は Yoru 不在試合（Lotus）の `neg` 誤却下を完全に 0 にできる一方、Lotus で `excess 4→5 (+1)` が出ている（本来 Yoru テザーではない設置物/地形 1 件を偶然 `yoru_tether` が落としていた）。`ascent / summit / sunset`（いずれも Yoru 不在）の全マップ測定と論点 4（デコイ確認）の結果を見て、`(iv)` と `(iii)` のどちらを最終採用するか決定する（`config/default.yaml` の `neg_diff` 変更は最終決定時に行う）。

### 論点 2 診断: Split R15 攻撃 Neon 候補未生成フレーム（t=02, 11, 24, 26, 28, 30, 31）
- 実行スクリプト: `C:\Users\Aokki\det2_work\diag_neon.py`、`C:\Users\Aokki\det2_work\diag_neon_detail.py`（`--temporal`、Split R15 死亡時刻: Neon `39.7s`）。`t=01` のみ検出（`(0.256, 0.612), score=0.64, overlap=True`）。
- **フレーム別の段別落下理由**:
  - `t=02`: `find_icons` で Yoru `(0.297, 0.622)` 付近に候補 `(0.278, 0.615, ring=0.26)` が生成されているが、重なりにより Neon の顔スコアが `0.47`（`< thr=0.58`）で一次通過せず。`face_search` は背景の平坦点 `(0.188, 0.105)`（`mv=0.59, pt=0.62, std=8.7, ring=0.00`）を拾い `pt/std/ring` で棄却。`prior_search` は `t=01` からの探索窓端で最大となり `PRIOR_OUT_OF_MOVE`。
  - `t=11`: `find_icons` 全候補での Neon 最高点が `0.47`（`< 0.58`）。`face_search` は `(0.922, 0.720)`（`std=0.7, ring=0.00`）で棄却。`prior_search` は前後フレームに Neon が無く `NO_PRIOR`。
  - `t=24`: `find_icons` で Fade `(0.287, 0.684)` 隣に候補 `(0.316, 0.681, ring=0.20)` が生成されているが Neon 点 `0.49`（`< 0.58`）。`face_search` は `(0.050, 0.569)`（`std=0.5, ring=0.00`）で棄却。`prior_search` は `NO_PRIOR`。
  - `t=26`: `find_icons` で Fade `(0.338, 0.658, ring=0.45)` と完全重複し、Fade `0.67` に対し Neon `0.55`（`< 0.58`）で Fade に取られる。`face_search` は `(0.275, 0.066)`（`std=2.0, ring=0.07`）で棄却。`prior_search` は `NO_PRIOR`。
  - `t=28`: `find_icons` で候補 `(0.347, 0.641, ring=0.40)` が生成されているが Neon 点 `0.52`（`< 0.58`）。`face_search` は `(0.700, 0.138)`（`std=0.8, ring=0.00`）で棄却。`prior_search` は `NO_PRIOR`。
  - `t=30`: `find_icons` で候補 `(0.353, 0.635, ring=0.42)` が生成されているが Neon 点 `0.49`（`< 0.58`）。`face_search` は `(0.119, 0.026)`（`std=1.0, ring=0.00`）で棄却。`prior_search` は `NO_PRIOR`。
  - `t=31`: `find_icons` 全候補での Neon 最高点が `0.40`。`face_search` は `(0.575, 0.332)`（`std=2.0, ring=0.00`）で棄却。`prior_search` は `NO_PRIOR`。
- **救済案のスクリーニングと不採用記録**（`C:\Users\Aokki\det2_work\exp_neon_split15.py`、Split R15・1 周目・`neg_diff=0.20`）:
  - 基準（`gray_ring=0.50, gray_margin=0.15, gray_face_std=18`）: Split R15 全体 `det=162/305, any=273/305` | **Neon `1/32 (any=5)`** | `found/fr=6.03, exc=0, over=0, dup_ta=0, dup_a=59`。
  - 案 A（`gray_ring=0.25, gray_margin=0.15`）: `det=162/305, any=273/305` | **Neon `1/32 (any=5)`** | `found/fr=6.03, dup_a=59`（効果なし → **不採用**）。
  - 案 B（`gray_ring=0.25, gray_margin=0.06`）: `det=160/305 (-2), any=273/305` | **Neon `1/32 (any=5)`** | `found/fr=6.31, dup_a=64 (+5)`（悪化 → **不採用**）。
  - 案 C（`gray_ring=0.20, gray_margin=0.06, gray_face_std=12`）: `det=160/305 (-2), any=273/305` | **Neon `1/32 (any=5)`** | `found/fr=6.38, dup_a=65 (+6)`（悪化 → **不採用**）。
  - 所見: 重なりにより顔スコア自体が `0.40〜0.55` に低下しているうえ、`face_search` が背景の平坦点へ吸われ、`prior_search` も連続未検出で `NO_PRIOR` になる構造のため、閾値緩和では救済できず偽陽性だけが増える（r1 時点で `whole=0` までは解消済み）。

### 論点 3 準備: `ascent / summit / sunset` の VOD フレーム抽出
- 実行スクリプト: `C:\Users\Aokki\det2_work\extract_vod_frames.py`（`r4_work\process_unit.py` と同一の `yt-dlp` + `crop` + `cv2.resize` 経路）。
- 抽出結果（すべて成功、欠損なし）:
  - `ascent`（5 ラウンド: R02, 05, 08, 14, 19）: **160 フレーム** → `C:\Users\Aokki\det2_work\vod\ascent\frames`
  - `summit`（4 ラウンド: R02, 05, 08, 14）: **128 フレーム** → `C:\Users\Aokki\det2_work\vod\summit\frames`
  - `sunset`（4 ラウンド: R01, 04, 07, 12）: **128 フレーム** → `C:\Users\Aokki\det2_work\vod\sunset\frames`

## 作業記録（第 4 回・最終: 2026-12-03）

### 論点 3: 全 6 マップ・25 ラウンド `--temporal` 再生成・測定
- 実行スクリプト: `C:\Users\Aokki\det2_work\run_full_6maps_par.py`（`tools/build_detections.py` `force_temporal=True` 経路、全 6 マップ・25 ラウンド・800 フレーム・`denom=7433` 選手×秒、12 並列、所要 718.5s）。フレームは `haven / lotus / split` が `r4_work`、`ascent / summit / sunset` が `det2_work\vod`。
- 比較対象: live 基準値（`trackr1\data` 実測 `det 5599/7433 (75.3%) / any 7119/7433 (95.8%) / whole 32`、※原本混在・時刻ズレありの参考値）、および同一フレーム `--temporal` 再生成 3 条件 `(A) r1 (neg_diff=0.15, gate=False)` / `(B) neg_diff=0.20 のみ (gate=False)` / `(C) gate=True + neg_diff=0.20`。

#### 全体比較（6 マップ・25 ラウンド・`denom=7433`）

| 条件 | det | any | whole | found/fr | excess | over_fr | dup_ta | dup_a | neg 却下 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| live 基準（参考・原本混在） | 5599/7433 (75.3%) | 7119/7433 (95.8%) | 32 | — | — | — | — | — | — |
| (A) `r1` (`0.15, gate=False`) | 5704/7433 (76.7%) | 7236/7433 (97.3%) | 0 | 7.58 | 4 | 4 | 0 | 1396 | 182 |
| (B) `0.20 only` (`0.20, gate=False`) | **5728/7433 (77.1%)** | **7254/7433 (97.6%)** | **0** | 7.69 | 4 | 4 | 0 | 1454 | 84 |
| (C) `gate+0.20` (`0.20, gate=True`) | 5735/7433 (77.2%) | 7242/7433 (97.4%) | 0 | 7.72 | 4 | 4 | 0 | 1473 | 52 |

#### マップ別比較

| マップ（R 数 / denom） | live 参考 (det / any / whole) | (A) r1 | (B) 0.20 only | (C) gate+0.20 |
|---|---|---|---|---|
| `ascent`（5R / 1573, Yoru 不在） | 1290 (82.0%) / 1546 (98.3%) / 0 | 1307 (83.1%) / 1567 (99.6%) | 1308 (83.2%) / 1567 (99.6%) | 1313 (83.5%) / **1555 (98.9%, -12)** |
| `haven`（3R / 925, Yoru 在籍） | 669 (72.3%) / 893 (96.5%) / 0 | 715 (77.3%) / 897 (97.0%) | 721 (77.9%) / 899 (97.2%) | 721 (77.9%) / 899 (97.2%) |
| `lotus`（3R / 888, Yoru 不在） | 653 (73.5%) / 858 (96.6%) / 0 | 653 (73.5%) / 884 (99.5%) | 660 (74.3%) / 884 (99.5%) | 660 (74.3%) / 884 (99.5%) |
| `split`（6R / 1734, Yoru 在籍） | 1212 (69.9%) / 1613 (93.0%) / 32 | 1222 (70.5%) / 1619 (93.4%) | 1232 (71.0%) / 1635 (94.3%) | 1232 (71.0%) / 1635 (94.3%) |
| `summit`（4R / 1222, Yoru 不在） | 909 (74.4%) / 1132 (92.6%) / 0 | 939 (76.8%) / 1188 (97.2%) | 939 (76.8%) / 1188 (97.2%) | 940 (76.9%) / 1188 (97.2%) |
| `sunset`（4R / 1091, Yoru 不在） | 866 (79.4%) / 1077 (98.7%) / 0 | 868 (79.6%) / 1081 (99.1%) | 868 (79.6%) / 1081 (99.1%) | 869 (79.7%) / 1081 (99.1%) |

#### 対象ラウンド・エージェント個別（`--temporal` 再生成・`det/any(denom)`）
- Split R15 攻撃 Neon（`t2`）: `(A) 1/5(32)` → `(B) 1/5(32)` → `(C) 1/5(32)`（変化なし、`whole=0` は維持）
- Split R15 攻撃 Omen（`t2`）: `(A) 1/12(32)` → `(B) 6/32(32)`（`det +5, any +20`）→ `(C) 6/32(32)`
- Lotus Omen（全 3R・6 ユニット合計）: `(A) 108/165(165)` → `(B) 113/165(165)`（`R14 t1 Omen` が `15/27→20/27`）→ `(C) 113/165(165)`
- Haven R14 攻撃 Omen（`t1`）: `(A) 23/32(32)` → `(B) 23/32(32)` → `(C) 23/32(32)`（`R05 t1 Omen` は `20/29→21/31`）
- Ascent R14 攻撃 Omen（`t2`）: `(A) 1/30(32)` → `(B) 2/30(32)` → `(C) 3/18(32)`（**`any -12` 悪化**。`(C)` で `t=8.0 (0.794, 0.635)` の誤検出が通過し、補完区間が分断された）

### 論点 4: Yoru 在籍試合（`haven` / `split`）でのデコイ誤採用の実測
- 実行スクリプト: `C:\Users\Aokki\det2_work\analyze_decoy.py`、`C:\Users\Aokki\det2_work\inspect_tether_spots.py`。
- 全ラウンド `--temporal` 再生成（`haven`: 3R・96 フレーム、`split`: 6R・192 フレーム）での比較（Yoru 在籍のため `(B)` と `(C)` は同一結果）:

| マップ | 条件 | found/fr | excess | over_fr | dup_ta | dup_a | neg 却下 |
|---|---|---:|---:|---:|---:|---:|---:|
| `haven`（96f） | (A) `0.15` | 8.01 (769/96) | 1 | 1 | 0 | 166 | 16 |
| `haven`（96f） | (B)/(C) `0.20` | 8.10 (778/96) | 1 (+0) | 1 (+0) | 0 (+0) | 169 (+3) | 7 |
| `split`（192f） | (A) `0.15` | 6.95 (1334/192) | 1 | 1 | 0 | 399 | 89 |
| `split`（192f） | (B)/(C) `0.20` | 7.15 (1373/192) | 1 (+0) | 1 (+0) | 0 (+0) | 425 (+26) | 45 |

- 新規採用検出の座標・軌跡・Yoru 近接確認:
  - `(A)→(B)` で増えた検出は `haven` 9 件（うち軌跡連続 `<=0.12/s` が 6 件、跳躍 `>0.12/s` が 3 件）、`split` 39 件（軌跡連続 17 件、跳躍 19 件、前後 ±2s 孤立 3 件）。
  - 跳躍・孤立点のうち Yoru が `t-10..t` で `d<0.20` に存在したのは 2 件のみ:
    1. `haven R05 t=22` `t1 Omen (0.606, 0.888)`（近接 Yoru は相手チーム `t2` であり、`rim="cool"` の自チーム色と一致しないため相手テザー誤認ではない）。
    2. `split R15 t=13` `t2 Omen (0.203, 0.562)`（`t=6 (0.241, 0.595)`・`t=8 (0.256, 0.599)` と連続しており Omen 本人の位置）。
  - `split R06 t1 Omen` 等では背景・地形由来の単発誤検出が一部混入（`split R06 t1 Omen` が `3/24→2/16`）する一方、Yoru テザー誤採用を示す指標増（`excess`, `over_fr`, `dup_ta` の悪化）やテザー設置跡での誤採用は確認されず、Split 全体では `det +10, any +16` と大きく改善した。
- **方法と限界**: 本データにはフレーム単位の選手正解座標および Yoru テザー設置時刻・座標の正解ラベルが存在しないため、代理指標（`found/fr`, `excess`, `over_fr`, `dup_ta`, `dup_a`）と再生成 `detections.json` 座標の前後フレーム連続性・Yoru 軌跡近接による確認が限界である。

### 最終採用の決定と不採用記録
1. **論点 1(b) `neg_diff=0.20` を採用（`config/default.yaml` 更新）**: `(A)→(B)` で全 6 マップ合計 `det 76.7%→77.1% (+24)`・`any 97.3%→97.6% (+18)`・`whole=0`、全 6 マップ個別でも悪化ゼロ（`excess=4, over_fr=4, dup_ta=0` 不変）。Split R15 Omen `any 12→32` 回復。
2. **論点 1(a) `neg_roster_gate=True` 既定化は不採用（`vreplay/agents.py` 既定を `False` に設定）**: `(C)` は `(B)` に対し `det +7` 一方、`ascent`（Yoru 不在）で `any 1567→1555 (-12)` と悪化（`ascent R14 t2 Omen` で `t=8.0 (0.794, 0.635)` の誤検出が通過し `any 30→18`）。`yoru_tether` テンプレートが非 Yoru 試合の地形/設置物誤検出も副次的に抑えていたため、既定オンは不採用とし `neg_roster_gate: bool = False`（必要時のみ引数指定可、`config` 化不要）とした。
3. **論点 1(c) 時刻ズレ**: 本番コードへの時刻補正は入れず、再生成同士で比較し、live 原本混在値は参考値として扱う方針を採用。
4. **論点 2 Neon 密集救済（gray 系緩和）は不採用**: 第 3 回診断・スクリーニングの通り、候補は生成されるが重なりで顔スコアが `0.40〜0.55 (< 0.58)` に落ち `face_search` / `prior_search` でも拾えない構造のため、`gray` 系緩和では `Neon 1/32 (any 5)` 不変のまま `det 162→160, dup_a 59→65` と悪化し不採用（r1 で `whole=0` までは解消済み）。

## 完了レポートの形（本書末尾に追記）

判定（レビュー）／ブランチとコミット／4 点それぞれの結論（採用・不採用と数字）／変えたファイルごとの 1 行／前後測定（全体・マップ別・対象ラウンド個別、測定範囲の明記）／終わりの条件ごとの OK・NG・不明／テスト結果／周回数 n/3／使ったモデルと回数／範囲外変更の有無／秘密情報に触れていないこと／青木に決めてほしいこと。

---

## 完了レポート（2026-12-03）

- **判定（レビュー）**: （未記入・窓口レビュー待ち）
- **ブランチとコミット**: `task/tracking-detector-r2`（ベース `task/tracking-detector-r1` 先端 `203c2dc` からの差分を本レポート追記後にコミット）
- **4 点それぞれの結論**:
  1. **論点 1(a) Yoru 不在時の `yoru_tether` 抑制**: **不採用（既定 `False`）**。`vreplay/agents.py` `match()` に `neg_roster_gate: bool = False` を追加したが、全マップ再生成で `gate=True` 時に `ascent`（Yoru 不在）で `any` が `1567→1555 (-12)` 悪化（`ascent R14 t2 Omen` が `any 30→18`）したため既定オンを不採用とした。
  2. **論点 1(b) `neg_diff` 引き上げ**: **採用（`0.15 → 0.20`）**。全 6 マップ 25 ラウンド `--temporal` 再生成で `det 5704/7433 (76.7%) → 5728/7433 (77.1%, +24)`、`any 7236/7433 (97.3%) → 7254/7433 (97.6%, +18)`、`whole=0`、全 6 マップ個別でも悪化ゼロ（`excess=4, over_fr=4, dup_ta=0` 不変）。Split R15 Omen `any 12→32` 回復。
  3. **論点 1(c) フレーム抽出時刻ズレ（約 +0.5〜1 秒）の扱い**: **本番コードへの時刻補正は不採用**。再生成同士の比較には混入せず live 原本混在比較にのみ混入するため、比較は再生成同士で統一し live 基準比は参考値として扱う。
  4. **論点 2 Neon 等の密集・候補未生成の救済**: **不採用**。Split R15 Neon 診断で候補は生成されるが重なりにより顔スコアが `0.40〜0.55 (< 0.58)` へ低下し `face_search` / `prior_search` でも拾えない構造と判明。`gray` 系緩和スクリーニング（案 A/B/C）でも Neon `1/32 (any 5)` 不変のまま `det 162→160, dup_a 59→65` と悪化し不採用（`whole=0` は r1 時点で解消済み）。
  - **（関連）論点 4 Yoru 在籍試合でのデコイ誤採用実測**: `haven`（96f）/ `split`（192f）全ラウンド `--temporal` 再生成で `excess`（1→1）・`over_fr`（1→1）・`dup_ta`（0→0）いずれも悪化なし。増えた検出（`haven` 9 件、`split` 39 件）の座標・軌跡・Yoru 近接確認でも Yoru テザー誤採用は確認されず（正解ラベル無しのため代理指標と座標連続性・近接確認が限界）。
- **変えたファイルごとの 1 行**:
  - `config/default.yaml`: `tactics.agent_match.neg_diff` を `0.15` から `0.20` へ更新。
  - `vreplay/agents.py`: `match()` に `neg_roster_gate: bool = False` 引数を追加（既定 `False`、必要時のみ `yoru_*` 負テンプレートをロスター有無でスキップ可能に）。
  - `tests/test_track_fix5.py`: `test_neg_roster_gate_skips_yoru_tether_when_yoru_absent` を追加（`neg_roster_gate` の `True`/`False` および Yoru 在籍/不在の単体検証）。
  - `docs/BACKLOG.md`: `tracking-detector-r2` 行を `DONE` へ更新し測定結果を記録。
  - `docs/tasks/tracking-detector-r2.md`: 第 1〜4 回の診断・スクリーニング・全マップ測定・最終決定・完了レポートを追記。
- **前後測定（測定範囲: 全 6 マップ・25 ラウンド・800 フレーム・`denom=7433` 選手×秒、`--temporal` 再生成；`haven/lotus/split` は `r4_work` フレーム、`ascent/summit/sunset` は `det2_work\vod` フレーム）**:
  - **全体**:
    - live 基準（参考・原本混在）: `det 5599/7433 (75.3%) / any 7119/7433 (95.8%) / whole 32`
    - r1 基準（`0.15, gate=False` 再生成）: `det 5704/7433 (76.7%) / any 7236/7433 (97.3%) / whole 0`（`found/fr=7.58, excess=4, over_fr=4, dup_ta=0, dup_a=1396, neg=182`）
    - r2 採用（`0.20, gate=False` 再生成）: **`det 5728/7433 (77.1%, +24) / any 7254/7433 (97.6%, +18) / whole 0`**（`found/fr=7.69, excess=4, over_fr=4, dup_ta=0, dup_a=1454, neg=84`）
  - **マップ別（r1 再生成 → r2 採用再生成、括弧内は対 live 参考値）**:
    - `ascent`（5R / 1573）: `1307 (83.1%) / 1567 (99.6%)` → `1308 (83.2%) / 1567 (99.6%)`（live: `1290 / 1546`）
    - `haven`（3R / 925）: `715 (77.3%) / 897 (97.0%)` → `721 (77.9%) / 899 (97.2%)`（live: `669 / 893`）
    - `lotus`（3R / 888）: `653 (73.5%) / 884 (99.5%)` → `660 (74.3%) / 884 (99.5%)`（live: `653 / 858`）
    - `split`（6R / 1734）: `1222 (70.5%) / 1619 (93.4%)` → `1232 (71.0%) / 1635 (94.3%)`（live: `1212 / 1613 / whole 32`）
    - `summit`（4R / 1222）: `939 (76.8%) / 1188 (97.2%)` → `939 (76.8%) / 1188 (97.2%)`（live: `909 / 1132`）
    - `sunset`（4R / 1091）: `868 (79.6%) / 1081 (99.1%)` → `868 (79.6%) / 1081 (99.1%)`（live: `866 / 1077`）
  - **対象ラウンド・エージェント個別（r1 再生成 → r2 採用再生成）**:
    - Split R15 攻撃 Neon（`t2`）: `1/5(32)` → `1/5(32)`（変化なし、`whole=0` 維持）
    - Split R15 攻撃 Omen（`t2`）: `1/12(32)` → `6/32(32)`（`det +5, any +20`）
    - Lotus Omen（全 3R・6 ユニット）: `108/165(165)` → `113/165(165)`（`R14 t1 Omen` が `15/27→20/27`）
    - Haven R14 攻撃 Omen（`t1`）: `23/32(32)` → `23/32(32)`（`R05 t1 Omen` が `20/29→21/31`）
    - Ascent R14 攻撃 Omen（`t2`）: `1/30(32)` → `2/30(32)`（`gate=True` 案では `3/18(32)` へ悪化したため不採用）
- **終わりの条件ごとの OK・NG・不明**:
  - 論点 1〜4 それぞれに結論（採用 / 不採用と数字）がある: **OK**
  - 採用条件での全体測定があり、変更前（live 基準と r1 パラメータ全マップ再生成基準）と比較できる: **OK**
  - テスト結果が条件を満たす: **OK**
  - 本書に完了レポートを追記し、`docs/BACKLOG.md` の r2 行を更新してコミットする（push・PR・マージはしない）: **OK**
- **テスト結果**:
  - 関連テスト（`python -m pytest -q tests/test_track_fix5.py tests/test_agents.py tests/test_tactics.py tests/test_track_coverage_r1.py`）: **70 passed**（36.84s）
  - 全体テスト（`python -m pytest -q`）: **588 passed, 1 skipped, 5 failed**（383.81s）。失敗 5 件は既知の Windows 環境依存のみ（`test_e2e_video.py::test_analyze_video_on_real_hud`, `test_layout.py::test_riot_scores_not_mixed_with_seed`, `test_light_import.py::test_upsert_only_runs_with_workflow_packages_only`, `test_warehouse_drive.py::test_drive_db_is_written_back_atomically`, `test_warehouse_drive.py::test_broken_db_is_moved_aside_and_rebuilt`）。
  - テスト前後 `C:\content` 有無: 前 `False` / 後 `False`（生成なし、退避不要）。
  - live 測定データ保全確認: `C:\Users\Aokki\trackr1\data\split\detections.json` SHA256 = `71C49451EE92F09C04DA2CD2685488220AFBD76AD32D7B3007AA73075AD48F7A`（無変更一致）。
- **周回数**: `__/3`（※窓口レビュー記入用に空欄）
- **使ったモデルと回数**: Agy Gemini 4 Hydrogen（複数回: 第 1〜5 回）
- **範囲外変更の有無**: **なし**（変更は `config/default.yaml`, `vreplay/agents.py`, `tests/test_track_fix5.py`, `docs/BACKLOG.md`, `docs/tasks/tracking-detector-r2.md` のみ。`vreplay/tactics.py`, `vreplay/agent_dots.py`, `vreplay/temporal.py`, `config/kb/`, `tests/fixtures/`, `trackr1\data` は未変更）。
- **秘密情報に触れていないこと**: **確認済み**（`NOTION_TOKEN`、cookies、各種 API キー、`VREPLAY_NOTIFY_URL`、`DISCORD_BOT_TOKEN` の読み取り・書き込み・コミットなし）。
- **青木に決めてほしいこと**:
  1. `neg_diff 0.15 → 0.20` 採用（全 6 マップ `det 76.7%→77.1% / any 97.3%→97.6%`、`neg_roster_gate` 既定 `False`、Neon 密集 `gray` 緩和不採用）の承認および本ブランチのレビュー・マージ可否。
  2. 目標 `det 95% / any 99.5%` に対して現在 `det 77.1% / any 97.6%`（主要ボトルネックは密集・重なり時の顔スコア低下および未検出連続時の `prior_search` `NO_PRIOR`）であり、次段で `temporal` / `agent_dots`（例: 複数候補割り当て・重なり分離や時系列トラック補間）を対象にした r3 タスクを起票するかの判断。
