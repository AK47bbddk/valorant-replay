# タスク指示書：accuracy-stage0-r1（精度改善プログラム 段階0：測定基盤＋原因監査＋YOLO PoC 棚卸し・実測・凍結）

- **タスクID / ブランチ**: `accuracy-stage0-r1` / `task/accuracy-stage0-r1`
- **ベース**: `task/det-quality-r2` 先端 `7d865bc`（det-quality-r2 の再適用済み状態。main は `24cb3e3` で r2 は未マージのため、本タスクは r2 先端から分岐する）
- **作成日**: 2026-12-05
- **参照すべき `PROMPT.md` の節**: `## ミニマップの配置とキルの正確さ`
- **担当分担**:
  - オーケストレーター: Antigravity Neon Orchestrator（`gemini-pro-orchestrator-neon` 固定）。タスク分解と分担はオーケストレーターが行う
  - 実装: Agy Gemini 4 Hydrogen（`gemini-4-hydrogen-medium` 固定・直列実行）
  - 判断・設計相談: Claude Code Opus（`claude -p --model opus`、直経由）
  - レビュー: Claude Code Sonnet（`claude -p --model sonnet`、直経由。diff と本書のみ、編集・コミット不可、最大3周）
  - **注意: agy 経由の Claude 系モデル（`claude-opus-5-5-*` / `claude-sonnet-5-5-*`）は枠上限のため 2026-12-09 未明頃まで使えない。相談・レビューは agy 経由にせず Claude Code CLI 直経由で行うこと**
  - Argon 相談: 今回不可
