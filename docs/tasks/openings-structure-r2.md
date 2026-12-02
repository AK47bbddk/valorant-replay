# タスク指示書：初動分類の判定構造改善（openings-structure-r2）

- **タスクID / ブランチ**: `openings-structure-r2` / `task/openings-structure-r2`
- **作成日**: 2026-12-02
- **Argon 相談**: 不可（本指示書に Muse の許可記載なし）

## 背景・目的

- 初動分類 `vreplay/openings.py` の攻撃一致率は PR #20 で 119/156（76.3%）まで改善した。残る不一致は 37 件。
- Argon の第二意見（2026-12-02）では、残り不一致はいずれも閾値ではなく判定構造の問題とされた。本タスクはその構造改善で旧 v1 の 127/156（81.4%）へ近づけることを目的とする。
- 類型別の現状（攻撃156件）: default 113/135、rush 3/15、split 0/3、wait 3/3。

## 最初の作業：不一致37件の内訳の洗い出し

- `python tools/openings_eval.py --data C:/Users/Aokki/barrier_v2_data --out eval_r2_base.json` を実行し、不一致37件をマップ×正解類型×誤判定先で集計して、本指示書の「作業記録」に表で残す。
- 着手は内訳の数字が大きい対象から行う。下記 (a)(b) の両方に着手してよいが、片方で全体が悪化する場合はその変更を外し、採否と数字を記録する。

## 変更内容（着手対象）

### (a) Haven の遅いラッシュ（11〜19秒）の同期性判定

- 現行のラッシュ判定は絶対時刻（rush_t=12秒、サイトコア進入）に依存し、11〜19秒に進入する遅いラッシュを取りこぼしている。
- 絶対時刻ではなく「単一レーンへの初動コミット＋短時間幅での一斉進入（同期性）」で拾う経路を追加する。
- default の誤検出（FP）を増やさないガード条件を最優先にする。

### (b) Ascent の Mid/B 帰属の動的判定

- 静的な座標→レーン割当では Mid と B を原理的に分離できないケースがある。
- 軌跡の遷移先や、他メンバーの確定レーン分布を使って帰属を動的に決める方法を検討・実装する。

## 範囲外

- split の定義変更（正解3件のみで過適合リスクが非常に高く、定義判断は青木の領域のため別途相談する）
- 防衛分類の変更
- `tools/openings_eval.py` の変更
- ラベル埋め込み・個別ラウンド対応などの過適合

## 触ってよいファイル

- `vreplay/openings.py`
- `tests/test_openings.py`
- `docs/tasks/openings-structure-r2.md`（本指示書。作業記録・採否・数字の追記のみ）
- `docs/BACKLOG.md`（ステータス更新のみ）

## 通すテスト

```powershell
python tools/openings_eval.py --data C:/Users/Aokki/barrier_v2_data --out eval_r2.json
python -m pytest -q tests/test_openings.py
python -m pytest -q
```

## 受け入れ条件（完了条件）

- [x] 攻撃一致率が 119/156（76.3%）を上回ること
- [x] default の正解（113件）を減らさないこと（FP 増加で相殺しない）
- [x] 類型別に後退がある場合は、その理由を説明できること
- [x] `tests/test_openings.py` が通ること
- [x] 全テストで既知の Windows 環境依存5件（e2e_video / layout / light_import / warehouse_drive×2）以外の失敗が増えないこと
- [x] 変更は分類ロジックとして説明可能な範囲に限ること（過適合なし）

## 作業記録

### ベースライン確認（`eval_r2_base.json`）

- 攻撃全体: **119/156（76.3%）**
- 類型別: `default` 113/135、`rush` 3/15、`split` 0/3、`wait` 3/3
- マップ別: Abyss 17/23、Ascent 21/28、Haven 14/28、Lotus 3/4、Split 9/10、Summit 24/28、Sunset 31/35
- 不一致 37 件の内訳:

