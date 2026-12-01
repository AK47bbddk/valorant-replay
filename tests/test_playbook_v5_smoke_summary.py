"""初動スモーク傾向サマリー（playbook_v5.smoke_summary / _smoke_slide・notion_playbook._smoke_blocks）のテスト（ネットワークなし）。"""
from vreplay import notion_playbook as NP
from vreplay import playbook_v5 as PB

ATK, DEF = PB.ATTACK, PB.DEFENSE


def _smoke(area=None, zone=None, team=1):
    s = {"kind": "smoke", "subkind": "Omen", "x": 0.3, "y": 0.4, "r": 0.03, "team": team, "conf": 0.9}
    if area is not None:
        s["area"] = area
    if zone is not None:
        s["zone"] = zone
    return s


def _item(*, side=ATK, smokes=None, via_round=True, tactics=True):
    """tests/test_playbook_v5.py の _item に寄せた最小の item。smokes は {mark: [smoke,...]}。"""
    r = {"match_id": "m", "order": 1, "n": 1, "win": True, "tag": "LOUD", "opp_tag": "PRX",
         "side": side, "comp_key": "Fade|Neon|Omen|Viper|Yoru"}
    rr = {"n": 1, "side": side}
    if tactics:
        rr["tactics"] = {"tracks": {}} if smokes is None else {"tracks": {}, "smokes": smokes}
    if via_round:
        r["_round"] = rr
    elif tactics:
        r["tactics"] = rr["tactics"]
    return {"r": r, "su": None, "cls": {}, "opp": {}, "flow": None, "flow_skip": "no_tracks"}


def _ctx():
    return {"map": "Ascent"}


# ---------------------------------------------------------------- smoke_summary
def test_smoke_summary_counts_by_side_area_mark_for_both_shapes():
    items = [
        _item(side=ATK, smokes={"1:40": [_smoke(area="A Main"), _smoke(zone="Mid")],
                                "1:15": [_smoke(area="A Main")]}),
        _item(side=ATK, via_round=False, smokes={"1:30": [_smoke()]}),
        _item(side=DEF, smokes={"1:00": [_smoke(area="B Site", zone="B")]}),
        _item(side=DEF, smokes={}),
    ]

    s = PB.smoke_summary(items)

    assert s["rounds"] == 4
    assert s["rounds_with_smoke"] == 3
    assert s["total"] == 5
    assert s["by_side"][ATK] == {"rounds": 2, "rounds_with_smoke": 2, "total": 4}
    assert s["by_side"][DEF] == {"rounds": 2, "rounds_with_smoke": 1, "total": 1}
    assert s["by_area"] == {"A Main": 2, "Mid": 1, "不明": 1, "B Site": 1}
    assert s["by_mark"] == {"1:40": 2, "1:30": 1, "1:15": 1, "1:00": 1}


def test_smoke_summary_treats_missing_and_broken_as_zero():
    items = [
        _item(side=ATK, smokes=None),                       # smokes キー無し
        _item(side=ATK, tactics=False),                     # tactics 無し
        _item(side=DEF, smokes={"1:40": None, "1:30": "x"}),  # 壊れた mark
        _item(side=DEF, smokes={"1:40": ["bad", 3, None]}),   # dict でない要素
        _item(side=DEF, smokes=["not", "a", "dict"]),         # smokes が dict でない
        {"r": None}, "garbage",
    ]

    s = PB.smoke_summary(items)

    assert s["total"] == 0
    assert s["rounds_with_smoke"] == 0
    assert s["by_area"] == {}
    assert s["by_mark"] == {"1:40": 0, "1:30": 0, "1:15": 0, "1:00": 0}
    assert s["by_side"][ATK]["total"] == 0 and s["by_side"][DEF]["total"] == 0


def test_smoke_summary_empty_items():
    s = PB.smoke_summary([])
    assert s["rounds"] == 0 and s["total"] == 0 and s["by_side"] == {}


# ---------------------------------------------------------------- _smoke_slide
def test_smoke_slide_zero_total_still_renders_message():
    html_s = PB._smoke_slide(_ctx(), PB.smoke_summary([_item(smokes=None)]))
    assert isinstance(html_s, str) and html_s.startswith("<section")
    assert "初動スモークの検知はありませんでした" in html_s


def test_smoke_slide_with_smokes_shows_table_and_breakdown():
    items = [_item(side=ATK, smokes={"1:40": [_smoke(area="A Main"), _smoke(area="A Main")]}),
             _item(side=DEF, smokes={"1:30": [_smoke(zone="B")]})]
    html_s = PB._smoke_slide(_ctx(), PB.smoke_summary(items))
    assert "<table>" in html_s and "スモーク有りラウンド数" in html_s
    assert "A Main 2" in html_s and "B 1" in html_s
    assert "1:40 2" in html_s and "1:30 1" in html_s
    assert "検知はありませんでした" not in html_s
    assert html_s.count('<p class="s">') <= 5


# ---------------------------------------------------------------- notion _smoke_blocks
def _row(side, smokes):
    return {"side": side, "smokes": smokes}


def _texts(blocks):
    return ["".join(rt["text"]["content"] for rt in b[b["type"]]["rich_text"]) for b in blocks]


def test_smoke_blocks_with_smokes():
    rows = [_row(ATK, [{"mark": "1:40", "area": "A Main"}, {"mark": "1:15", "zone": "Mid"}]),
            _row(ATK, []),
            _row(DEF, [{"mark": "1:30"}, "broken"])]

    blocks = NP._smoke_blocks(rows)

    assert blocks[0]["type"] == "heading_3"
    texts = _texts(blocks)
    assert texts[0] == "初動スモーク傾向"
    joined = "\n".join(texts)
    assert "2 ラウンド中 1 ラウンドでスモーク　合計 2 個" in joined
    assert "A Main 1" in joined and "Mid 1" in joined and "不明 1" in joined
    assert "1:40 1・1:15 1" in joined
    assert all(b["type"] in ("heading_3", "bulleted_list_item") for b in blocks)


def test_smoke_blocks_empty_when_no_smokes():
    assert NP._smoke_blocks([_row(ATK, []), _row(DEF, None), {"side": ATK}]) == []
    assert NP._smoke_blocks([]) == []