- **作業フォルダ（リポジトリ外）**: `C:\Users\Aokki\accuracy_stage0_work\`（スクリプト・GT データ・中間成果物・ログはここに置く。`det2_work`、`blind_eval`、`det_quality_r1_work`、`det_quality_r2_work`、`phase_*` 等の既存フォルダや live の測定データには書き戻さない。読み取り参照は可）

## 背景・目的

- 目的: ミニマップ選手検知の精度改善を、測定基盤から立て直す。Opus（思考レベル High）への相談（2026-12-05、原文は窓口保管 `opus_answer.md`）の結論は「従来診断は半分正しく、半分は見落とし」だった。本段（段階0）は打ち手に入る前に、(a) KPI の定義し直し、(b) 人間確定 GT の拡大、(c) 見落とし・誤検出の原因監査、(d) 既存 YOLO PoC の棚卸し・実測・凍結を行う。**本段では検出器・追跡の挙動は変更しない（測定のみ）**。修正は段階1以降。
- **青木の決定（2026-12-05）**:
  1. KPI は「正しく位置づけられた率（位置が半径内で ID 一致）」で測り直す。補完後の現実的な上限は 97〜99% と置く。
  2. 段階計画で進め、段階0から始める。
  3. `minimap-yolo-poc` は棚卸し＋実測して archive 凍結する。

### Opus 相談の要点（引き継ぎ事実）

- テンプレート照合の限界で説明できるのは重なり場面の見落とし（位置 Recall 56.0%）だけ。**clear な場面でも位置 Recall が 81.4% しかなく**、重なりを解いても 18.6pt の見落としが残る。
- any 99.3〜99.4% に対し位置 Recall 88.87% ＝ 約10pt は「埋まっているが位置が違う」。追跡・補間が誤差を作っている疑いが濃い（backfill の Ghost 率が直接の証拠）。
- 苦手3体（Chamber／Omen／Neon）は全員テレポート・高速移動の能力持ちで、追跡側の速度制限や prior が正しく検出された遠い点を捨てている疑いがある（未検証の仮説。監査の⑤で切り分ける）。
- 測定誤差が大きい: 320 配置では Recall の95%信頼区間は ±3.6pt、エージェント別では ±15pt 前後。99.5% を ±0.3pt で検証するには約2,100配置の人間確定 GT が必要。
- 分岐基準: 監査で追跡側（⑤〜⑦）が全体の40%を超えたら段階1（追跡の即効策）を厚くし、検出側（①〜②）が60%を超えたら段階2（検出器）を前倒しする。

### 現在地（ベース = det-quality-r2 再適用後の状態）

- 25ラウンド（分母 7,433 選手×秒）: 存在ベース `det 77.92%` / `any 96.69%` / `whole 0`、位置基準 V60 Track P `88.53%` / R `88.87%`、H43 ID P `95.13%`
- `backfill` の Ghost 率は案2＋案3の適用で 88.24% → 76.47%
- テンプレート照合の強重なり位置 Recall は `56.0%`（r1 測定、Vision 下書き V、`tol=1.5D`）＝ PoC 実測の比較対象

### 既存の資産（引き継ぎ）

- 人間確定 GT（H）: 43 フレーム・320 配置（Sunset 40 + Split 3 に極端に偏り）。画像 + meta.json + 正解 JSON が揃い再評価可能
- Vision 下書き（V）: 60 フレーム・521 配置（`det_quality_r1_work\vision_draft_gt_60.json`、`is_human_confirmed: false`、`source: "vision_draft_hydrogen_medium"`、確信度つき）
- 全エージェント見本: 現行ロスター 30/30 のアイコン画像が `det_quality_r2_work` に整備済み（Astra／Harbor 含む）。今後の Vision 下書きはこの見本を使う
- フレーム素材: 測定用25ラウンド（6マップ・800フレーム、`det2_work\runs\B_020_only` ＋ `r4_work` / `det2_work\vod` の生ミニマップ画像）
- 測定ハーネス: r2 項目0で本番同形（mask・カットアウェイ判定、`invalid_frame` 別枠集計）に整備済み。採用判定に `openings_mass.json` の `unknown` は使わず、位置基準を正とする

## 作業項目

### 項目1: KPI の追加（正しく位置づけられた率）

- 測定ハーネスに新 KPI「正しく位置づけられた率」を追加する: GT 配置ごとに、半径内に ID 一致で割り当てられた軌跡点がある割合（Recall 側）。可能なら出力点側（Precision 側）も併記する。
- 半径は既存の位置一致の物差しに合わせる（H の照合で使った `tol=1.0D` を基本とし、使う tol を本書に明記して全項目で統一する）。
- 従来の3点セット（`det`／`any`／`whole` ＋可視カバー率）および位置 P/R と併記できる形にし、主要 KPI には95%信頼区間（Wilson 区間等）を付ける。
- 置き場所は再現可能性を優先する（リポジトリの `tools/` か、作業フォルダ内の名前付きスクリプト。本書に所在を記録する）。

### 項目2: 人間確定 GT の拡大

- **下書き生成**: Agy Hydrogen Vision で新規フレームの下書きを作る。方法は r1 の手順（検出器出力を描かない生ミニマップの比較シート＋30体見本シート）を踏襲する。目標は新規約200〜250フレーム、既存 H43 と合わせて**人間確定 1,500〜2,000 配置**に届く規模。
- **層化**: 新規フレームのうち重なり場面を **30%以上** 含める。全6マップをカバーし Sunset 偏重を是正する。苦手3体（Chamber／Omen／Neon）の配置を厚くする。スモーク・遮蔽・低スコア帯の場面も r1 と同様に含める。
- **分割**: 試合単位で開発用／最終テスト用に分ける（フレーム単位で割らない＝リーク防止）。最終テスト用は今後の改善判定専用に封じ、本段でも調整や下書き方式の反復には使わない。どちらの分割に何が入ったかを本書に記録する。
- **人間確認フロー**: 青木が一括で確認・修正できる効率的な確認パッケージ（下書き点を重ねたシート画像または確認用 HTML）を用意する。確認が済んだ分だけ `is_human_confirmed: true`（確認日・確認方法を記録）とし、下書きと確定の分離管理を維持する。**下書きを確認なしに確定扱いにしない**。
- 人間確認は青木の作業であり、本ラン中に全量が揃わない場合がある。その場合は確認済み分だけで項目1・3を測定し、不足分（残りフレーム数・配置数）を数字で報告して止まる（不足を下書きで埋めない）。
- **Vision 下書きの精度実測**: 確認済み分について、Vision 下書きと人間確定の一致率（位置誤差・ID 一致率・確信度別）を測り、本書に記録する（Opus 段階0の指定事項）。
- 新規 GT ファイルは作業フォルダ `accuracy_stage0_work` に置く（既存フォルダへは書き込まない）。

### 項目3: 原因監査

- 拡大した人間確定 GT（開発用分割）で現行パイプライン（本ブランチのベース状態）を測り、**全ての見落とし（FN）と誤検出（FP）を次の7分類に1件ずつ割り振る**。FN・FP それぞれについて内訳が **合計100%** になること。
  - ① 候補なし
  - ② 閾値未満
  - ③ NMS落ち
  - ④ 静止模様除外落ち
  - ⑤ 追跡ゲート／prior落ち
  - ⑥ ID取り違え
  - ⑦ 補間・後埋めの位置ずれ
- 分類は可能な限り機械的に行う（GT 位置での候補・スコア記録、NMS・静止除外・追跡ゲートの各段階のログ、`interp_kind` タグ）。分類方法を区分ごとに本書へ明記し、機械判定が割れる区分は目視で標本確認する。
- **Track Precision 損失の内訳**: 位置 Precision の損失（pt）のうち、後埋め（backfill）由来が何 pt かを「後埋め点の割合 × その Ghost 率」から算出し、`interp_kind` 種別ごとの内訳も出す（現在の状態で測る。r2 適用前の 11.47pt は過去値として扱う）。
- **秒内フレーム数の確認**: 現行パイプラインが1秒内に何フレーム処理しているかを、コード／config から特定して設定名・ファイル名つきで記録する（Opus の打ち手Eの前提確認）。

### 項目4: 分岐判定の材料

- FN の内訳から、追跡側（⑤＋⑥＋⑦）と検出側（①＋②）の割合を算出する。
- Opus の分岐基準（追跡側 40%超 → 段階1を厚く／検出側 60%超 → 段階2を前倒し）に照らして、どちらの分岐に該当するかを数字で示す。**判定そのもの（次段の決定）は青木・窓口が行う**ため、本書では材料の提示までとする。

### 項目5: minimap-yolo-poc の棚卸し＋実測＋凍結

- 対象: `C:\Users\Aokki\programing\vr-merge-a` クローン（独立した .git）のローカルブランチ `task/minimap-yolo-poc`（先端 `223d9ab`、main 比で4コミット・追加は `docs/tasks/minimap-yolo-poc.md`、`tools/minimap_yolo_annotate.py`、`tools/minimap_yolo_train_colab.py`、`tests/test_minimap_yolo_tools.py`。窓口の事前確認どおりツールのみの構成）。
- **棚卸し**（Opus のチェックリスト）: ラベルの出どころ（人間確定 GT が学習にリークしていないか）、クラス設計、入力解像度と小物体対策、合成データの有無、評価方法（現行ハーネスで測った実績があるか）、CUDA 依存（学習・推論それぞれ）、学習済み重みの有無と所在。
- **実測**: PoC の出力を現行ハーネスの候補形式に変換して、テンプレートの 56.0% と同じ条件（同じ GT・同じ tol）で強重なり Recall を測る。同じ条件でテンプレート側も再掲し、並べて比較できる形にする。**実行可能なモデルが存在しない場合は、その旨を明記し、測れる範囲（注釈ツールの出力品質等）に留める。数字を作らない**。実測は概ね1日分を上限とする。
- **資産目録**: 活かせるデータ・注釈スクリプト・知見を、所在つきで目録化して本書に残す。
- **凍結**: vr-merge-a クローンでブランチ先端にローカルタグ `archive/minimap-yolo-poc-20261205` を付け、その後にローカルブランチ `task/minimap-yolo-poc` を削除して閉じる。**タグ・ブランチとも push しない**。タグ名・先端ハッシュ・削除の実施を本書に記録する（vr-merge-a 側で同ブランチをチェックアウト中の場合は main へ切り替えてから削除する）。

## 禁止事項・制約

- 検出器・追跡の挙動変更はしない（本段は測定のみ。閾値緩和系の変更も禁止）。
- push・PR・マージはしない（コミットまで。PoC の凍結タグもローカルのみ）。
- `valorant-replay-v5` 作業ツリーには絶対に触らない。新規クローンは作らない。
- 既存の作業フォルダ・live の測定データへ書き戻さない。
- 最終テスト用 GT は封じる（調整・反復に使わない）。人間確定 GT を学習に使わない。
- 秘密情報は受け取らない・保存しない・依頼に書かない。使用量の確認は割合のみ記録する。

## 触ってよいファイル

- 測定ハーネス関連（`tools/track_coverage.py` 等、項目1で必要な範囲）
- `tests/`（対象テストの追加・更新）
- `docs/tasks/accuracy-stage0-r1.md`（本書）、`docs/BACKLOG.md`（`accuracy-stage0-r1` 行の追加・更新。`det-quality-r3-static-guard` の TODO 行はそのまま残す）
- GT データ・評価スクリプト・確認パッケージ: 作業フォルダ `C:\Users\Aokki\accuracy_stage0_work\`
- vr-merge-a クローン: 項目5の読み取り・実測と、タグ付け・ブランチ削除のみ（PoC ブランチへのコミットはしない）
- 上記以外が必要になったら、その項目は止めて本書末尾に相談票を書く。判断ごとはまず Claude Code Opus に相談し、重要事項（仕様・定義の決定、想定外の大きな方針変更）のみ青木の判断待ちとする。

## 進め方

1. 開始時に使用量を確認する（agy は `/quota`、Claude 側は既存の確認手段。割合のみ記録）。
2. 項目1 → 項目2 → 項目3 → 項目4 → 項目5 の順を基本とし、各項目の結果を本書へ記録する（項目5は独立しているため並行可だが、agy 起動は直列・最小限を守る）。
3. テスト実行（下記）→ 本書へ結果を記録 → `docs/BACKLOG.md` 更新 → コミット（push・PR・マージはしない）。
4. レビュー: Claude Code Sonnet（直経由）が diff と本書のみでレビュー（編集・コミット不可、最大3周）。「必ず直すこと」が無くなるまで戻す。

## 通すテスト

```powershell
python -m pytest -x -q tests/test_track_coverage_r1.py tests/test_track_measure_r1.py tests/test_det_quality_r2.py
python -m pytest -q
```

- 全体 `pytest -q` の失敗は、ベースライン（r2 先端 `7d865bc` 時点: 618 passed・16 failed・1 skipped、失敗は環境依存の既知集合）と集合レベルで一致する分のみであること。一致しない場合は本タスク起因か切り分けて記録する。

## 受け入れ条件（終わりの条件）

- [x] 項目1が完了し、新 KPI（正しく位置づけられた率）が従来の3点セットと併記できる形で、現在の値と信頼区間つきで記録されている
- [ ] 人間確定 GT が、主要 KPI の信頼区間が ±2pt 以内に収まる規模になっている（フレーム数・配置数・層化の内訳・開発/テスト分割が記録されている）。人間確認が不足する場合は、不足分が数字で明記され、下書きと確定が分離されたままであること（未完・不足配置数と分離維持は §2(d) に記録済み）
- [x] 原因監査の内訳（7分類）が FN・FP それぞれ合計100%で記録され、Track Precision 損失の内訳（後埋め由来の pt）と秒内フレーム数の確認結果が記録されている
- [x] 分岐判定の材料（追跡側⑤〜⑦と検出側①〜②の割合）が数字で記録されている
- [x] PoC の棚卸し結果・実測値（強重なり Recall、テンプレート 56.0% と同条件比較）・資産目録が記録され、凍結（ローカルタグ＋ブランチ削除、push なし）が完了している
- [x] 対象テストおよび `python -m pytest -q` の結果が確認されている（全体の失敗はベースラインと集合一致する環境依存分のみ）
- [x] Claude Code Sonnet レビューで「マージしてよい」判定を取得済み（最大3周）、push・PR・マージは未実施
- [x] `docs/tasks/accuracy-stage0-r1.md` と `docs/BACKLOG.md` が更新されている

## 完了レポートに含めるもの

判定（レビュー）／ブランチとコミット／拡大したGTの規模（フレーム数・配置数・層化の内訳・開発/テスト分割）／新KPIでの現在地（正しく位置づけられた率ほか、信頼区間つき）／原因監査の内訳（7分類の件数と割合、Track Precision 損失の内訳）／分岐判定の材料と該当分岐／PoC の棚卸し結果と実測値と凍結の実施／秒内フレーム数の確認結果／終わりの条件ごとの OK・NG・不明／テスト結果／レビュー周回数 n/3／使ったモデルと agy 起動回数（オーケストレーターの分担内訳を含む）／範囲外変更の有無／秘密情報に触れていないこと／青木に決めてほしいこと（重要事項のみ）。

---

## 実施結果

実施日: 2026-12-05〜2026-12-06（ブランチ `task/accuracy-stage0-r1`、ベース `7d865bc`＋指示書 `49c487a`）。`vreplay/`（検出器・追跡ロジック）および `valorant-replay-v5`・`tests/fixtures/`・`config/kb/`・既存作業フォルダへは一切変更なし。

### 0. 使用量・モデル運用・事前登録ルール

#### 使用量・起動回数（割合のみ）
| 項目 | 開始時 (`quota_start.log`) | 再開時 (`quota_resume_start.log`) | dev 完了後 (`quota_after_dev.log`) | 終了時 (`quota_after_test_b2.log`) |
|---|---|---|---|---|
| Gemini Models Weekly Remaining | 33% | 23% | 21% | **18%** |
| Gemini Models 5h Remaining | 95% | 95% | 87% | **79%** |
| Claude & GPT (agy経由) | 0% / disabled | 0% / disabled | 0% / disabled | **0% / disabled** |
| Claude Code CLI (`claude 2.1.328`) | 直経由利用可（割合コマンドなし） | 同左 | 同左 | 同左 |

- **agy (`gemini-4-hydrogen-medium`) 直列起動回数**: 完了 10 回（`seq=1..10`）＋中断 1 回（`dev_b3` 12/32f で中断）＝ **計 11 回**（`C:\Users\Aokki\accuracy_stage0_work\run_log.jsonl`）。
  - `seq=1`: 項目1 ハーネス実装（`tools/track_coverage.py`, `tests/test_accuracy_stage0.py`）
  - `seq=2, 3`: H43 Vision 校正下書き（22f + 21f = 43f）
  - `seq=4, 5` + 中断 + `seq=7, 8`: `dev` Vision 下書き（33f + 33f + 12f中断 + 残20f + 32f = 130f）
  - `seq=6`: 項目1 `require_in_valid` 修正＋テスト追加
  - `seq=9, 10`: `test_sealed` Vision 下書き（40f + 40f = 80f）
- **Claude Code CLI 直経由**:
  - 設計相談: `claude -p --model opus`（`opus_design_out.txt`）
  - 差分レビュー: `claude -p --model sonnet`（後述）
- **オーケストレーター（Antigravity Gemini 4 Neon）分担**: 設計相談とりまとめ、バッチ分割・統合、確認パッケージ生成、`run_stage0_eval.py` 監査・スポットチェック、YOLO PoC 凍結検証、指示書・BACKLOG 更新、テスト・コミット・レビュー手配。

#### Opus 事前登録ルール（数値を見る前の固定事項）
1. **統一距離許容 `tol`**: 全項目で **`tol = 1.0D`**（`D = icon_frac * H`、各マップ実測 `icon_frac`、未登録時 `fr["icon_frac"]`→`0.058`）を主基準とし、PoC 比較のみ r1 継承の `tol = 1.5D` を併記する。
2. **`dev` / `test` 分割と `test` 性質**: 試合単位で `dev = {754733 (Split), 754737 (Haven, Lotus, Sunset)}` / `test = {754742 (Ascent, Summit)}` に分割（Opus 承認済み）。`test` は `dev` に無い 2 マップから成る「未見マップ汎化テスト」である一方、試合 `754742` 自体は過去の `det-quality-r2` 25R/V60 で既視である点を正直に記録する。
3. **`test` のばらつき推定と合否基準（事前登録）**: `test` は 9 ラウンドしかないため、段階1以降で `test` を評価する際はフレーム単位ではなく**ラウンド単位ブートストラップ（9 ラウンド）**で 95% CI を算出する。合否判定は (a) `dev` で主 KPI（CL-Recall / CL-Precision）が改善し、(b) `test` で悪化が無いこと（ラウンド単位ブートストラップ 95% CI で有意な悪化を示さないこと）を必須とする。
4. **FP スコア境界 δ**: FP 区分②の境界は測定前に **`δ = 0.05`**（`thr + 0.05 = 0.58 + 0.05 = 0.63`）へ固定。

---

### 1. 項目1：新 KPI「正しく位置づけられた率」の実装と現在地

- **実装場所**:
  - [tools/track_coverage.py](file:///C:/Users/Aokki/programing/vr-accuracy-stage0-r1/tools/track_coverage.py): `wilson_ci`, `match_localized`（Pass1 同一 ID ハンガリアン 1 対 1 最小総距離 + Pass2 位置一致 swap 検出）, `evaluate_localized(..., require_in_valid=...)`, `_print_localized_table`, CLI オプション `--gt`, `--gt-tol-d` (既定 `1.0`), `--gt-confirmed-only`。`--gt` 未指定時は従来 JSON スキーマ完全互換。
  - [tests/test_accuracy_stage0.py](file:///C:/Users/Aokki/programing/vr-accuracy-stage0-r1/tests/test_accuracy_stage0.py): `wilson_ci` / `match_localized` / `evaluate_localized` / `require_in_valid` / CLI 統合の単体・統合テスト。
  - 評価スクリプト（作業フォルダ）: `C:\Users\Aokki\accuracy_stage0_work\run_stage0_eval.py`（集計結果 `stage0_eval_results.json`）。

#### (a) 従来の 3 点セット＋可視カバー率（25 ラウンド、分母 7,433 選手×秒）
`python tools/track_coverage.py --data C:\Users\Aokki\det_quality_r2_work\runs\reapply_final --gt C:\Users\Aokki\accuracy_stage0_work\h43_human_confirmed.json --gt-tol-d 1.0 --gt-confirmed-only --visible` の出力:

| 条件 | denom | det% | any% | whole | start | mid | end | vis_0.5 det% / any% | vis_1.0 det% / any% |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `base` (`730bf54`) | 7,433 | 77.4% | 92.3% | 256 | 160 | 57 | 96 | 83.6% / 97.2% | 85.9% / 97.7% |
| `new(config)` (現行) | 7,433 | **77.92%** (5,792) | **96.69%** (7,187) | **0** | **0** | 101 | 145 | **83.79% / 98.68%** | **86.05% / 98.79%** |
| `saved` | 7,433 | 74.7% | 92.0% | 64 | 216 | 185 | 126 | 82.7% / 100.0% | 84.8% / 100.0% |

#### (b) 新 KPI「正しく位置づけられた率（CL-Recall / CL-Precision）」現在地（`tol=1.0D`、Wilson 95% CI）
※ 人間確定済み GT（**正式値**）と未確認 Vision 下書き GT（**暫定参考値**）を厳密に分離して記載する。

| 対象データセット | 区分 | 段階 | フレーム | n_gt | n_pred | TP | Swap | CL-Recall (±95%CI) | CL-Precision (±95%CI) | Pos-Recall | Pos-Precision |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **H43** (Sunset40+Split3) | **人間確定** | Raw (`AG.match`) | 43/43 | 320 | 267 | 254 | 1 | **79.38% ±4.42pt** [74.61, 83.45] | **95.13% ±2.64pt** [91.85, 97.13] | 79.69% | 95.51% |
| **H43 25R重複** (Sunset) | **人間確定** | Track (`reapply_final`) | 5/43 (`skip=38`) | 42 | 40 | 35 | 0 | **83.33% ±11.14pt** [69.40, 91.68] | **87.50% ±10.33pt** [73.89, 94.54] | 83.33% | 87.50% |
| *dev 130f* (参考)* | *未確認下書き* | *Raw (`AG.match`)* | *130* | *1,099* | *887* | *623* | *172* | *56.69% ±2.92pt* [53.74, 59.59] | *70.24% ±3.00pt* [67.15, 73.15] | *72.34%* | *89.63%* |
| *dev 130f* (参考)* | *未確認下書き* | *Track (`reapply_final`)* | *130* | *1,099* | *1,110* | *761* | *169* | *69.24% ±2.72pt* [66.45, 71.90] | *68.56% ±2.73pt* [65.77, 71.22] | *84.62%* | *83.78%* |

*\* 注: `dev 130f` の `is_human_confirmed` は `false`。下記 §2 の H43 校正で Vision 下書きには約 18.2% の ID swap 誤差が含まれるため、特に `CL-Recall/Prec` と `Swap` は青木確認前の暫定参考値（位置ベース `Pos-R 84.62% / Pos-P 83.78%` は概ね安定）。*

---

### 2. 項目2：人間確定 GT の拡大・分割・確認パッケージ・Vision 精度・不足分

#### (a) 分割・層化と下書き規模（`is_human_confirmed: false` で厳密分離）
- **生成手法**: `gemini-4-hydrogen-medium` に検出器出力を一切描かない生ミニマップ比較シート＋30/30実エージェント見本（`det_quality_r2_work\agent_icons`）を提示してブラインド下書きを作成（全バッチ `validate_stage0_gt.py` エラー 0 件）。

| 分割 | 状態 | 試合ID | マップ内訳 (f) | フレーム | 配置数 (下書き/期待) | uncertain | 重なり場面 | Weak3 配置 (C / O / N) | 所在 |
|---|---|---|---|---:|---:|---:|---:|---|---|
| **H43** (既存) | **人間確定 (`true`)** | 754737, 754733 | Sunset 40, Split 3 | 43 | **320** | — | — | 62 / 61 / 55 | `C:\Users\Aokki\accuracy_stage0_work\h43_human_confirmed.json` |
| **dev** (新規) | 未確認下書き (`false`) | 754737, 754733 | Split 40, Haven 35, Lotus 35, Sunset 20 | 130 | **1,099** (期待 1,162) | 67 | **77f (59.2%)** | 134 / 178 / 161 | `C:\Users\Aokki\accuracy_stage0_work\draft_gt_dev.json` |
| **test_sealed** (新規) | 未確認下書き (`false`, **封印**) | 754742 | Ascent 40, Summit 40 | 80 | **726** (期待 764) | 43 | **55f (68.8%)** | 80f 全枠に Weak3 生存 | `C:\Users\Aokki\accuracy_stage0_work\test_sealed\draft_gt_test.json` |
| **合計枠** | 確定 43f + 下書き 210f | 3試合 | **全6マップ** | **253** | **2,145** | 110 | 新規 **132/210f (62.9%)** | — | manifest: `split_manifest.json` (test sha256 固定済み) |

- その他層化タグ（新規 210f 計、`split_manifest.json`）: `weak3_alive_frames=208`、`weak3_miss_frames=163`、`low_score_frames=130`、`smoke_window_frames=146`、`map_edge_frames=143`。V60 との重複 25f、H43 Sunset 5f との重複 0f。
- `dev` confidence 分布: `high=851, medium=212, low=36`。`test_sealed` (`test_b1`+`test_b2`): `high=637, medium=80, low=9`。

#### (b) 青木確認パッケージ
- `dev` 確認用 HTML（Vision 下書きのみ、検出器出力なし）: `C:\Users\Aokki\accuracy_stage0_work\confirm_gt_dev.html`（130f）＋一覧シート `C:\Users\Aokki\accuracy_stage0_work\confirm_sheets\dev_sheet_01..11.png`（11枚）
- `test` 確認用 HTML（Vision 下書きのみ、検出器出力なし）: `C:\Users\Aokki\accuracy_stage0_work\test_sealed\confirm_gt_test.html`（80f）
- 青木が確認後エクスポートした JSON のみが `is_human_confirmed: true` となり、`python C:\Users\Aokki\accuracy_stage0_work\run_stage0_eval.py --gt <confirmed.json> --confirmed-only` で正式集計に反映される設計。

#### (c) Vision 下書き精度実測（H43 43f・320配置 vs `draft_gt_h43.json` 291予測・17保留）
`C:\Users\Aokki\accuracy_stage0_work\eval_vision_vs_human.py`（出力 `vision_vs_human_h43.json`）:
- **`tol=1.0D`**: `ID-R 70.00% ±5.00pt (224/320)`, `ID-P 76.98% ±4.82pt (224/291)`, `Pos-R 86.56% ±3.74pt (277/320)`, `Pos-P 95.19% ±2.51pt (277/291)`, TP 位置誤差: mean `0.2567D` / median `0.2128D` / p90 `0.4464D` (norm mean `0.0110`), swap `53` 件 (18.2%)。
  - 確信度別 (`tol=1.0D` ID-P / Pos-P): `high` (238件) `79.83% / 97.06%`, `medium` (49件) `67.35% / 85.71%`, `low` (4件) `25.00% / 100.00%`。
- **`tol=1.5D`**: `ID-R 72.50% (232/320)`, `ID-P 79.73% (232/291)`, `Pos-R 89.06% (285/320)`, `Pos-P 97.94% (285/291)` (`high` Pos-P `99.58%`)。

#### (d) 人間確認の不足分（止まる条件の明記）
- 現時点の人間確定済み GT（`is_human_confirmed: true`）: **43 フレーム・320 配置**（H43 Raw CL-R 半幅 **±4.42pt**、25R重複 Track 5f/42p で **±11.14pt**）。
- 目標（主要 KPI の 95% Wilson CI 半幅 **±2.0pt 以内**）に必要な配置数 `ceil(1.96^2 * p * (1-p) / 0.02^2)`:
  - `p=79.38%` (H43 Raw) 基準: 必要 **1,573 配置** → **不足 1,253 配置**（`1,573 - 320`）。
  - `p=69.24%` (dev Track 暫定) 基準: 必要 **2,046 配置** → 対 H43 320 配置で **不足 1,726 配置**、対 25R重複 Track 42 配置で **不足 2,004 配置**。
- **青木確認待ち（生成済み）**: `dev` **130 フレーム（1,099 下書き配置）** ＋ `test_sealed` **80 フレーム（726 下書き配置）** ＝ **計 210 フレーム（1,825 下書き配置）**。全 253f (`320 + 1,099 + 726 = 2,145` 配置) が確定すれば全体で `2,046` 配置に到達する（ただし `test_sealed` は改善判定専用に封じるため、H43＋dev の合計 `320 + 1,099 = 1,419` 配置・25R重複 Track 基準では `42 + 1,099 = 1,141` 配置となり、dev 側単体で `2,046` 配置に達するにはさらに **`627` 配置** (`2,046 - 1,419`)、25R Track 基準では **`905` 配置** (`2,046 - 1,141`) の追加フレームが必要）。**本ランでは下書きを確定扱いにせず、不足分を明記して青木確認待ちで停止する。**

---

### 3. 項目3：原因監査（7分類 100% MECE）・Track Precision 損失・秒内フレーム数

#### (a) 機械的 7 分類 MECE 規則（Opus 承認済み・未分類 0 件 assert 検証済み）
`run_stage0_eval.py` により `AG.match` の debug 出力・pre-NMS プローブ（`cand_nms=0.0, thr=0.15`、自チーム色または yellow 限定）・`TR.build(..., interp_kind=...)` を再実行して分類（`reapply_final` `saved_found` との診断再実行一致率: **項目単位 869/887 = 97.97%**、フレーム完全一致 113/130 = 86.92%、最終集計の Raw/Track 比較自体は `reapply_final` の保存 `found` を直接使用）。

- **FN（分母 = `swap + fn`、上から最初の該当が主分類）**: ① `⑤` raw `found` 内に同一 ID が `tol` 以内（`anchor_teams`, `death_grace`, `drop_early_enemy`, `drop_lone_weak`, `chain_and_jumps_or_outlier`）→ ② `⑦` raw に無く最終軌跡に合成点 (`interp`) があり `tol` 外 → ③ `⑥` raw `found` に別 ID 点が `tol` 以内かつその点が自身の GT と未マッチ → ④ `④` `static` 除外 → ⑤ `③` `cap` / `exclusive` / `cand_nms` → ⑥ `②` `filled` / `flat` / `thr` / `bg` / `margin` / `neg`（実行順で最初の段）→ ⑦ `①` pre-NMS プローブでも自チーム色候補なし。
- **FP（分母 = `swap + fp`、上から最初の該当が主分類）**: ① `⑦` `src == "interp"` → ② `⑤` `src != "interp"` かつ raw に同一 ID が `tol` 以内に無い → ③ `⑥` `tol` 以内に未マッチの別 ID GT がある → ④ `③` `tol` 以内に他予測の TP がある（重複漏れ）→ ⑤ `④` 静止模様登録位置 `tol` 以内または同ラウンド同位置 FP ≥ 3 回 → ⑥ `②` `score < thr + 0.05 (0.63)` → ⑦ `①` 上記以外の高信頼誤一致。

#### (b) 7分類監査結果（FN・FP 各合計 100%）

| 分類 | H43 Raw確定 FN (`n=66`) | H43 Raw確定 FP (`n=13`) | H43 Track確定(5f) FN (`n=7`) | H43 Track確定(5f) FP (`n=5`) | *dev Track 130f 暫定 FN (`n=338`)* | *dev Track 130f 暫定 FP (`n=349`)* |
|---|---:|---:|---:|---:|---:|---:|
| ① 候補なし | 14 (21.21%) | 4 (30.77%) | 0 (0.00%) | 0 (0.00%) | *36 (10.65%)* | *29 (8.31%)* |
| ② 閾値未満 | 42 (63.64%) | 5 (38.46%) | 1 (14.29%) | 0 (0.00%) | *66 (19.53%)* | *5 (1.43%)* |
| ③ NMS落ち | 9 (13.64%) | 3 (23.08%) | 1 (14.29%) | 0 (0.00%) | *8 (2.37%)* | *10 (2.87%)* |
| ④ 静止模様除外落ち | 0 (0.00%) | 0 (0.00%) | 0 (0.00%) | 0 (0.00%) | *0 (0.00%)* | *13 (3.72%)* |
| ⑤ 追跡ゲート／prior落ち | 0 (0.00%) | 0 (0.00%) | 1 (14.29%) | 0 (0.00%) | *10 (2.96%)* | *0 (0.00%)* |
| ⑥ ID取り違え | 1 (1.52%) | 1 (7.69%) | 0 (0.00%) | 0 (0.00%) | *125 (36.98%)* | *147 (42.12%)* |
| ⑦ 補間・後埋めの位置ずれ | 0 (0.00%) | 0 (0.00%) | 4 (57.14%) | 5 (100.00%) | *93 (27.51%)* | *145 (41.55%)* |
| **合計（端数丸め前100%）** | **66 (100.01%)** | **13 (100.00%)** | **7 (100.01%)** | **5 (100.00%)** | ***338 (100.00%)*** | ***349 (100.00%)*** |

- **苦手3体（Weak-3）内訳**:
  - H43 Raw 確定 FN (`46/66` が Weak-3): Chamber 17 (`①5, ②10, ③1, ⑥1`), Omen 17 (`①5, ②8, ③4`), Neon 12 (`①1, ②9, ③2`)。② 閾値未満（`thr` / `flat`）と ① 候補なし・③ NMS が主因。
  - *dev Track 暫定 FN*: Chamber 39 (`①3, ②14, ⑤2, ⑥9, ⑦11`), Neon 62 (`①1, ②20, ③1, ⑤2, ⑥18, ⑦20`), Omen 53 (`①10, ②5, ⑤3, ⑥7, ⑦28`)。Omen は ⑦ が突出（28/53）、Neon は ②+⑥+⑦ が均等に多い。
- **目視スポットチェック所見（`C:\Users\Aokki\accuracy_stage0_work\audit_spotcheck.png` 24件）**:
  - `#01–#04, #13–#17` (`haven_r05_t00`): 開幕 0s 時点で既に前線バリア際に並んでいる選手に対し、`backfill` がスポーン重心に合成点を生成したため、実位置 FN とスポーン Ghost FP が対で多発（機械判定 `⑦ backfill` 妥当）。
  - `#05, #19` (`haven_r05_t02` T1 Chamber): 生画像・raw に明確な顔アイコンがあるが `TR.build` の `5:drop_lone_weak` で落ち、直後が `backfill` Ghost 化（機械判定 `⑤ drop_lone_weak` 妥当）。
  - `#12` (`haven_r05_t12` T2 Yoru): 赤枠アイコン2体強重複で `3:cand_nms` 落ち（妥当）。`#20`: 高信頼誤一致（`1:high_conf_fp_0.67`、妥当）。

