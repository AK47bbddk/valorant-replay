# タスク指示書：追跡カバー率の改善 r3（測定側の2周目照合）

- **タスクID / ブランチ**: `tracking-coverage-r3` / `task/tracking-coverage-r3`
- **作成日**: 2026-12-02
- **ベース**: `main` (`7f98388`)
- **担当モデル**: 実装 Gemini 4 Hydrogen ／ レビュー Sonnet（別モデル）
- **Argon 相談**: 不可

## 背景・目的

- 追跡カバー率の目標は、選手×秒（同定込み）で **単一フレーム（`det`）95% / 補完後（`any`）99.5%**。
- PR #23（`tracking-coverage-r1`）で `vreplay/track.py` に同定の救済・所属固定・開始側の後方補完を入れ、25ラウンド（生検知が保存されている分、分母 7,433 選手×秒）で **単一 69.3% / 補完後 92.6%**、丸ごと欠けは **115 選手×秒** まで減った。
- 後続の `tracking-coverage-r2`（ブランチ `task/tracking-coverage-r2`、未マージ。記録は worktree `vr-track-r2` の `docs/tasks/tracking-coverage-r2.md`）の診断で、115 選手×秒の正体は次の 4 件だけと特定された。

| # | マップ / ラウンド | 選手 | 秒 | 発生段 |
|---|---|---|---:|---|
| 1 | Split R15 | 攻撃 Neon | 32 | (a) 純粋な検知漏れ（本番保存軌跡でも 0 点） |
| 2 | Lotus R5 | 攻撃 Neon | 32 のうち欠け分 | (a)+(b) 複合（一部の点が他エージェント名義へ誤割当て、残りは候補点なし） |
| 3 | Lotus R8 | 攻撃 Neon | 19 | (a)+(b) 複合（同上） |
| 4 | Haven R14 | 防衛 Yoru | 32 | (b) 前段の誤同定（16/32 フレームで点はあるが T1 Chamber／Sova に誤同定） |

- 重要な留保（r2 の記録）: (b) の損失は `track.py` ではなく、測定用 `detections.json` 生成時の単パス照合の誤同定である。本番経路（`vreplay/tactics.py` の 2 周目 `AG.priors_for` 照合）では 3 件・83 秒分が検知できている。r2 の次タスク候補 1 が本タスクである（再検知不要で最大 83 秒の回収見込み、というのが r2 時点の見立て）。

本タスクの目的は、測定ハーネス側の前段照合を本番相当（2 周目 `priors_for` 照合）に揃え、測定値から測定系由来の欠けを取り除くことである。これにより、残る欠けが検知器そのものの課題として正しく測れるようにする。

## 窓口の事前確認（一次調査。結論ではなく、実装担当が証拠つきで検証すること）

窓口が dispatch 前に一次調査した結果、次の食い違いの疑いがある。実装担当はまずこれを検証し、前提が崩れる場合は「止まる条件」に従うこと。