| マップ | 不一致件数 | 内訳（正解類型・レーン → v2 予測類型・レーン） |
|---|---:|---|
| Haven | 14 | `rush(A)→default(A)` 2、`rush(B)→default(Mid)` 5、`split(C)→default(C)` 1、`split(C)→default(Mid)` 1、`default(Mid)→default(C)` 3、`default(C)→default(A)` 1、`default(A)→wait` 1 |
| Ascent | 7 | `default(B)→default(Mid)` 4、`default(B)→default(A)` 1、`default(A)→default(Mid)` 1、`rush(B)→default(B)` 1 |
| Abyss | 6 | `rush(B)→default(B)` 2、`rush(A)→default(A)` 1、`default(A)→rush(A)` 1、`default(Attacker Side)→default(A)` 1、`split(B)→default(Mid)` 1 |
| Summit | 4 | `default(Mid)→default(A)` 3、`default(B+Mid)→default(Mid)` 1 |
| Sunset | 4 | `default(Mid)→default(B)` 2、`default(B+Mid)→default(B)` 1、`rush(A)→default(A)` 1 |
| Split | 1 | `default(A)→rush(A)` 1 |
| Lotus | 1 | `default(A)→default(C)` 1 |

### (a) Haven の遅いラッシュ（11〜19秒）の同期性判定：**不採用**

- 遅いラッシュ（`754736_3_Haven_r05/r07/r09/r20/r21`, `754741_2_Abyss_r08/r18`, `754740_1_Sunset_r09` 等）を単一レーン＋`t_site` / `t_deep` / `t_def` の同期性（`0 < t <= window_t=20s` の範囲で同一サイト/レーンに `n` 人以上が `span` 秒以内に進入）で拾う条件を全 156 件で検証した。
- 検証結果の対応表（`single=False` は全 default 予測対象、`single=True` は `len(_lane_counts(players, 20s)) == 1` の単一レーン限定）：

| 条件（指標・人数・時間幅） | 単一レーン限定 | `rush` 回復数 | `default` 減少数 | 合計一致 | 減少した具体的な `default` ラウンド（→ 誤判定先） |
|---|---:|---:|---:|---:|---|
| `site` `n>=2, span<=2s` | No | +2 | -3 | 120 | `Lotus_r08`（→Cラッシュ）, `754741_2_Abyss_r09`（→Bラッシュ）, `754736_3_Haven_r14`（→Cラッシュ） |
| `site` `n>=2, span<=3s` | No | +2 | -3 | 120 | `Lotus_r08`, `754741_2_Abyss_r09`, `754736_3_Haven_r14` |
| `site` `n>=2, span<=4s` | No | +3 | -3 | 121 | `Lotus_r08`, `754741_2_Abyss_r09`, `754736_3_Haven_r14` |
| `site` `n>=3, span<=2..4s` | No | +0 | -2 | 119 | `Lotus_r08`, `754741_2_Abyss_r09` |
| `site` `n>=2, span<=2..4s` | Yes | +2 | -2 | 121 | `Lotus_r08`, `754741_2_Abyss_r09` |
| `site` `n>=3, span<=2..4s` | Yes | +0 | -2 | 119 | `Lotus_r08`, `754741_2_Abyss_r09` |
| `deep` `n>=2, span<=2s` | No | +7 | -18 | 110 | `Split_r02`, `Split_r04`, `Sunset_r01/r03/r07/r12`, `Haven_r02`, `Ascent_r03`, `Lotus_r08`, `754741_2_Abyss_r09` 等計18件 |
| `deep` `n>=2, span<=2s` | Yes | +7 | -11 | 117 | `Split_r02`, `Sunset_r01/r03`, `Haven_r02`, `Lotus_r08`, `754741_2_Abyss_r09`, `754736_3_Haven_r01/r22`, `754740_1_Sunset_r17`, `754743_4_Ascent_r05/r22` |
| `deep` `n>=3, span<=2s` | No | +3 | -5 | 119 | `Split_r02`, `Sunset_r03`, `Sunset_r12`, `Haven_r02`, `Ascent_r03` |
| `deep` `n>=3, span<=3s` | No | +3 | -8 | 116 | 上記5件 + `Sunset_r07`, `Lotus_r08`, `754743_4_Ascent_r05` |
| `deep` `n>=3, span<=4s` | No | +4 | -12 | 113 | 上記8件 + `Sunset_r01`, `754741_2_Abyss_r09`, `754740_1_Sunset_r03/r17` |
| `deep` `n>=3, span<=2s` | Yes | +3 | -3 | 121 | `Split_r02`, `Sunset_r03`, `Haven_r02` |
| `deep` `n>=3, span<=3s` | Yes | +3 | -5 | 119 | `Split_r02`, `Sunset_r03`, `Haven_r02`, `Lotus_r08`, `754743_4_Ascent_r05` |
| `deep` `n>=3, span<=4s` | Yes | +4 | -8 | 117 | 上記5件 + `Sunset_r01`, `754741_2_Abyss_r09`, `754740_1_Sunset_r17` |
| `def` `n>=3, span<=2s` | No | +2 | -1 | 122 | `Sunset_r07`（→Bラッシュ） |
| `def` `n>=3, span<=2s` | Yes | +2 | -0 | 123 | なし（ただし回復は Abyss の `r08/r18` のみで Haven 0 件） |
| `def` `n>=3, span<=3s` | Yes | +2 | -1 | 122 | `754740_1_Sunset_r17`（→Bラッシュ） |
| `def` `n>=3, span<=4s` | Yes | +3 | -4 | 120 | `Lotus_r08`, `754741_2_Abyss_r09`, `754736_3_Haven_r01`, `754740_1_Sunset_r17` |