#### (c) Track Precision 損失の内訳（`tol=1.0D`、および `tol=1.5D` 参考）
**H43 5f 確定（`tol=1.0D`, `total_pred=40`, Pos損失 `12.50pt` = 5/40）**:
- `det`: 30件 (割合 `75.00%`), Ghost 0件 (`0.00%`) → **0.00pt**
- `interp:backfill`: 4件 (`10.00%`), Ghost 4件 (`100.00%`) → **10.00pt**
- `interp:hold`: 2件 (`5.00%`), Ghost 1件 (`50.00%`) → **2.50pt**
- `interp:interp_between`: 3件 (`7.50%`), Ghost 0件 → **0.00pt**、`tp`: 1件 → **0.00pt**

**dev 130f 暫定参考（`tol=1.0D`, `total_pred=1,110`, Pos損失 `16.22pt` = 180/1,110、CL損失 `31.44pt`）**:

| `src` / `interp_kind` 種別 | 件数 | 割合 (%) | TP | Swap | Ghost | Ghost率 (%) | Pos損失寄与 (pt) | CL損失寄与 (pt) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `det` | 816 | 73.51% | 613 | 145 | 58 | 7.11% | **5.23pt** | 18.29pt |
| `interp:backfill` | 54 | 4.86% | 1 | 0 | 53 | **98.15%** | **4.77pt** | 4.77pt |
| `interp:interp_between` | 180 | 16.22% | 113 | 22 | 45 | 25.00% | **4.05pt** | 6.04pt |
| `interp:hold` | 59 | 5.32% | 34 | 1 | 24 | 40.68% | **2.16pt** | 2.25pt |
| `tp` | 1 | 0.09% | 0 | 1 | 0 | 0.00% | 0.00pt | 0.09pt |
| **合計** | **1,110** | **100.00%** | **761** | **169** | **180** | **16.22%** | **16.22pt** | **31.44pt** |

