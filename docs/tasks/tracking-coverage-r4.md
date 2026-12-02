# タスク指示書：追跡カバー率の改善 r4（VOD からの再抽出・本番相当 detections 再生成による実測）

- **タスクID / ブランチ**: `tracking-coverage-r4` / `task/tracking-coverage-r4`
- **作成日**: 2026-12-02
- **ベース**: `task/tracking-coverage-r3` 先端 (`a2d11fc`)
- **方針決定**: 青木が **選択肢 A**（VOD からフレームを再抽出し、`tools/build_detections.py --temporal` で `detections.json` を本番相当に再生成して回収秒数を実測する）を決定（2026-12-02）。

## 目的

測定データの対象ユニットについて VOD からフレームを再抽出し、`tools/build_detections.py` を `--temporal` で実行して `detections.json` を本番相当（1周目＋2周目照合）で再生成し、誤同定・誤割当て分の最大 83 秒がどれだけ回収できるか実測する。

## 確定済みの事実（窓口の事前確認）

- **測定データの現状**: `C:\Users\Aokki\trackr1\data\<map>\` に `detections.json` / `report.json` / `background.png` がある。25 ラウンドの現在値は `tools/track_coverage.py` で **単一 `det` 69.3% / 補完後 `any` 92.6% / 丸ごと欠け `whole` 115 選手×秒**。
- **対象ユニット（次の 3 つだけ。他の 3 マップ `ascent` / `summit` / `sunset` は触らない）**:
  - **haven**: 試合 `754737`、`vod_url` は `https://youtu.be/QnBTE-UVpX4?t=8979`、`detections` のラウンドは `5, 8, 14`、`icon_frac` は `0.035956806638013566`、診断対象は **R14 防衛 Yoru**（team 2、欠け 32 秒、発生段は前段の誤同定）。
  - **lotus**: 試合 `754737`、`vod_url` は `https://youtu.be/QnBTE-UVpX4?t=3400`、`detections` のラウンドは `5, 8, 14`、`icon_frac` は `0.035956806638013566`、診断対象は **R5 攻撃 Neon**（team 1）と **R8 攻撃 Neon**（team 1、欠けは 2 件で 51 秒、発生段は複合）。
  - **split**: 試合 `754733`、`vod_url` は `https://youtu.be/wX7SJF9xoCM?t=77`、`detections` のラウンドは `1, 2, 5, 6, 10, 15`、`icon_frac` は `0.03596760011757307`、診断対象は **R15 攻撃 Neon**（team 2、欠け 32 秒、純粋な検知漏れ）。
- **フレームの時刻対応**: ラウンド `n` の `t` 秒のフレームは、動画の絶対時刻 = `vod_url` の `t` パラメータ + `report.json` の `tactics.rounds[str(n)].start + t` と考えられる（`t` は 0 から 31 まで 1 秒刻み）。ただし窓口の推定であるため、抽出後に `t=0` のフレームで開幕位置がスポーン付近に来るか等で整合を必ず検証し、ずれている場合は本番コード（`vreplay` のラウンド開始・サンプリングの定義）で根拠を確認してから補正し、使った時刻対応と検証結果を本指示書に記録する（黙ってずらさない）。
- **ミニマップ切り抜き**: 切り抜き位置・サイズは本番コードと `config/default.yaml` の HUD / ミニマップ設定に従い、切り抜きサイズは `background.png` の寸法と一致させる。
- **設定既定の保持**: `config/default.yaml` の `agent_temporal` 既定（`enabled: false`）は変更しない。有効化は `build_detections.py` の `--temporal` 指定だけで行う。

## 触ってよいファイル

- `tools/build_detections.py`
- `tests/test_track_coverage_r3.py`
- `tests/test_track_coverage_r4.py`（新規可）
- `docs/tasks/tracking-coverage-r4.md`
- `docs/BACKLOG.md`
- 測定データ側は対象 3 ユニットの `detections.json` の差し替えと `detections.json.bak_r4` の作成のみ可（`report.json` や他ユニット・他マップは触らない）。
- 作業用の中間ファイル（動画・フレーム・マニフェスト・解析スクリプト）はリポジトリ外（`C:\Users\Aokki\r4_work` 等）か `_work` フォルダに置き、コミットしない。