1. **本番の 2 周目照合の場所**: `vreplay/tactics.py` の `_agent_tracks` 内。1 周目は `one()` がフレームごとに `AG.match(mm, ...)` を実行し、その後ラウンドごとに `AG.priors_for(times, found, li, window=tp['window'], strong=tp['strong'])`（`vreplay/agents.py` の `priors_for`）で prior を作り、prior があるフレームだけ `one(..., prior=...)` で `AG.match` を画像に対して再実行して差し替える。パラメータは `config/default.yaml` の `agent_temporal`（`window: 2.5`, `strong: 0.66`）。`agents.py` には `rematch_with_priors` というヘルパーもある。つまり本番の 2 周目は「保存済みの照合結果」ではなく「ミニマップ画像そのもの」に対して照合をやり直す処理である。
2. **測定側の生成経路が見当たらない**: `tools/track_coverage.py` は `C:\Users\Aokki\trackr1\data\<map>\detections.json` を読むだけである。リポジトリ内を検索しても `detections.json` を**書き出す**コードは無く（読み手は `tools/track_coverage.py` と `tools/track_measure.py` の docstring のみ）、生成は過去の一回限りの処理だった疑いが強い。形式は `{icon_frac, frames: [{round, t, found: [{team, agent, x, y, score}]}]}` で、最終照合結果だけが保存されている。
3. **保存データに 2 周目の材料が無い**: 各マップのフォルダにあるのは `detections.json` / `report.json` / `background.png` だけ。フレーム画像（ミニマップ切り抜き）は保存されていない。r2 の診断どおり未割当て点は `extra=0` で、第 2 候補スコアも保存されていない。さらに、欠けている 4 件の選手は当該ラウンドの `detections.json` 内に自名義の検出が 0 件のため、保存済み結果だけから `priors_for` を作っても prior は空になる（Haven R14 の Yoru は 32 フレーム中 0 件を窓口が確認済み）。
4. **元動画は手元に無い**: デスクトップに該当試合の動画ファイルは無く、`report.json` には `vod_url` があるだけ。フレームを再抽出するには動画の取得と再検知が要り、それは本タスクの範囲外（再検知しない）と青木が決めている。

## やること

### 1. 前提確認（最初に必ず実施し、結果を本指示書に文章で記録する）

- 上記 1〜4 を、ファイル名・行番号・検索コマンドの結果などの証拠つきで検証する。あわせて、生成経路の探索を尽くすこと: リポジトリの git 履歴（`git log --all -S detections.json` 等）、他の worktree（`vr-track-r1` / `vr-track-r2` を含む）、`C:\Users\Aokki\trackr1` フォルダ内のスクリプト類、デスクトップ上の出力フォルダ（`agents_dump` / `match_dump.json` の有無）。
- `detections.json` の生成経路（どのスクリプト・関数が単パス照合をしたか）と、本番 `tactics.py` の 2 周目照合の呼び出し方を特定し、図ではなく文章で本指示書に記録する。

### 2. 実装（前提確認の結果で分岐する）

- **分岐 A（生成経路と 2 周目の材料が実在した場合）**: 測定側の生成経路に、本番と同じ条件（`agent_temporal` の `window` / `strong` と `tp['match']` 相当）で 2 周目 `priors_for` 照合を通す。再検知（動画・画像からの検知のやり直し）はしない。あわせて、将来の診断用に未割当てドットと第 2 候補スコアを、生成物の形式を壊さない形（追加キー等）で保存する。形式変更が下流（`tools/track_coverage.py`、`tools/track_measure.py`）を壊す場合は保存を見送り、理由を本指示書に書く。
- **分岐 B（材料が無く、既存データへの 2 周目適用が不可能な場合）**: 保存済み `found` への後付けの再ラベル付けなど、根拠の無いヒューリスティクスで数字を作らないこと。そのうえで、触ってよいファイルの範囲で本番相当の生成を可能にする道具（例: フレーム画像が将来得られたときに 1 周目＋2 周目照合つきで `detections.json` を生成する `tools/` の生成ツールと、その形式拡張＝未割当てドット・第 2 候補スコアの保存）が実装・テスト可能な形で存在するなら、それを実装する。存在しない、または本番コード（`vreplay/`）の変更が必要になるなら、実装を止めて「質問・ブロッカー / 相談票」に相談票を書き、選択肢（A: VOD から再生成＝再検知が要るため青木の判断、B: 将来のデータ生成用に生成ツールと形式拡張だけ先に作る、C: 測定系の限界として受け入れ、残課題は検知器側タスクへ一本化する）を提示して止まる。

### 3. 測定（分岐 A、または分岐 B で生成物が変わる場合のみ）