- `site` / `deep` を緩めると、まとまってサイトへ入る遅いデフォルト（`Lotus_r08` Cデフォルト: 12〜13s 進入、`754741_2_Abyss_r09` Bデフォルト: 14〜15s 進入、`Haven_r02` Cデフォルト: 17〜19s deep 到達）で `default` 正解が **2〜18件 FP 減少**し、受け入れ条件「default の正解（113件）を減らさないこと」を満たせない。`def` `n>=3, span<=2s`（単一レーン限定）は FP=0 だが Haven の遅ラッシュを 1 件も回復できず（`754736_3_Haven_r20` を拾う `span<=4s` にすると `default` が 4 件減少）、目的の Haven 改善にならないため不採用とした。

- **Haven `rush(B)→default(Mid)` 5件の切り分け**:
  Haven では B サイトへのアプローチ自体が `Mid Window` → `Mid Courtyard` → `B Site` を通るため、`rush` 判定を外して `default` へ落ちると `t=2..9s` の `area_occupancy` がすべて `Mid` 優位になる構造がある。5件の内訳は以下の通り。
  - **遅さの問題（12s 超過が主因）: 3 件**
    - `754736_3_Haven_r05`: `Yoru` は `t_site=11s`（期限内）だが 2 人目 `Sova` が `t_site=15s`（`rush_t=12s` 超過）。`default` フォールバック時の `occ` は `Mid 4.13, C 2.83, A 0.13` で `Mid` 判定。
    - `754736_3_Haven_r20`: `Omen`(`t_site=16s`)・`Viper`(`t_site=17s`) が 1 秒差で B サイトへ同期進入、`Sova`(`t_deep=19s`) も続くが全員 12s 超過。`occ` は `Mid 4.53, A 0.66` で `Mid` 判定。
    - `754736_3_Haven_r03`: `t_site` 全員 `None`、`Yoru`(`t_deep=13s`)・`Astra`(`t_deep=18s`) が 12s 超過で `deep_site=B` 到達のみ。`t=2..9s` は `Mid Courtyard`/`Mid Doors` 滞留（`occ: Mid 7.76, B 0.38`）で `Mid` 判定。
  - **未進入・トラック途切れ＋Mid 帰属の問題: 2 件**
    - `754736_3_Haven_r07`: `Sova` が `t_site=12s`（期限内）、`Yoru` も `t_def=6s, t_deep=6s`（`deep_site=B`）と早いが、`Yoru` が 2s 以降トラック途切れで `t_site=None` となり `rush_min=2` 未達。`occ` は `Mid 2.70, B 0.77, A 0.45` で `Mid` 判定。
    - `754736_3_Haven_r24`: `20s` 以内に全員 `t_site=None`（`Viper` の `t_deep=2s` は `2s: A Sewer`→`5s: Mid Window` の初期位置のみ、`Chamber`/`Sova`/`Omen` は 18s まで `Mid Window`/`Mid Doors`/`Mid Courtyard` 滞留）。`occ` は `Mid 4.45, A 1.20` で `Mid` 判定。

### (b) Ascent の Mid/B 帰属の動的判定：**採用**

- `Params.dynamic_zones: bool = True` を追加し、`kb_zones=False` かつ `kb_zone_map(kb_map)` に境界コールアウト（Ascent では `Mid Link` / `Mid Market` / `Mid Pizza`）がある場合、`area_occupancy()` で動的に帰属先を決める経路を実装した。
  1. 当該プレイヤーの `area_t0..window_t` における非境界コールアウトの最奥点が `sup`（`Mid`）または `alt`（`B`）なら、その遷移先に帰属させる。
  2. 遷移先が確定しない場合（境界に留まる場合）は、チームの確定在室 `conf_occ` で `alt > sup` なら `alt` に帰属させ、そうでなければ `sup` を水増ししないよう除外する。