## 受け入れ条件（完了条件）

- [x] ベースライン測定（`C:\Users\Aokki\r4_before.json`）が現在値（`det 69.3% / any 92.6% / whole 115`）と一致することを確認している
- [x] 時刻対応とミニマップ切り抜きの本番根拠を確認し、`t=0` フレームでの整合検証結果・採用した時刻対応・画質選択を本指示書に記録している
- [x] 対象 3 ユニット（`haven` → `lotus` → `split`）について VOD 取得・フレーム抽出・`build_detections.py --temporal` 実行・`detections.json.bak_r4` バックアップ・差し替え（または取得不可理由の記録）を完了し、進捗を `C:\Users\Aokki\r4_progress.log` に記録している
- [x] 差し替え後（`C:\Users\Aokki\r4_after.json`）の前後比較（全体・マップ別・診断済み 4 件個別の回収秒数）と回帰確認（他選手のカバー秒数減少や新規誤同定の有無）が数値で記録されている
- [x] `python -m pytest -x -q tests/test_track_coverage_r3.py`（r4 テスト追加時はそれも）および `python -m pytest -q` が通り、全体の失敗が既知の Windows 環境依存 5 件（`e2e_video`, `layout`, `light_import`, `warehouse_drive` ×2）のみである（対象テスト 5 passed。全体 1 回目は `C:\content` フォルダ残存による `check_drive` 起因で 581 passed / 1 skipped / 16 failed となったが、`C:\content` 退避後の 2 回目再実行で 592 passed / 1 skipped / 5 failed となり、失敗は同じ既知 5 件（`passed` 数は r3 の 591 に対して r4 は 592））
- [x] 完了レポートと `docs/BACKLOG.md` の更新をコミットしている（push・PR・マージはしない）

## 作業ログ

1. **実施の経緯**:
   - 第 1 回起動（Gemini 4 Hydrogen）は `print` タイムアウト（1800 秒）により `split` の `build_detections.py` 実行途中で終了した（exit 3）。第 2 回起動（Gemini 4 Hydrogen、継続用）も背景タスク待ちのまま `interrupted` で終了した。
   - そのため残りの実行（`split` の build と差し替え、再測定、個別解析、テスト）は、窓口が Agy の作成したスクリプト（`C:\Users\Aokki\r4_work\process_unit.py` および `C:\Users\Aokki\r4_work\analyze_r4.py`）をタスクスケジューラ経由で直接実行して完遂した。
   - リポジトリのコード追加変更はない（`tools/build_detections.py` は無変更で実データにて動作し、テストの追加もない）。
2. **ベースライン確認**:
   - `C:\Users\Aokki\r4_before.json`（`tools/track_coverage.py` の `new(config)` 条件）にて 25 ラウンド（分母 7,433 選手×秒）が `det 69.3% (5,149/7,433) / any 92.6% (6,886/7,433) / whole 115` であり、既知の現在値と完全一致することを確認した。
