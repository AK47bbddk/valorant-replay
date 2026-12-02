# タスク指示書：split の openings からの除外（openings-split-phase）

- **タスクID / ブランチ**: `openings-split-phase` / `task/openings-split-phase`
- **作成日**: 2026-12-02
- **ベース**: `main` (`7f98388`)

## 背景・目的

### 青木の決定（2026-12-02、対話で確定）

- **スプリットの定義**: 2方向から同じサイトを挟む形。言い換えとして、サイトのメインチョークポイント以外からの経路でも入る場合がスプリット。別レーンにいるだけでは足りず、その別経路から実際に入ることが要る。
- **フェーズの違い**: スプリットはエントリーの形のラベルで、序盤配置（openings）のラベルとはフェーズが違う。
- **個別判定**:
  - Abyss r15（`754741_2`）= MIDデフォルトからのエントリーがBスプリットの形（序盤はミッドデフォルト）。
  - Haven r06（`754736_3`）= 挟む先はCサイト（Cスプリット）。
  - Haven r12（`754736_3`）= Cデフォルト（スモーク＋オーブテイクの配置、挟む形ではない）。
- **決定**: ラベル訂正を反映し、`split` を `openings` から外す。

### ラベル訂正の実施記録

- 窓口（Muse）が `C:\Users\Aokki\barrier_v2_data\labels\openings_batch3_check_haven.json` の `754736_3_Haven_r12` の `attack` を `Cスプリット` → `Cデフォルト` に変更済み。
- バックアップは `labels\backup_20261202\openings_batch3_check_haven.json`。差分は当該1フィールドのみと検証済み。
- 評価データに残る `split` 正解は2件（Abyss r15 `Bスプリット`、Haven r06 `Cスプリット`）。

### 窓口の見立て（基準線）

- ラベル訂正後の従来コードでは `128/156`。
- `split` 正解2件を除外すると分母154で `128/154 = 83.1%` が基準線。

## 触ってよいファイル

- `vreplay/openings.py`
- `tools/openings_eval.py`
- `tests/test_openings.py`
- `docs/tasks/openings-split-phase.md`
- `docs/BACKLOG.md`
- `PROMPT.md`（openings該当節のみ、該当節がある場合のみ）

## 変更内容

1. `vreplay/openings.py`:
   - `classify_attack` が類型 `split` を返さないようにする。従来 `split` になったケースは `default` のレーン判定（`_default_lane` 等の既存経路）へ落とす。
   - `composite` の opt-in 動作（`prm.composite=True` かつ `_split` が `composite` を返す場合）は従来どおり維持する。
   - `classify_attack` の docstring の類型一覧から `split` を外す。`_split` 関数自体は `composite` 用に残す。
2. `tools/openings_eval.py`:
   - `summarize` で、正解類型が `split` のラウンドを攻撃一致率の集計（全体 `attack`・`batch3`・`barrier_maps_only`・マップ別 `by_map`・類型別 `by_truth_type`・混同 `confusion`・rush系 `rush_recall`）から除外する。
   - 除外件数と対象キーを `summarize` の戻り値に別枠で出す（キー名は `n_split_truth_excluded` と `split_truth_keys` とする。対象キーは `rows` の `key` フィールドを使う）。
   - `rows` への出力自体は残す。
   - `norm_attack` の `split` パースは残す（既存テスト `test_norm_attack_labels` の `split` 期待値は維持）。
   - 防衛側 `defense` の集計は変更しない。
   - `feature_table` は攻撃類型別の特徴量分布であり一致率ではないので変更しない。
3. `tests/test_openings.py`:
   - (a) スプリット形（2レーンからそれぞれ2人以上が同一サイトへ `window` 内に進入）のラウンドが `classify_attack` で `type=default` になる（`split` にならない）テストを追加する。既存のテストヘルパー（ラウンド構築の仕組み）に合わせて書く。
   - (b) `openings_eval.summarize` が `split` 正解を分母から外し、`n_split_truth_excluded` と `split_truth_keys` を返すテストを追加する。
   - 既存テストが `split` 出力を期待していた場合は、本決定に合わせて修正する（期待値の変更理由を本指示書に記録する）。
4. `PROMPT.md`:
   - `openings` の初動分類の類型に触れた節がある場合だけ、その節を `split` 廃止に合わせて更新する。`hands`／プレイブック側のスプリットという手の概念は別物なので触らない。該当節が無ければ無変更とし、その旨を本指示書に記録する。

## 通すテスト

```powershell
python -m pytest -x -q tests/test_openings.py
python -m pytest -q
```