- 同じ 25 ラウンドで `tools/track_coverage.py` により前後比較する。全体（単一／補完後。現行は単一 69.3%・補完後 92.6%・丸ごと欠け 115 選手×秒）とマップ別に加え、診断済み 4 件を個別に追う: Lotus R5／R8 の Neon と Haven R14 の Yoru が回収されるか。Split R15 の Neon は純粋な検知漏れなので残るはずであり、残らなければ理由を調べる。
- 回収見込みは最大 83 秒。実測が大きく下回る場合は理由を特定して報告する。
- 回帰確認: 2 周目照合で新たに誤同定が増えていないか（救済された選手以外の軌跡が悪化していないか）を、全体カバー率と件数で確認する。`openings_eval` への影響がある経路なら、そちらも数字で確認する。

## 境界

- 変更は測定・評価側（`tools/track_coverage.py` と detections 生成経路、それらのテスト）に限る。本番コード（`vreplay/track.py`、`vreplay/tactics.py`、`vreplay/agents.py` 等）の変更が必要になったら、そこで止めて相談票を書く（本番の挙動を変える話になるため）。
- 再検知（動画・画像からの検知のやり直し）はしない。
- 秘密情報（トークン・API キー等）を読む・書く・コミットしない。

## 触ってよいファイル

- `docs/tasks/tracking-coverage-r3.md`
- `docs/BACKLOG.md`（自分の `tracking-coverage-r3` 行だけ。r2 の行は main に無いので触らない）
- `tools/track_coverage.py`
- detections 生成経路のファイル（前提確認で特定したもの。特定したら完了レポートに明記する）
- その経路のテストファイル（新規作成可。例: `tests/test_track_coverage_r3.py`）

## 通すテスト

```powershell
python -m pytest -x -q <対象テスト>
python -m pytest -q
```

全体の失敗は既知の Windows 環境依存 5 件（`e2e_video`, `layout`, `light_import`, `warehouse_drive` ×2）のみであること。テストを消したり緩めたりして通さない。

## 完了条件

- [x] 前提確認の結果（生成経路と 2 周目照合の場所、窓口の事前確認 1〜4 の真偽）が証拠つきで本指示書に記録されている
- [ ] 分岐 A の場合: 2 周目照合が測定側に実装され、25 ラウンドの前後比較（全体・マップ別・4 件個別）と回帰確認の数字が記録されている
- [x] 分岐 B の場合: 実装した道具（あれば）の内容とテスト結果、または相談票（前提の食い違いと選択肢）が本指示書に記録されている
- [x] 対象テストおよび全テストが通り、既知の環境依存 5 件以外の失敗が増えない
- [x] 結果が本指示書および `docs/BACKLOG.md` に記録され、コミットされている（push・PR・マージはしない）

## 前提確認の結果（証拠つき検証・分岐 B 判定）

窓口の事前確認 1〜4 を検証した結果、**4 点すべて真**であり、既存 `detections.json` に対する 2 周目 `priors_for` 照合の適用は材料不在により不可能（**分岐 B**）と確定した。

1. **本番の 2 周目照合の場所（真）**:
   - `vreplay/tactics.py` L1532-1539（`_agent_temporal`）が `config/default.yaml` L156-163 の `tactics.agent_temporal`（既定 `enabled: false`, `window: 2.5`, `strong: 0.66`, `bonus: 0.05`, `relax: 0.04`, `max_move: 0.08`, `search: true`）を読み込む。
   - `vreplay/tactics.py` L1842-1965（`_agent_tracks`）では、L1904 で 1 周目として全フレーム `todo` に対し `one(x[1], x[0])`（L1890-1893 で `AG.match(mm, ...)` を `prior` なしで呼び出し）を実行する。続いて `tp is not None` の場合、L1905-1917 でラウンドごとに `AG.priors_for(times, found, li, window=tp["window"], strong=tp["strong"])`（L1914、`vreplay/agents.py` L909-923）で prior を生成し、`redo = [k for k in range(len(todo)) if pri[k]]`（L1915）に対して `one(todo[k][1], todo[k][0], prior=pri[k])`（L1916）でミニマップ画像 `mm` に対して `AG.match` を再実行して `res[k]` を差し替える（`_agent_positions` L1618 は `AG.rematch_with_priors` を使用）。つまり 2 周目は保存済み照合結果の再処理ではなく、ミニマップ画像そのものに対する再照合である。