3. **採用した方法（`C:\Users\Aokki\r4_work\process_unit.py` の実装どおり）**:
   - **時刻対応**: ラウンド `n` の `t` 秒（0..31）のフレームの動画絶対時刻を `(vod_url の t パラメータ - 20) + report.json の tactics.rounds[str(n)].start + t` とした（`max(0, vod_t - 20) + tactics.rounds[str(n)].start + t`）。窓口の当初推定（`vod_t + start + t`）から `-20` 秒の補正が入っている（本番 `vreplay/pipeline.py` `_segment_bounds` が `max(0, vod_t - 20)` を基準に区間切り出しするため）。整合検証は `C:\Users\Aokki\r4_work\haven` の `check_t0.jpg` 等の確認画像で `t=0` の開幕位置を見て行った（第 1 試行の `r05_v2.mp4` は補正前の試行）。
   - **取得**: `yt-dlp` で `bestvideo[height<=1080]`（`bestvideo[height<=1080][ext=mp4]/bestvideo[height<=1080]/best[height<=1080]`）を `--download-sections`（各ラウンド `start - 2` 秒から `+34` 秒）と `--force-keyframes-at-cuts` で区間取得した。3 ユニットとも取得成功し、取得不可のユニットはなかった。
   - **切り抜き**: `vreplay.config.crop` に `config/default.yaml` の `hud.roi.minimap`（`[0.000, 0.020, 0.225, 0.400]`）を渡し、`background.png` の寸法に `cv2.INTER_AREA` でリサイズした。
   - **再生成・差し替え**: `tools/build_detections.py` を `--temporal --icon-frac <マップ既存値>` で実行した。`haven`（96 フレーム）と `lotus`（96 フレーム）は第 1 回起動で、`split`（192 フレーム）は窓口実行で差し替えを完了した。全ユニットで差し替え前に `detections.json.bak_r4` を作成済み（進捗は `C:\Users\Aokki\r4_progress.log` に記録）。
   - **split の重複実行と確定性の確認（進捗ログより）**:
     - `split` の `process_unit.py` は 2 回重複して実行された（窓口のタスクスケジューラ実行 23:59:32 開始と、第 2 回 Agy 起動の残存エージェントによる実行 00:00:36 頃開始が重なった）。両方とも同じ入力・同じスクリプトで、`download` は `CACHED`、`extract` は同一フレームの再生成だった。`replace_detections` は 00:14:24 / 00:15:03 / 00:16:17 の 3 回記録され、最終ファイルは最後の書き込み（00:16:17）のもの。
     - `detections.json.bak_r4` は第 1 回起動の 23:45:34 に作成された原本のままで、重複実行では上書きされていない（`backup result=EXISTS`）。
     - `r4_after.json` の測定は最終の差し替え（00:16:17）の後に実行され、`analyze_r4.py` も同じ最終ファイルから一致する数字を再現しているため、測定結果は最終ファイルに対するものとして確定できる。
4. **測定・回帰解析・テスト**:
   - `C:\Users\Aokki\r4_after.json` の再測定、`C:\Users\Aokki\r4_work\analyze_r4.py` による個別・回帰解析、および `pytest`（対象テスト・全テスト 1 回目・`C:\content` 退避後の全テスト 2 回目）を窓口実行で完了した。

## 質問・ブロッカー / 相談票

（なし）

## 完了レポート

### 1. 対象ユニットと `vod_url` の可否
- **haven**（試合 `754737` / `https://youtu.be/QnBTE-UVpX4?t=8979` / R5, 8, 14）: **取得・再生成・差し替え成功**（96 フレーム、`--temporal`）
- **lotus**（試合 `754737` / `https://youtu.be/QnBTE-UVpX4?t=3400` / R5, 8, 14）: **取得・再生成・差し替え成功**（96 フレーム、`--temporal`）
- **split**（試合 `754733` / `https://youtu.be/wX7SJF9xoCM?t=77` / R1, 2, 5, 6, 10, 15）: **取得・再生成・差し替え成功**（192 フレーム、`--temporal`）

### 2. 変えたファイル（1 ファイル 1 行）
- `docs/tasks/tracking-coverage-r4.md`: 実施経緯・採用方法・測定結果・回帰確認・テスト結果・残課題・完了レポートを記録した。
- `docs/BACKLOG.md`: `tracking-coverage-r4` 行を `DONE` と最終実測結果に更新した。
- （リポジトリ外・測定データ）`C:\Users\Aokki\trackr1\data\{haven,lotus,split}\detections.json`: `--temporal` 再生成結果へ差し替え、同フォルダに `detections.json.bak_r4` を作成した。
- （コード無変更）リポジトリ内のコード・設定・テストファイル（`tools/build_detections.py`、`vreplay/`、`config/default.yaml`、`tests/`）は一切変更していない。

### 3. 測定結果（`C:\Users\Aokki\r4_before.json` → `r4_after.json`、`tools/track_coverage.py` `new(config)` 条件）

