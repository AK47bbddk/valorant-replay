# タスク指示書：プレイブック（v5 / Notion）への初動スモーク傾向サマリー追加

- **タスクID / ブランチ**: `task/playbook-v5-smoke-summary`
- **作成日**: 2026-12-01
- **参照すべき `PROMPT.md` の節**: なし（既存の report.json / opening_playbook の行の形だけで足りる）

## 背景・目的
スモーク検知（`smoke-detection`）の結果は report.json に入っているが、プレイブック（HTML v5・Notion）には出ていない。
読む人が「この構成は初動どこにスモークを焚くか」を一目で掴めるよう、件数ベースの傾向サマリーを最小構成で追加する。

確認済みのデータ構造：
- report.json の各ラウンド `rr['tactics']['smokes']` に `{mark: [smoke, ...]}` 形式で入る。mark は `'1:40'`, `'1:30'`, `'1:15'`, `'1:00'`。
  smoke は dict で `{kind, subkind, x, y, r, zone, area, team, conf}`。
- `playbook_v5.py` の各 item の `it['r']` はラウンド記録で、既存ヘルパー `_round_dict_of(it['r'])` で元のラウンド要素（tactics を含む dict）が取れる。
  `it['r']['side']` は `ATTACK` / `DEFENSE` 定数と比較できる。
- `notion_playbook.py` の `export()` が受け取る rows は opening_playbook のラウンド記録で、各行に `'smokes'` リスト（各要素に mark/area/zone を含む dict）と `'side'` がある。

## 触ってよいファイル
- `docs/tasks/playbook-v5-smoke-summary.md`（新規）
- `vreplay/playbook_v5.py`
- `vreplay/notion_playbook.py`
- `tests/test_playbook_v5_smoke_summary.py`（新規）
- `docs/BACKLOG.md`

## 変更内容
1. `playbook_v5.smoke_summary(items) -> dict`（純粋関数）
   - 各 item について `_round_dict_of(it['r'])` から `tactics.smokes` を読み、mark（`1:40`/`1:30`/`1:15`/`1:00`）ごとに集計する。
   - 戻り値：`{'rounds', 'rounds_with_smoke', 'total', 'by_side': {side: {'rounds', 'rounds_with_smoke', 'total'}}, 'by_area': {area: n}, 'by_mark': {mark: n}}`。
     エリアは `area` → `zone` → `'不明'` の順で決める。
   - tactics 無し・smokes 無し・空・壊れた要素（dict でない等）は例外を投げずに 0 件として扱う。
2. `playbook_v5._smoke_slide(ctx, summary) -> str`
   - `_pattern_slide` と同じ流儀の表（側・ラウンド数・スモーク有りラウンド数・総数）と、エリア別・mark 別の内訳を `_s()` で出す。
   - 総数 0 でも「初動スモークの検知はありませんでした」と書いたスライドを必ず出す。
   - `build_page` の slides で `_role_slide` の直後に追加し、manifest に `'smoke_summary'` キーで summary を入れる。
3. `notion_playbook._smoke_blocks(rows) -> list[dict]`
   - rows の `'smokes'` を side 別に集計し、`_h(3, '初動スモーク傾向')` と `_bullet` 群を返す（エリア別は多い順、mark 別の内訳を含む）。
   - 全行で 0 件なら空リスト。
   - `export()` では両 side のループが終わった後・メモの節の前に 1 回だけ、`_h(2, '初動スモーク')` と一緒に追加する。
     try/except で囲み、失敗しても冊子全体を止めない（`_meta_blocks` と同じ流儀）。
4. `tests/test_playbook_v5_smoke_summary.py`（新規・オフライン）
   - smoke_summary：`_round` 経由と tactics 直持ちの両形式で件数・エリア別・mark 別・side 別が合う
   - smoke_summary：smokes 無し／tactics 無し／壊れた要素でも例外なく 0 集計
   - `_smoke_slide`：総数 0 でも文章が含まれ、HTML 文字列が返る
   - `_smoke_blocks`：スモーク有り rows でブロックが返り、無し rows で空リスト
5. `docs/BACKLOG.md`
   - `pr-preview-artifacts` を `DONE` にし、完了条件の末尾に「PR #17 マージ済み」を追記
   - `playbook-v5-smoke-summary` の指示書列をこのファイルへのリンクにする（状態は `TODO` のまま）

## 通すテスト
```powershell
python -m pytest -q tests/test_playbook_v5_smoke_summary.py tests/test_playbook_v5.py tests/test_opening_playbook.py
python -m pytest -q
```

## 受け入れ条件
- [ ] 指定したテストがすべてネットワークなしで通る
- [ ] スモーク有り・無し・壊れた入力のどれでも `smoke_summary` / `_smoke_slide` / `_smoke_blocks` が例外で停止しない
- [ ] 総数 0 のときも v5 に「初動スモークの検知はありませんでした」のスライドが出る
- [ ] Notion では全行 0 件のとき初動スモークの節を出さない
- [ ] スライド本文が 5 行以内（`scripts/validate_playbook_v5.py` の行数チェックに通る）
- [ ] 実装と別モデルのレビューで「マージしてよい」判定を取得済み

## 質問・ブロッカー / 相談票（3周で解決しない・仕様判断が必要な場合）
<!--
相談先の希望: Claude (Opus / Claude Code) / Muse / 上位モデル
件名:
詰まっていること:（1〜3文）
試したこと:
証拠:（ログ末尾30行とエラー）
聞きたいこと:（1〜3問）
-->

## レビュー結果・修正履歴
<!-- Round 1〜3 の判定と対応内容を記録する -->

## 完了レポート
<!-- 変えたファイル / テスト結果 / 迷ったところ・確認してほしい点 -->