- （`tol=1.5D` 参考）dev Pos損失 `13.24pt` = `det` `4.14pt` (`5.64%`) + `backfill` `4.41pt` (`90.74%`) + `interp_between` `3.42pt` (`21.11%`) + `hold` `1.26pt` (`23.73%`)。**補間・後埋め由来合計は `tol=1.0D` で `10.99pt`（Pos損失の 67.8%）**、`backfill` 単体 Ghost 率は **98.15% (`53/54`)**。

#### (d) 秒内フレーム数の確認結果
- 動画読み込み: `config/default.yaml` L24 `video.fps: 2`（2fps でデコード）。L25 `video.minimap_every: 1.0`（1.0fps でミニマップ保存）。
- 本番点検出・ゾーン集計: `config/default.yaml` L92 `tactics.sample_seconds: 5` / `vreplay/tactics.py` L454（**5秒ごと = 0.2fps**）。
- 本番エージェント追跡 (`vreplay/tactics.py` L505, L534-551, L1878-1960 / `vreplay/track.py` L45 `BUILD_EVERY = 5.0`):
  - `config/default.yaml` L102 `tactics.track_every: 5`（**5秒ごと = 0.2fps** の `keep_trk`）＋ 節目 `MARKS`（5時刻、`tactics.py` L543-551）の前後 ±2.0s 以内から最大3枚（`keep`）。
  - 時系列 2 周目照合: `config/default.yaml` L156-163 `tactics.agent_temporal.enabled: false`（本番既定 OFF。`build_detections.py --temporal` では `window: 2.5` 有効）。