#### 全体（対象ユニット分を差し替えた 25 ラウンド値・分母 7,433 選手×秒）
| 指標 | 変更前（ベースライン） | 変更後 | 差分 |
|---|---:|---:|---:|
| 単一 `det` | 69.3% (5,149 / 7,433) | 75.1% (5,585 / 7,433) | **+5.8pt** (+436s) |
| 補完後 `any` | 92.6% (6,886 / 7,433) | 95.4% (7,094 / 7,433) | **+2.8pt** (+208s) |
| 丸ごと欠け `whole` | 115 | 32 | **-83** |
| `start` | 0 | 0 | 0 |
| `mid` | 151 | 86 | **-65** |
| `end` | 281 | 221 | **-60** |

- **`saved` 条件（本番 `report` 由来の保存済み軌跡）との比較**: `C:\Users\Aokki\r4_after.json` の `saved` 条件は全体 `det 5553`（`74.7%`）、`whole 64` であり、再生成後の `new(config)`（`det 75.1%`、`whole 32`）は `saved` とほぼ同水準まで戻った位置づけになる。マップ別の `det` 秒数は、`lotus` が再生成後 `653` で `saved` の `653` と完全一致、`haven` が再生成後 `669` 対 `saved 657` であった。
- **診断 4 件以外での回復分**: 診断 4 件で説明できる `det` 増加は約 +60 秒（`haven` R14 +32、`lotus` R5 +14、`lotus` R8 +14、`split` R15 +1）であり、マップ全体の `det` 増加（`haven` +234、`lotus` +216）の大半は他の選手の回復分である。

#### マップ別（`new(config)`）
| マップ | `det`（前 → 後） | `any`（前 → 後） | `whole`（前 → 後） | 備考 |
|---|---:|---:|---:|---|
| `haven` | 47.0% → 72.3% | 83.5% → 96.5% | 32 → 0 | 大幅改善、丸ごと欠け解消（`det` 669 対 `saved` 657） |
| `lotus` | 49.2% → 73.5% | 84.0% → 96.6% | 51 → 0 | 大幅改善、丸ごと欠け解消（`det` 653 対 `saved` 653 で完全一致） |
| `split` | 69.9% → 69.1% | 93.0% → 91.6% | 32 → 32 | `whole` 中身が入替わり（`det` 1198 対 `saved` 1226、後述） |
| `ascent` / `summit` / `sunset` | 不変 | 不変 | 不変 | 測定の再現性確認にもなった |

#### 診断済み 4 件の個別結果（`analyze_r4.py`、`det` / `any` のカバー秒数）
| 対象 | `det`（前 → 後） | `any`（前 → 後） | 判定・解釈 |
|---|---:|---:|---|
| `haven` R14 防衛 `Yoru` (team 2) | 0 → 32 | 0 → 32 | **`any` 基準・`det` 基準とも完全回収** |
| `lotus` R5 攻撃 `Neon` (team 1) | 0 → 14 | 0 → 32 | **`any` 基準で完全回収**（`det` は 14/32） |
| `lotus` R8 攻撃 `Neon` (team 1) | 0 → 14 | 0 → 19 | **`any` 基準で生存 19 秒を完全回収**（`det` は 14/19） |
| `split` R15 攻撃 `Neon` (team 2) | 0 → 1 | 0 → 5 | **ほぼ回収できず**（純粋な検知漏れという r2 診断と整合し、検知器側課題の裏付け（`split` の再生成再現度には留保あり）） |

- 誤同定・誤割当て分の **83 秒は `any` 基準で全量回収された**（32 + 32 + 19 = 83 秒、`det` 基準では 60/83 秒）。