2. **測定側の生成経路が見当たらない（真）**:
   - `git grep -n "detections.json"` の結果、リポジトリ内の参照は読み手の `tools/track_coverage.py:166` と docstring のみの `tools/track_measure.py:4,6`、および指示書（`tracking-coverage-r1.md`, `tracking-coverage-r3.md`）のみで、書き出しコードは存在しない。
   - `git log --all -S "detections.json" --oneline` でも最古の出現は `97995f9`（`tools/track_measure.py` 追加）であり、生成スクリプトはリポジトリ履歴上一度もコミットされていない。
   - 他 worktree（`vr-track-r1`, `vr-track-r2`）の `git status -s` はクリーンで `*detect*` 検索でも `smoke` 系のみ。`C:\Users\Aokki\trackr1` 内にも生成スクリプトは無い（`inspect1.py` / `inspect2.py` は `barrier_v2_data` の確認用のみ）。形式が最も近いのは `vreplay/tactics.py` L1788-1799 の `_match_dump`（`{"frames": [{"round", "t", "found"}]}`）と `C:\Users\Aokki\track_exp\detections.json`（2026/11/15、`keys: ['icon_frac', 'match_seconds', 'n_frames', 'frames']`）であり、`C:\Users\Aokki\trackr1\data\<map>\detections.json`（`keys: ['icon_frac', 'frames']`、最終照合結果のみ）は過去の一回限りの外部処理で生成されたものである。
3. **保存データに 2 周目の材料が無い（真）**:
   - `C:\Users\Aokki\trackr1\data\<map>\`（6 マップ）には `background.png`, `detections.json`, `report.json` の 3 ファイルのみが存在し、フレーム画像や `agents_dump` / `match_dump.json` は `C:\Users\Aokki\trackr1`・`track_exp`・`barrier_v2_data` のいずれにも存在しない。
   - `detections.json` の `found[0]` のキーは `['team', 'agent', 'x', 'y', 'score']` のみで第 2 候補スコアや未割当て点（`agent` なし）は無い。診断済み 4 件を走査した結果もすべて `own=0, extra=0`（`haven R14 T2 Yoru`: `frames=32, own=0, extra=0`、`lotus R5 T1 Neon`: `frames=32, own=0, extra=0`、`lotus R8 T1 Neon`: `frames=32, own=0, extra=0`、`split R15 T2 Neon`: `frames=32, own=0, extra=0`）であり、保存済み `found` だけから `priors_for` を作っても prior は空になる。
4. **元動画は手元に無い（真）**:
   - `C:\Users\Aokki\trackr1\data\<map>\report.json` には `vod_url`（`https://youtu.be/a0sIMtIto6g?t=4505` 等）があるのみで、該当試合の動画ファイルは `C:\Users\Aokki\trackr1`・`Desktop`・`Videos`・`barrier_v2_data`・`track_exp` のいずれにも存在しない。

## 質問・ブロッカー / 相談票