- 25R 検証ハーネス（`det_quality_r2_work/runs/reapply_final`・`tools/track_coverage.py`）: `every=1.0`（**1.0fps**、ラウンド `0..31s` の 32 フレーム）。

---

### 4. 項目4：分岐判定の材料

- Opus 分岐基準: **追跡側（⑤+⑥+⑦）> 40% → 段階1（追跡の即効策）を厚く** ／ **検出側（①+②）> 60% → 段階2（検出器）を前倒し**。

| 対象 | FN 総数 | 追跡側 ⑤+⑥+⑦ | 検出側 ①+② | 抑制側 ③+④ | 基準との照合 |
|---|---:|---:|---:|---:|---|
| H43 Track (確定 5f) | 7 | **5 (71.43%)** | 1 (14.29%) | 1 (14.29%) | 追跡側 > 40%（該当・ただし n=7 極小） |
| *dev Track (暫定参考 130f)* | 338 | **228 (67.46%)** (⑤10, ⑥125, ⑦93) | 102 (30.18%) (①36, ②66) | 8 (2.37%) | **追跡側 > 40% に該当** |
| H43 Raw (参考：前段単体 43f) | 66 | 1 (1.52%) (⑥1) | **56 (84.85%)** (①14, ②42) | 9 (13.64%) | Raw 単体では ①+② が 84.85% |