※ `python -m pytest -q` 全体の失敗は既知の Windows 環境依存5件（`e2e_video`、`layout`、`light_import`、`warehouse_drive` 2件）のみであること。

## 受け入れ条件

- [x] `docs/tasks/openings-split-phase.md` と `docs/BACKLOG.md` を先行コミット済み
- [x] `classify_attack` が `split` を返さず、`composite` の opt-in 動作を維持している
- [x] `openings_eval.summarize` が `split` 正解を攻撃一致率集計から除外し、`n_split_truth_excluded` / `split_truth_keys` を返している
- [x] `tests/test_openings.py` がすべて通る（32 passed）
- [x] `python -m pytest -q` の失敗が既知の Windows 環境依存5件のみである（589 passed、既知5件のみ失敗）
- [x] 実装前・実装後の `python tools/openings_eval.py` 測定結果を記録済み（128/154 = 83.1%）
- [x] 仕様変更がある場合、`PROMPT.md` 該当節を確認・更新済み（該当節なし・無変更）

## 測定記録（`python tools/openings_eval.py --data C:\Users\Aokki\barrier_v2_data`）

### 実装前（従来コード＋訂正後ラベル）

- `n_rounds`: 243、`n_attack_labeled`: 156
- `attack.all`: `v1 = 124/156`, `v2 = 128/156` (82.1%)
- `attack.batch3`: `v1 = 91/117`, `v2 = 93/117`
- `attack.barrier_maps_only`: `v1 = 99/128`, `v2 = 104/128`
- `by_truth_type`:
  - `default`: `v1 = 124/132`, `v2 = 112/132`
  - `rush`: `v1 = 0/19`, `v2 = 13/19`
  - `split`: `v1 = 0/2`, `v2 = 0/2`
  - `wait`: `v1 = 0/3`, `v2 = 3/3`
- `confusion_type_v2`: `default->default: 129`, `default->rush: 2`, `default->wait: 1`, `rush->default: 6`, `rush->rush: 13`, `split->default: 2`, `wait->wait: 3`

### 実装後（split 廃止＋評価集計除外）

- `n_rounds`: 243、`n_attack_labeled`: 154
- `n_split_truth_excluded`: 2
- `split_truth_keys`: `["754741_2_Abyss_r15", "754736_3_Haven_r06"]`
- `attack.all`: `v1 = 124/154`, `v2 = 128/154` (**83.1%**, 基準線 128/154=83.1% と一致・差分なし)
- `attack.batch3`: `v1 = 91/115`, `v2 = 93/115`
- `attack.barrier_maps_only`: `v1 = 99/126`, `v2 = 104/126`
- `by_truth_type`:
  - `default`: `v1 = 124/132`, `v2 = 112/132`
  - `rush`: `v1 = 0/19`, `v2 = 13/19`
  - `wait`: `v1 = 0/3`, `v2 = 3/3`
- `confusion_type_v2`: `default->default: 129`, `default->rush: 2`, `default->wait: 1`, `rush->default: 6`, `rush->rush: 13`, `wait->wait: 3`
- `defense`・`features_by_truth_type`: 実装前と同一。

## 作業メモ・テスト期待値変更理由・`PROMPT.md` 確認結果

- **既存テスト**: `tests/test_openings.py` の既存テストに `classify_attack` からの `split` 出力を期待するものは無かった（`test_norm_attack_labels` の `E.norm_attack("Cスプリット") == ("split", frozenset({"C"}))` はパース維持のためそのまま）。
- **追加テスト**:
  - `test_split_shape_falls_back_to_default`: 2 レーン（A・B）から各 2 人が `window_t` 以内に B サイトへ進入するラウンド（`_split` が `("split", ["B"])` を返す入力）で、`classify_round` が `composite=False`/`True` ともに `type="default"` を返すことを確認。
  - `test_summarize_excludes_split_truth`: `summarize` が `split` 正解を分母・`by_truth_type`・`by_map`・`confusion_type_v2` 等から除外し、`n_split_truth_excluded` と `split_truth_keys` を返すことを確認。
- **`PROMPT.md` 確認結果**: `PROMPT.md` 内の `スプリット` / `split` の言及はマップ名 `Split` および `hands`／プレイブック側の手（`"B スプリット"` 等）のみであり、`openings` の初動分類の類型に触れた節は存在しなかったため無変更とした。
- **レビュー結果**: Agy 側 Claude Sonnet 5.5 Medium にてレビュー実施。総評「マージ可」、必ず直すことなし、周回 1 回で解消。

## 質問・ブロッカー / 相談票

（なし）