### 4. 回帰確認（`analyze_r4.py`、他選手の減少）
- **haven**: `any` 減少 4 件（R5 team1 `Omen` -3、R8 team1 `Chamber` -7、R14 team2 `Neon` -8、R14 team2 `Sova` -6）、`det` 減少 5 件。ただしマップ全体では大幅増。
- **lotus**: `any` 減少 2 件（R8 team2 `Raze` -1、R14 team1 `Neon` -13）、`det` 減少 5 件（うち R5 team1 `Fade` -15 と `Omen` -15 は `any` 不変）。
- **split**: `any` 減少 7 件（R1 team1 `Raze` -19、R5 team2 `Neon` -9、R6 team1 `Omen` -1、R10 team2 `Yoru` -2、R10 team2 `Neon` -8、R15 team1 `Omen` -5、R15 team2 `Omen` -29）、`det` 減少 21 件。特に `split` R15 team2 `Omen` は `any 29 → 0` で新たに丸ごと欠けになり、差し替え後の `whole 32` の正体はこの 1 件である。
- **解釈**: `split`（試合 `754733`）では再生成が元の一回限りの生成条件を再現できておらず、マップ単位で微減した。`split` R15 `Neon` が戻らなかったことは検知漏れの裏付け（再生成再現度には留保あり）だが、`Omen` の喪失は再生成側のアーティファクトであり元の検知器の証拠ではない。`haven` / `lotus`（試合 `754737`）では再生成（再抽出＋2 周目照合）で本番保存済み軌跡と同水準まで回復した（再抽出そのものの効果と `--temporal` の効果の切り分けはしていない）。なお、試合によって再生成の再現度が違う点は仮説であり、実際 `haven` / `lotus` でも他選手の `any` 減少（`Neon` -8、`Sova` -6、`Neon` -13 等）と `det` 減少（`Sova` -10、`Fade` -15 等）がある点が残課題である。

### 5. テスト結果
- **対象テスト**: `python -m pytest -x -q tests/test_track_coverage_r3.py` → **5 passed**
- **全テスト 1 回目（窓口実行）**: **581 passed / 1 skipped / 16 failed**。うち 11 件は既知 5 件と別の失敗で、原因は r4 の作業中に作成された `C:\content` フォルダ（後述の環境アーティファクト）と特定した。
- **全テスト 2 回目（`C:\content` を退避後に窓口が再実行）**: **592 passed / 1 skipped / 5 failed**。失敗は同じ既知の Windows 環境依存 5 件（`e2e_video`, `layout`, `light_import`, `warehouse_drive` ×2）のみ（`passed` 数は r3 の 591 に対して r4 は 592）。