- **結果（`eval_r2.json`）**:
  - 攻撃全体: **119/156（76.3%）→ 121/156（77.6%）**（+2）
  - 類型別: `default` **113/135 → 115/135**（+2）、`rush` 3/15、`split` 0/3、`wait` 3/3
  - マップ別一致件数（`eval_r2_base.json` → `eval_r2.json`）:

| マップ | 変更前 (`eval_r2_base.json`) | 変更後 (`eval_r2.json`) | 差分 |
|---|---:|---:|---:|
| Abyss | 17/23 | 17/23 | 0 |
| Ascent | 21/28 | 23/28 | +2 |
| Haven | 14/28 | 14/28 | 0 |
| Lotus | 3/4 | 3/4 | 0 |
| Split | 9/10 | 9/10 | 0 |
| Summit | 24/28 | 24/28 | 0 |
| Sunset | 31/35 | 31/35 | 0 |
| **合計** | **119/156** | **121/156** | **+2** |

  - Ascent の内訳は `Ascent_r19`, `754743_4_Ascent_r07`, `754743_4_Ascent_r09` が正解化し、`754743_4_Ascent_r16` が 1 件減少して差し引き +2。他マップはすべて変化なし。
- **`754743_4_Ascent_r16` の後退理由と経路特定**:
  - ラベル・予測: 正解 `ミッドデフォルト` ／ 変更前（`eval_r2_base.json`）`ミッドデフォルト` ／ 変更後（`eval_r2.json`）`Bデフォルト`
  - 原因経路の切り分け（ロジックのバグではなく両経路とも単独で `B` へ傾くケース）:
    - 非境界サンプルの確定在室 `conf_occ` 時点で既に **`B = 4.237`**（`Chamber` t=2..9s の `2.875` ＋ `Sova` 非境界 B の `1.362`）＞ **`Mid = 2.518`**（`Yoru` t=2..9s の `1.920` ＋ `Omen` t=8..9s の `0.598`）。
    - 変更前（静的判定）では境界ゾーン（`Mid Link` 等）にいた `Sova`（`1.145`）と `Sage`（`1.158`）の計 `2.303` がすべて `Mid` に加算され、`Mid 4.821 > B 4.237` で辛うじて `Mid` が勝っていた。
    - **経路1（`dest` 遷移先判定）のみ有効**（`conf_occ` フォールバック無効）: `Sova`（`dest='B'`）の境界サンプル `1.145` が `B` に移り、`Sage`（`dest=None`）は除外されるため **`B 5.382 > Mid 2.518`** で `Bデフォルト`。
    - **経路2（`conf_occ` フォールバック）のみ有効**（`dest` 無効）: `conf_occ['B'] (4.237) > conf_occ['Mid'] (2.518)` のため `Sova`・`Sage` 両方の境界サンプル `2.303` が `B` に移り、**`B 6.540 > Mid 2.518`** で `Bデフォルト`。
    - したがって、経路1・経路2のどちらを単独で残しても `Bデフォルト` となる（`Omen` の Mid 進出が `t=8s` と遅く `t=2..9s` の確定 `Mid` 在室が少ないため）。
- `BACKLOG` の `openings-structure-r2` 行の `DONE` 化は PR 作成後に窓口側で行う。

## レビュー結果・修正履歴

<!-- 実装と別モデルでのレビューは本タスクの範囲外（窓口側で実施） -->

## 完了レポート

- **変更ファイル**: `vreplay/openings.py`、`tests/test_openings.py`、`docs/tasks/openings-structure-r2.md`、`docs/BACKLOG.md`
- **評価結果**: `121/156`（77.6%）、`default` `115/135`、`rush` `3/15`、`split` `0/3`、`wait` `3/3`
- **テスト結果**: `tests/test_openings.py` 19 passed、`python -m pytest -q` 567 passed, 1 skipped, 5 failed（既知の Windows 環境依存5件のみ: `test_e2e_video.py`, `test_layout.py`, `test_light_import.py`, `test_warehouse_drive.py`×2）