- **解釈上の注記（判定材料）**: Track 出力段階の FN では ⑤〜⑦ が **67.46%〜71.43%**（40% 超）かつ Track Pos Precision 損失の **67.8% (10.99/16.22pt)** が補間・後埋め由来であるため、Opus 基準上は **「段階1（追跡・後埋め・補間の即効策）を厚く」** 側に該当する。ただし dev の ⑥ (36.98%) には未確認 Vision 下書き由来の ID 誤りが含まれており、Raw 段階の純粋な検出漏れ（①+②）も小さくないため、**最終決定は青木の dev GT 確定および窓口判断に委ねる**。

---

### 5. 項目5：`minimap-yolo-poc` の棚卸し＋実測＋資産目録＋凍結

#### (a) 棚卸し結果（`C:\Users\Aokki\accuracy_stage0_work\audit_yolo_poc.py` → `yolo_poc_audit.json`）
対象: `C:\Users\Aokki\programing\vr-merge-a` 旧ブランチ `task/minimap-yolo-poc`（先端 `223d9ab`、main 比 4 コミット・ツール 4 ファイル追加のみ）。

1. **ラベルの出どころとリーク検査**:
   - 注釈 JSON 2 本（`G:\マイドライブ\valorant-replay\_yolo_poc\minimap_yolo_3cls_20261120_0138.json` 53/53完了・試合 `754732/754734/754736/754737/754739/754743`、`0226.json` 106/112完了・試合 `754734/754735/754738/754739/777943`）および 3 つのデータセット（`dataset`, `dataset_v3_unseen_map`, `dataset_v3_allmaps`）と後継 `expanded_ds_20261127.zip` を、H43 (43f)＋25R (800f) 全フレームと 16×16 MSE<25 で照合 → **全件 0 件一致（リークなし、人間確定 GT 未使用）**。