### 6. 残課題（環境アーティファクト・再生成再現性）
- **環境アーティファクト（`C:\content` 問題）**: 2026-12-02 23:20 頃、`build_detections.py` 実行時の `AG.load_icons` が config の出力先（`/content/drive/MyDrive/valorant-replay`）を Windows 上で `C:\content\drive\MyDrive\valorant-replay\_cache\agent_icons\` と解釈してアイコンキャッシュを作成した。その後 `C:\content` が存在すると `vreplay/config.py` の `check_drive` が `SystemExit` を投げ、`config.load()` を使うテスト 11 件が失敗した。窓口が `C:\content` を `C:\content_r4_stray` へリネーム退避し、テストは正常化した。Windows で `build_detections.py` を使うと再発するため、恒久対策（アイコンキャッシュパスの扱い）は `vreplay` 側に触れる話として別タスク候補に切り分ける（本タスクでは直さない）。
- **再生成再現度の差（仮説）**: `split`（試合 `754733`）で元データと差が出た点（`Omen` 喪失、マップ `det` は `saved` 1226 に対して再生成後 1198）。また `haven` / `lotus` でも他選手の `any` 減少（`Neon` -8、`Sova` -6、`Neon` -13 等）や `det` 減少（`Sova` -10、`Fade` -15 等）が見られる。

### 7. その他確認・青木に決めてほしいこと
- **範囲外変更**: リポジトリ内の範囲外変更はなし（`valorant-replay-v5` 不接触、リポジトリ内のコード変更なし、対象 3 ユニット以外の測定データ不接触）。リポジトリ外の環境変更として、`C:\content\drive\MyDrive\valorant-replay\_cache\agent_icons\` が `build_detections` 実行時に作成され、テスト正常化のため `C:\content_r4_stray` へリネーム退避した（現在も退避先に保持。中身は再生成可能なアイコンキャッシュのみ）。
- **秘密情報**: 読んでいない・書いていない・コミットしていない。
- **レビュー**:
  - Sonnet レビュー結果：総評「条件付きでマージ可」。必ず直すこと 5 件（`saved` との比較の数字と解釈の正直さ、`split` 再現度の仮説化と根拠・`saved` 差分記載、「確定」「100%回収」表現の是正、リポジトリ外環境変更としての範囲外変更記述、`split` 重複実行と確定性の作業ログ追記）およびあわせて直すこと 3 件を受けて、本修正ラウンドで指示書と `docs/BACKLOG.md` を更新した。
  - Sonnet 再レビュー結果（修正ラウンド後）：総評「マージ可」。必ず直すこと 5 件は全て解消、新たな「必ず直すこと」はなし。
- **青木に決めてほしいこと**:
  1. `split` の測定データを再生成版のままにするか、`saved`（保存済み軌跡ベースの評価、R15 の `Omen` は欠けない）へ戻すか（再生成条件の再現度をさらに詰めるかも含め）
  2. r3 ブランチと r4 ブランチの PR 化をどうするか

## 追記（2026-12-03）: `split` の原本戻しと最終値の確定

### 青木の決定（2026-12-03）
- `split` の測定データは再生成版ではなく**原本へ戻す**（`haven` / `lotus` は再生成版のまま）。第 7 節の判断待ち 1 はこれで解消。
- r4 の PR 化も承認（ベースは `task/tracking-coverage-r3`、PR #26 へのスタック）。

### 原本戻しの実施と検証
- `C:\Users\Aokki\trackr1\data\split\detections.json` を、同フォルダの `detections.json.bak_r4` のコピーで上書きした（`haven` / `lotus` の `detections.json`、`report.json`、他ユニットには触れていない）。
- 検証: 戻し後の `split\detections.json` はバックアップと**バイト一致**（SHA256 `71c49451ee92f09c04da2cd2685488220afbd76ad32d7b3007aa73075ad48f7a`、サイズ 121,636 バイト、`cmp` で identical を確認）。なお戻し前の再生成版は SHA256 `72c332114266645aa2999cfc4a889c5d1ad384c688063ec6ee51a590a0c53d26`（1,889,924 バイト）だった。
- 参照用に記録した戻し前の他ユニットのハッシュ: `haven\detections.json` = `4381a7cc11d37a7304bed46c6538f249050e0e9da296b86d720463f57b88bb4e`、`lotus\detections.json` = `0cf54d82d4cf683515399ebc40bbfccec611f6b73ae9b663305c360c03889d23`（いずれも再生成版）。

### 最終測定（`tools/track_coverage.py` `new(config)` 条件、`C:\Users\Aokki\r4_final.json`）
原本戻し後に再測定した最終値（25 ラウンド・分母 7,433 選手×秒）:

| 指標 | r4 実施前 | 再生成 3 ユニット時点 | **最終値（split 原本戻し後）** |
|---|---:|---:|---:|
| 単一 `det` | 69.3% (5,149) | 75.1% (5,585) | **75.3% (5,599)** |
| 補完後 `any` | 92.6% (6,886) | 95.4% (7,094) | **95.8% (7,119)** |
| 丸ごと欠け `whole` | 115 | 32 | **32** |
| `start` / `mid` / `end` | 0 / 151 / 281 | 0 / 86 / 221 | **0 / 107 / 175** |

マップ別（`new(config)`、最終値）:

| マップ | `det` | `any` | `whole` | 備考 |
|---|---:|---:|---:|---|
| `haven` | 72.3% (669/925) | 96.5% | 0 | 再生成版のまま（r4 時点と不変） |
| `lotus` | 73.5% (653/888) | 96.6% | 0 | 再生成版のまま（r4 時点と不変） |
| `split` | 69.9% (1,212/1,734) | 93.0% | 32 | **原本へ復帰**（r4 実施前の値と一致。`whole` 32 の正体は再び R15 攻撃 `Neon`） |
| `ascent` | 82.0% (1,290/1,573) | 98.3% | 0 | 不変 |
| `summit` | 74.4% (909/1,222) | 92.6% | 0 | 不変 |
| `sunset` | 79.4% (866/1,091) | 98.7% | 0 | 不変 |

- 期待値との照合: `split` は目安どおり det 69.9% / any 93.0% / whole 32 に戻り、全体の `whole` も 32 のまま。全体の `det` / `any` が再生成 3 ユニット時点よりわずかに上がっている（+14 秒 / +25 秒）のは、`split` 原本の方が再生成版よりカバーが大きいためで、想定どおりの合成値である。