- **分岐 B 判定と対応**: 既存 `detections.json` に 2 周目照合の材料（フレーム画像・未割当てドット・第 2 候補スコア）が無いため、根拠の無い後付け再ラベル付けは行わず、25 ラウンドカバー率の再測定は実施していない（現行値 `det 69.3% / any 92.6% / whole 115` のまま）。
- **先行実装した道具**: 本番コード（`vreplay/`）を変更せず触ってよい範囲で実装・テスト可能な `tools/build_detections.py`（将来のフレーム画像取得時に `tactics.agent_match` + `tactics.agent_temporal` 相当の 1 周目＋2 周目 `rematch_with_priors` で `detections.json` を生成し、`second_score` と `unassigned` を保存する形式拡張ツール。ただし本番 `vreplay/tactics.py::_agent_tracks` が `AG.match` に渡す HUD 由来の `alive`（`alive_fn`）と開幕位置マスク `team_masks`（`opening_fn`）は入力に無いため未渡し）と `tests/test_track_coverage_r3.py` を実装した。
- **既定設定の注記**: `config/default.yaml` の `agent_temporal` は `enabled: false` が既定であり、「本番経路で 83 秒分が検知できている」という前提は有効設定で回した場合の話である。
- **今後の選択肢（青木の判断事項）**:
  - **選択肢 A**: 既存 6 マップ（25 ラウンド）の `vod_url` から動画を取得してフレーム画像を再抽出し、`tools/build_detections.py --temporal` で `detections.json` を再生成して 83 秒回収を実測する（再検知を伴うため指示書の境界外・要承認）。
  - **選択肢 B**: 今回の生成ツール（`tools/build_detections.py`）と拡張形式（`second_score`・`unassigned`）のみ先にマージし、今後の新規データ生成から本番相当の 2 周目照合付きデータを使う。
  - **選択肢 C**: 既存 25 ラウンドについては測定系の限界（最大 83 秒が単パス由来の見かけの欠け）として受け入れ、残課題は検知器側タスク（Split R15 Neon や Haven/Lotus の `det%` 改善）へ一本化する。

## レビュー結果・修正履歴

### Sonnet レビュー 1 周目（「必ず直すこと」3 件の修正）
1. **本番との差の明記・`--icons-dir` の整理**: `tools/build_detections.py` の docstring と本指示書に、本番 `vreplay/tactics.py::_agent_tracks` が `AG.match` に渡す `alive`（`alive_fn`）および `team_masks`（`opening_fn`）を `build_detections.py` が渡していない点を明記した。また usage に記載されていた未実装の `--icons-dir` は usage から削除した。
2. **ラウンド分離テストの実効化**: `tests/test_track_coverage_r3.py::test_generate_detections_preserves_unassigned_and_round_isolation` を、2 ラウンド（R5・R8）それぞれに複数フレーム（`t=0.0`, `t=1.0`）を置き、`fake_match` が受け取った `prior` に自ラウンドの agent・座標のみが含まれ他ラウンドのものが混入しないことを assert する形に修正した。
3. **`second_score` の意味の修正**: `tools/build_detections.py::_enrich_found` で `margin` が `0.0`（フォールバック検出等）または欠けている／`None` の検出では `second_score` キーを付けないように修正し、`tests/test_track_coverage_r3.py::test_enrich_found_omits_second_score_when_margin_zero_or_missing` を追加した。
- **修正後テスト結果**:
  - `python -m pytest -x -q tests/test_track_coverage_r3.py` → **5 passed** (0.30s)
  - 対象テスト一式（7 ファイル） → **79 passed** (22.26s)
  - 全テスト `python -m pytest -q` → **592 passed, 1 skipped, 5 failed** (395.69s、失敗 5 件は既知の Windows 環境依存のみ)

## 完了レポート

### 1. 分岐判定と根拠
- **判定**: **分岐 B**（既存 `detections.json` への 2 周目 `priors_for` 照合適用は材料不在により不可）。
- **根拠**:
  - 本番の 2 周目照合（`vreplay/tactics.py` L1905-1917 `_agent_tracks`、L1532-1539 `_agent_temporal`、`vreplay/agents.py` L909-934 `priors_for` / `rematch_with_priors`）は保存済み照合結果の再処理ではなく、ミニマップ画像 `mm` に対する `AG.match` の再実行である。
  - リポジトリ・git 履歴・他 worktree・`C:\Users\Aokki\trackr1`・デスクトップ・`Videos` を探索した結果、`C:\Users\Aokki\trackr1\data\<map>\detections.json` の生成スクリプト・元フレーム画像・`agents_dump` / `match_dump.json`・元動画はいずれも手元に存在しなかった。
  - 保存済み `detections.json` には未割当てドット（`extra=0`）も第 2 候補スコアも無く、診断済み 4 件はすべて自名義 `own=0` のため `priors_for` を呼んでも prior は空になる。根拠の無い再ラベル付けは実施せず、25 ラウンドの測定値（`det 69.3% / any 92.6% / whole 115`）は変更していない。