2. **クラス設計**: `0: agent`, `1: smoke_dome`, `2: ability_other`（3 クラス、キャラ識別は後段の顔照合に委ねる 2 段階構成）。
3. **入力解像度・小物体対策**: `exp_3cls_v1` は `imgsz=320` (`yolo11n.pt`)、`v2` / `v3` で `imgsz=640` へ拡大し `mask_outside=True`（ミニマップ外黒塗り）・回転/反転無効（`degrees=0, fliplr=0, flipud=0`）を適用。
4. **合成データ**: なし（実ミニマップフレームのみ）。
5. **評価方法**: Colab 上の `ultralytics` `best_model.val()` による YOLO bbox mAP/P/R のみで、現行 `track_coverage.py` / `agents_blind_eval.py` ハーネスで測った実績は PoC 時点では無し。
6. **CUDA 依存**: 学習は Colab T4 GPU (`ultralytics`) 依存。推論は後継タスクで ONNX (`vreplay/yolo_onnx.py` + `onnxruntime`) により CPU 推論可能化。
7. **学習済み重みの有無と所在・外部記録**:
   - PoC `.pt` 4 本（すべて `G:\マイドライブ\valorant-replay\_yolo_poc\runs\*\weights\best.pt`、**ローカル環境には `ultralytics` が無く追加禁止のため未実行。以下は Colab 生成 `eval_summary.json` の外部記録引用・再現未検証**）：
     - `exp_3cls_v1` (`yolo11n`, `imgsz=320`): `eval_summary` sha256 `2cb1ca25...` / `best.pt` sha256 `97a47583...` (5.47MB) — Val 13f (Haven/Split) agent `P=0.5944, R=0.8938, F1=0.7140`
     - `exp_3cls_v2` (`yolo11n`, `imgsz=640`): `eval_summary` sha256 `e5dfcb4d...` / `best.pt` sha256 `ab676077...` (5.51MB) — Val 45f (Haven/Split) agent `P=0.8665, R=0.8306, F1=0.8482 (best_F1=0.8529)`
     - `exp_3cls_v3_allmaps` (`yolo11s`, `imgsz=640`): `eval_summary` sha256 `67dbdf96...` / `best.pt` sha256 `a3489ed5...` (19.19MB) — Val 52f (全7マップ) agent `P=0.8073, R=0.8795, F1=0.8418 (best_F1=0.8739)`
     - `exp_3cls_v3_unseen_map` (`yolo11s`, `imgsz=640`): `eval_summary` sha256 `b2d2241e...` / `best.pt` sha256 `311fa68d...` (19.19MB) — Val 45f (未見 Haven/Split) agent `P=0.7614, R=0.8590, F1=0.8073 (best_F1=0.8375)`
   - 後継 ONNX モデル: `G:\マイドライブ\valorant-replay\minimap_yolo_640.onnx` (10.67MB, sha256 `4d0bf6afcf342c4aef1820870bc51f1ae8fec6db24798c27145d0715053f7268`, 2026-11-28)。

#### (b) 実測結果：後継 ONNX (`minimap_yolo_640.onnx`：後継成果物・参考値) vs テンプレート照合（同条件並列比較）
`C:\Users\Aokki\accuracy_stage0_work\eval_yolo_vs_template.py`（出力 `yolo_vs_template_results.json`）。※ `minimap_yolo_640.onnx` は **「後継の成果物による参考値」**（V60/H43/25R とリーク 0 確認済み）。r1 記録の `56.0%` は本スクリプトの `B_020_only`（`partial_overlap 65/116=56.03%`＋`heavy_overlap 6/11=54.55%`＝計 `71/127 = 55.91%`、`tol=1.5D`）と同一母数・同一条件の丸め差。CPU 推論速度: mean `37.33ms` / median `36.98ms` / p90 `38.72ms` per frame。

| 手法（出典区分） | V60 tol=1.5D Overall Pos-R / Pos-P | V60 1.5D 重なり計 (partial+heavy, n=127) | V60 1.5D heavy (n=11) | V60 1.5D clear (n=388) | V60 tol=1.0D 重なり計 (n=127) | H43 tol=1.0D Pos-R / Pos-P |
|---|---:|---:|---:|---:|---:|---:|
| テンプレート R1 (`B_020_only`, 2-pass) | 74.86% / 87.05% | **55.91%** (71/127) | 54.55% (6/11) | 81.44% | 53.54% (68/127) | 48.75% / 98.11% (`meta`) |
| テンプレート 現行 (`reapply_final`, 2-pass) | 76.39% / 91.28% | **55.91%** (71/127) *(pos-only 57.48%)* | 36.36% (4/11) | 83.51% | 56.69% (72/127) | — |
| **後継 ONNX `conf=0.15` (`mask`, 参考値)** | **92.51% / 96.40%** | **77.95%** (99/127) | **72.73%** (8/11) | **97.42%** | **77.17%** (98/127) | **94.69% / 95.58%** |
| 後継 ONNX `conf=0.25` (`mask`, 参考値) | 91.75% / 96.76% | 75.59% (96/127) | 63.64% (7/11) | 97.16% | 74.80% (95/127) | 94.69% / 97.12% |
| PoC `.pt` 4本 (`_yolo_poc/runs/*`) | ローカル未実行（`ultralytics` 無し） | — | — | — | — | — |

#### (c) 資産目録
- **注釈ツール・学習基盤（凍結アーカイブ内）**: `vr-merge-a` タグ `archive/minimap-yolo-poc-20261205` 配下 `tools/minimap_yolo_annotate.py`（半自動3クラスHTML＋`--mask-outside`＋batch分割）, `tools/minimap_yolo_train_colab.py`, `tests/test_minimap_yolo_tools.py`
- **注釈・データセット（Drive）**: `G:\マイドライブ\valorant-replay\_yolo_poc\minimap_yolo_3cls_20261120_{0138,0226}.json`（計 159 完了フレーム）, `dataset*` 3種, 後継 `G:\マイドライブ\valorant-replay\expanded_ds_20261127.zip`
- **学習済み重み・推論モジュール**: Colab PoC `.pt` 4本 (`_yolo_poc\runs\exp_3cls_{v1,v2,v3_allmaps,v3_unseen_map}\weights\best.pt`), 後継 ONNX (`G:\マイドライブ\valorant-replay\minimap_yolo_640.onnx`) ＋ 本番統合コード `vreplay/yolo_onnx.py`
- **知見**: `imgsz=640`＋ミニマップ外黒塗りマスク＋回転/反転オフにより、ONNX 後継では V60 `clear` `81.4%→97.4%`・重なり `55.9%→78.0%` と大幅改善のポテンシャルを確認（ただし ID 識別は後段照合依存）。

#### (d) 凍結実施記録
- 対象リポジトリ: `C:\Users\Aokki\programing\vr-merge-a`
- 作成ローカルタグ: `archive/minimap-yolo-poc-20261205` → `223d9ab7f95b02626118c5439b6c83b0414463c9`（`git rev-parse --verify` で一致確認済み）
- ローカルブランチ `task/minimap-yolo-poc`: **削除済み**（`git branch --list '*yolo*'` 空、`show-ref` に存在せず）
- チェックアウト状態: `main` (`2f4ce82`)、working tree clean。**タグ・ブランチとも push 未実施**。

---

### 6. テスト結果・レビュー結果

- **対象テスト**: `python -m pytest -x -q tests/test_track_coverage_r1.py tests/test_track_measure_r1.py tests/test_det_quality_r2.py tests/test_accuracy_stage0.py` → **49 passed in 2.40s**（うち新規 `tests/test_accuracy_stage0.py` 6件全パス）
- **全体テスト (`python -m pytest -q`)**: **`16 failed, 624 passed, 1 skipped, 9 warnings in 353.31s`**（ログ: `C:\Users\Aokki\accuracy_stage0_work\pytest_full.log`）。
  - 失敗 16 件の内訳: `test_batch.py`×2 (`test_batch_processes_once_then_skips`, `test_batch_removes_all_video_parts`), `test_e2e_video.py`×1 (`test_analyze_video_on_real_hud`), `test_layout.py`×1 (`test_riot_scores_not_mixed_with_seed`), `test_light_import.py`×1 (`test_upsert_only_runs_with_workflow_packages_only`), `test_outputs.py`×4 (`test_pipeline_no_video`, `test_pipeline_upsert_only`, `test_pipeline_parallel_maps_over_several_days`, `test_failed_map_is_retried_without_force`), `test_tier1.py`×1 (`test_batch_ids_and_dry_run`), `test_video_cache.py`×4 (`test_resolve_cookies`, `test_fetch_saves_to_cache`, `test_low_resolution_retries_other_method`, `test_low_resolution_fails_map`), `test_warehouse_drive.py`×2 (`test_drive_db_is_written_back_atomically`, `test_broken_db_is_moved_aside_and_rebuilt`)。
  - `7d865bc` ベースライン（618 passed・16 failed・1 skipped）と失敗集合が完全一致し、新規失敗 0 件・通過数 +6 件（618→624）。
- **Claude Code Sonnet レビュー（直経由、`claude -p --model sonnet --tools Read`）**: **2周目 (2/3) で「マージしてよい」（必ず直すこと：なし）を取得**。
  - 1周目（`review_out_r1.txt`）: 外部作業フォルダ上の差分ファイル読取権限不足により判定保留、指示書記載3点（不足算出式・PoC丸め差・見出し注記）を `47439e2` で修正。
  - 2周目（`review_out_r2.txt`）: `git diff 7d865bc..HEAD` 全文（`review_diff_r2.txt`）を確認し、スコープ遵守・`vreplay/` 無変更・後方互換・Wilson CI・`match_localized`・`evaluate_localized`（`confirmed_only` / `require_in_valid`）・秘密情報なし・数値整合を確認のうえ **「マージしてよい」** 判定を取得（できれば直すこととしてテストエッジケース追加案等の任意提案のみ）。push・PR・マージ未実施。