### 2. 変えたファイルと実装内容
- [tools/build_detections.py](file:///C:/Users/Aokki/programing/vr-track-r3/tools/build_detections.py)（新規）: 将来フレーム画像が得られた際に、本番と同じ `tactics.agent_match`・`tactics.agent_temporal` 設定で 1 周目 `AG.match(..., debug=dbg)` ＋ 2 周目 `AG.rematch_with_priors` を実行し、`tools/track_coverage.py` / `tools/track_measure.py` と下流互換な拡張 `detections.json`（`found[].second_score` と `frames[].unassigned` を追加）を生成するツールを実装した。本番コード（`vreplay/`）は未変更。なお本番 `tactics.py::_agent_tracks` が渡す `alive`（`alive_fn`）と `team_masks`（`opening_fn`）は渡していない点を docstring に明記し、usage にあった未実装の `--icons-dir` は usage から削除した。また `_enrich_found` では `margin` が `0.0` または欠損の検出に `second_score` を付けないよう修正した。
- [tests/test_track_coverage_r3.py](file:///C:/Users/Aokki/programing/vr-track-r3/tests/test_track_coverage_r3.py)（新規）: 2 周目 `priors_for` 救済・ラウンド分離（複数フレームで `prior` に他ラウンドが混入しないことの確認）・`second_score`（`margin <= 0` / 欠損時は付与しないこと）と `unassigned` 保存・`track_coverage._build_round` との互換性・CLI 往復の 5 件のテストを追加した。
- [docs/tasks/tracking-coverage-r3.md](file:///C:/Users/Aokki/programing/vr-track-r3/docs/tasks/tracking-coverage-r3.md): 前提確認の結果・相談票（選択肢 A/B/C および `agent_temporal` 既定値注記）・レビュー修正履歴・完了レポートを記録した。
- [docs/BACKLOG.md](file:///C:/Users/Aokki/programing/vr-track-r3/docs/BACKLOG.md): `tracking-coverage-r3` 行に結果を記録した。

### 3. テスト結果
- `tests/test_track_coverage_r3.py`: `python -m pytest -x -q tests/test_track_coverage_r3.py` → **5 passed** (0.30s)
- 対象テスト一式: `python -m pytest -x -q tests/test_track_coverage_r3.py tests/test_track_coverage_r1.py tests/test_track.py tests/test_track_metrics.py tests/test_temporal.py tests/test_tactics.py tests/test_track_fix4.py` → **79 passed** (22.26s)
- 全テスト: `python -m pytest -q` → **592 passed, 1 skipped, 5 failed** (395.69s)。失敗 5 件は既知の Windows 環境依存のみ（`test_analyze_video_on_real_hud`, `test_riot_scores_not_mixed_with_seed`, `test_upsert_only_runs_with_workflow_packages_only`, `test_drive_db_is_written_back_atomically`, `test_broken_db_is_moved_aside_and_rebuilt`）。

### 4. 迷ったところ
- 既存 25 ラウンドの `detections.json` に材料が無いため「相談票のみで止まる」か「将来の生成ツール＋形式拡張を先に実装して選択肢を提示する」かの判断があったが、指示書「分岐 B」の記述（触ってよい範囲で実装・テスト可能な道具が存在するなら実装する）および `AG.match` が既に `margin` と `debug` 引数を備えており `vreplay/` 無変更で実装可能であったことから、`tools/build_detections.py` とテストを実装したうえで選択肢 A/B/C を相談票に整理した。
