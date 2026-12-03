"""vreplay/openings.py（初動の分類 v2）と tools/openings_eval.py のラベルの正規化（合成データ）。"""
import numpy as np

from tools import openings_eval as E
from vreplay import barriers as B
from vreplay import openings as OP

# 合成マップ：横 120 × 縦 60。左の部屋が攻撃スポーン、右の部屋が防衛スポーン。上の廊下が A、下の廊下が B。
# 攻撃バリアは x=22、防衛バリアは x=98（両方の廊下）。サイトは廊下の奥（防衛の陣地の中）。
H, W = 60, 120
CALLOUTS = [
    {"super": "Attacker Side", "name": "Spawn", "x": 10 / W, "y": 30 / H},
    {"super": "Defender Side", "name": "Spawn", "x": 110 / W, "y": 30 / H},
    {"super": "A", "name": "Main", "x": 50 / W, "y": 15 / H},
    {"super": "A", "name": "Site", "x": 104 / W, "y": 15 / H},
    {"super": "B", "name": "Main", "x": 50 / W, "y": 45 / H},
    {"super": "B", "name": "Site", "x": 104 / W, "y": 45 / H},
]
TACTICS = {"callouts_placed": CALLOUTS}


def _bm():
    w = np.zeros((H, W), bool)
    w[5:55, 2:20] = True             # 攻撃スポーンの部屋
    w[5:55, 100:118] = True          # 防衛スポーンの部屋
    w[10:20, 20:100] = True          # A の廊下
    w[40:50, 20:100] = True          # B の廊下
    atk = [((22, 8), (22, 22)), ((22, 38), (22, 52))]
    dfn = [((98, 8), (98, 22)), ((98, 38), (98, 52))]
    return B.build(w, atk, dfn, (10, 30), (110, 30), sites={"A": (104, 15), "B": (104, 45)})


def _track(path, t_end=25):
    """path(t) → 画素 (x, y)。1 秒ごとの [t, x, y, conf, src]。"""
    out = []
    for t in range(t_end + 1):
        x, y = path(t)
        out.append([float(t), x / W, y / H, 0.9, "det"])
    return out


def _stay(x, y):
    return lambda t: (x, y)


def _walk(y, x0, x1, t0, t1):
    """t0〜t1 秒で x0 → x1 へ（前後は止まる）。"""
    def f(t):
        a = min(1.0, max(0.0, (t - t0) / max(1e-9, t1 - t0)))
        return (x0 + (x1 - x0) * a, y)
    return f


def _round(attackers: dict, defenders: dict | None = None) -> dict:
    tracks = {f"1:{a}": _track(p) for a, p in attackers.items()}
    defenders = defenders or {"D1": _stay(110, 30)}
    tracks.update({f"2:{a}": _track(p) for a, p in defenders.items()})
    return {"attack_team": 1, "tracks": tracks}


def _spawn_in(n, start=0):
    return {f"S{i}": _stay(10, 20 + 4 * i) for i in range(start, start + n)}


def test_wait_when_nobody_leaves_spawn():
    r = OP.classify_round(_round(_spawn_in(5)), TACTICS, _bm())
    assert r["attack"]["type"] == "wait"
    assert r["attack"]["label"] == "詰め待ち"
    assert r["features"]["n_neutral_wait"] == 0


def test_default_area_is_the_lane_most_attackers_hold():
    atk = {f"A{i}": _walk(15, 10, 50 + i, 1, 8) for i in range(3)}
    atk.update(_spawn_in(2))
    r = OP.classify_round(_round(atk), TACTICS, _bm())
    assert r["attack"]["label"] == "Aデフォルト"
    assert r["features"]["max_in_top_lane"] == 3
    assert r["features"]["lane_counts"] == {"A": 3}


def test_rush_when_two_attackers_reach_the_same_site_early():
    atk = {f"R{i}": _walk(45, 10, 104, 0, 7) for i in range(3)}
    atk.update(_spawn_in(2))
    r = OP.classify_round(_round(atk), TACTICS, _bm())
    assert r["attack"]["type"] == "rush"
    assert r["attack"]["label"] == "Bラッシュ"
    assert r["features"]["t_first_def_barrier"] is not None


def test_slow_push_to_site_is_not_rush():
    # 同じ道でも、サイトに入るのが rush_t より遅ければラッシュではない
    atk = {f"R{i}": _walk(45, 10, 104, 0, 22) for i in range(3)}
    atk.update(_spawn_in(2))
    r = OP.classify_round(_round(atk), TACTICS, _bm())
    assert r["attack"]["type"] == "default"
    assert r["attack"]["label"] == "Bデフォルト"


def test_composite_is_opt_in():
    atk = {f"A{i}": _walk(15, 10, 50, 1, 8) for i in range(2)}
    atk.update({f"B{i}": _walk(45, 10, 50, 1, 8) for i in range(2)})
    atk.update(_spawn_in(1))
    off = OP.classify_round(_round(atk), TACTICS, _bm())
    assert off["attack"]["type"] == "default"
    on = OP.classify_round(_round(atk), TACTICS, _bm(), OP.Params(composite=True))
    assert on["attack"]["type"] == "composite"
    assert set(on["attack"]["areas"]) == {"A", "B"}


def test_no_barriers_falls_back_to_default_only():
    r = OP.classify_round(_round(_spawn_in(5)), TACTICS, None)
    assert r["fallback_v1"] is True
    assert r["attack"]["type"] == "default"       # 詰め待ちは出さない（v1 相当）
    atk = {f"A{i}": _walk(15, 10, 60, 1, 8) for i in range(3)}
    atk.update(_spawn_in(2))
    assert OP.classify_round(_round(atk), TACTICS, None)["attack"]["label"] == "Aデフォルト"


def test_defense_distribution_stack_empty_and_keys():
    dfn = {"Chamber": _stay(104, 15), "Sage": _stay(104, 16), "Cypher": _stay(103, 14),
           "Sova": _stay(110, 18), "Jett": _stay(105, 45)}
    r = OP.classify_round(_round(_spawn_in(5), dfn), TACTICS, _bm())
    d = r["defense"]
    assert d["counts"]["A"] == 4 and d["counts"]["B"] == 1
    assert sorted(d["distribution"].split("-")) == ["0", "1", "4"]
    assert "A4" in d["stack"]
    assert d["keys"]["Chamber"]["lane"] == "A"
    assert d["advance"] in ("flat", "back")       # 全員が防衛バリアの内側


def test_defense_push_when_beyond_defender_barrier():
    dfn = {"Jett": _stay(70, 45), "Sage": _stay(105, 15)}
    d = OP.classify_round(_round(_spawn_in(5), dfn), TACTICS, _bm())["defense"]
    assert d["advance"] == "push" and d["advance_lane"] == "B"
    assert "Bプッシュ" in d["label"]


def test_lane_groups_put_mid_in_the_middle():
    pts = [("A", 0.8, 0.5), ("B", 0.2, 0.5), ("Mid", 0.5, 0.5)]
    assert OP.lane_groups(pts) == [["B"], ["Mid"], ["A"]]
    pts3 = [("A", 0.9, 0.5), ("B", 0.5, 0.4), ("C", 0.1, 0.5), ("Mid", 0.5, 0.7)]
    assert OP.lane_groups(pts3) == [["C"], ["B", "Mid"], ["A"]]


# ------------------------------------------------------------------ 検証スクリプトのラベルの正規化
def test_norm_attack_labels():
    assert E.norm_attack("ミッドデフォルト") == ("default", frozenset({"Mid"}))
    assert E.norm_attack("Bメインデフォルト") == ("default", frozenset({"B"}))
    assert E.norm_attack("Aチェンバードライデフォルト") == ("default", frozenset({"A"}))
    assert E.norm_attack("MID-Bデフォルト") == ("default", frozenset({"Mid", "B"}))
    assert E.norm_attack("MID-B複合") == E.norm_attack("MID-Bデフォルト")
    assert E.norm_attack("詰め待ち配置") == ("wait", frozenset())
    assert E.norm_attack("Cスプリット") == ("split", frozenset({"C"}))
    assert E.norm_attack("Aラッシュ") == ("rush", frozenset({"A"}))
    assert E.norm_attack("") is None
    assert E.attack_match("ミッドデフォルト", "MIDデフォルト")
    assert not E.attack_match("Aデフォルト", "Aラッシュ")


def test_defense_label_parsing():
    assert ("seq", [1, 3, 1]) in E.defense_numeric_items("1-3-1")
    assert ("count", "A", 3) in E.defense_numeric_items("A3配置、Aサイファー配置")
    assert ("empty", "Mid") in E.defense_numeric_items("MID空け配置")
    assert E.defense_key_items("Bチェンバーセージ配置") == [("Chamber", "B"), ("Sage", "B")]
    assert E.defense_key_items("A1Sova配置") == [("Sova", "A")]
    assert E.defense_key_items("デフォルト配置、チェンバー配置") == []      # レーンの無いものは数えない
    d = {"groups": ["B", "Mid", "A"], "counts": {"A": 1, "Mid": 3, "B": 1}, "distribution": "1-3-1"}
    assert E.defense_item_ok(("seq", [1, 3, 1]), d)
    assert E.defense_item_ok(("count", "Mid", 3), d)
    assert not E.defense_item_ok(("empty", "A"), d)


def test_round_without_attacker_tracks_is_unknown_not_wait():
    r = OP.classify_round({"attack_team": 9, "tracks": {"2:Jett": _track(_stay(110, 30))}}, TACTICS, _bm())
    assert r["attack"]["type"] == "unknown"


def test_rush_ignores_t0_site_arrival():
    # t=0 の誤検出でサイト上にいる扱いになってもラッシュとして数えない
    def at_site_t0_then_main(t):
        return (104, 45) if t <= 1 else (50, 45)

    atk = {f"R{i}": at_site_t0_then_main for i in range(2)}
    atk.update(_spawn_in(3))
    r = OP.classify_round(_round(atk), TACTICS, _bm())
    assert r["attack"]["type"] == "default"
    assert r["attack"]["label"] == "Bデフォルト"


def test_rush_does_not_trigger_on_deep_site_only():
    # depth >= 0.9 (x=94) に到達しても SITE_CORE (x=104) に入らなければラッシュにならない
    atk = {f"R{i}": _walk(45, 10, 94, 1, 8) for i in range(3)}
    atk.update(_spawn_in(2))
    r = OP.classify_round(_round(atk), TACTICS, _bm())
    assert r["features"]["n_deep_rush"] == 3
    assert r["features"]["n_site_rush"] == 0
    assert r["attack"]["type"] == "default"
    assert r["attack"]["label"] == "Bデフォルト"


def test_rush_t_boundary_inclusive_and_exclusive():
    # 期限内 (t_site=12 <= rush_t=12) はラッシュ、期限超過 (t_site=13 > 12) はラッシュにならない
    prm = OP.Params(rush_t=12.0)
    atk_in = {f"R{i}": _walk(45, 10, 104, 2, 12) for i in range(2)}
    atk_in.update(_spawn_in(3))
    r_in = OP.classify_round(_round(atk_in), TACTICS, _bm(), prm)
    assert r_in["attack"]["type"] == "rush"
    assert r_in["attack"]["label"] == "Bラッシュ"

    atk_out = {f"R{i}": _walk(45, 10, 104, 2, 13) for i in range(2)}
    atk_out.update(_spawn_in(3))
    r_out = OP.classify_round(_round(atk_out), TACTICS, _bm(), prm)
    assert r_out["attack"]["type"] == "default"
    assert r_out["attack"]["label"] == "Bデフォルト"


def test_fast_rush_ignores_t0_def_barrier():
    # fast 経路 (3人以上) でも t_def == 0 の到達は数えない
    def at_def_t0_then_main(t):
        return (110, 50) if t <= 1 else (50, 45)

    atk = {f"R{i}": at_def_t0_then_main for i in range(3)}
    atk.update(_spawn_in(2))
    r = OP.classify_round(_round(atk), TACTICS, _bm())
    assert r["attack"]["type"] == "default"
    assert r["attack"]["label"] == "Bデフォルト"


def _dynamic_zone_fixture():
    # Mid Link (x=35, y=35) は Mid コールアウトだが kb の B エリアに含まれる境界ゾーン
    callouts = CALLOUTS + [
        {"super": "Mid", "name": "Link", "x": 35 / W, "y": 35 / H},
        {"super": "Mid", "name": "Top", "x": 50 / W, "y": 30 / H},
    ]
    tactics = {"callouts_placed": callouts}
    kb_map = {"areas": [{"name": "B Market", "callouts": ["Mid Link"]}]}
    return tactics, kb_map


def test_dynamic_zones_follow_player_destination():
    tactics, kb_map = _dynamic_zone_fixture()

    # 2人が t=2..9 に Mid Link (35, 35) を通り、その後 t=10..15 に B Main (50, 45) へ進む
    def link_to_b(t):
        return (35, 35) if t <= 9 else (50, 45)

    atk = {"B1": link_to_b, "B2": link_to_b, "M1": _stay(50, 30)}
    atk.update(_spawn_in(2))
    # dynamic_zones=False だと t=2..9 が Mid 扱いになり ミッドデフォルト
    off = OP.classify_round(_round(atk), tactics, _bm(), OP.Params(dynamic_zones=False), kb_map=kb_map)
    assert off["attack"]["label"] == "ミッドデフォルト"
    # dynamic_zones=True だと遷移先 B に帰属し Bデフォルト
    on = OP.classify_round(_round(atk), tactics, _bm(), OP.Params(), kb_map=kb_map)
    assert on["attack"]["label"] == "Bデフォルト"


def test_dynamic_zones_team_fallback_and_ambiguous_hold_exclusion():
    tactics, kb_map = _dynamic_zone_fixture()
    # A に 2人、Mid Top に 1人、Mid Link に留まる 1人 → Mid Link の滞留が Mid を水増ししないため A が勝つ
    atk = {"A1": _stay(50, 15), "A2": _stay(50, 15), "M1": _stay(50, 30), "L1": _stay(35, 35)}
    atk.update(_spawn_in(1))
    res = OP.classify_round(_round(atk), tactics, _bm(), OP.Params(), kb_map=kb_map)
    assert res["attack"]["label"] == "Aデフォルト"

    # 確定 B > 確定 Mid なら、Mid Link に留まるプレイヤーも B に帰属する
    atk_b = {"B1": _stay(55, 45), "L1": _stay(35, 35), "L2": _stay(35, 35), "A1": _stay(50, 15)}
    atk_b.update(_spawn_in(1))
    res_b = OP.classify_round(_round(atk_b), tactics, _bm(), OP.Params(), kb_map=kb_map)
    assert res_b["attack"]["label"] == "Bデフォルト"


def test_dynamic_zones_with_empty_kb_zone_map_matches_static():
    tactics, _ = _dynamic_zone_fixture()
    empty_kb = {"areas": [{"name": "B Main", "callouts": ["B Main"]}]}
    assert OP.kb_zone_map(empty_kb) == {}

    def link_to_b(t):
        return (35, 35) if t <= 9 else (50, 45)

    atk = {"B1": link_to_b, "B2": link_to_b, "M1": _stay(50, 30)}
    atk.update(_spawn_in(2))
    rnd = _round(atk)
    bm = _bm()
    on = OP.classify_round(rnd, tactics, bm, OP.Params(dynamic_zones=True), kb_map=empty_kb)
    off = OP.classify_round(rnd, tactics, bm, OP.Params(dynamic_zones=False), kb_map=empty_kb)
    assert on == off


def test_opening_formation_timing_and_counts():
    # 4人が t=1..3 に A へ出て、最後の1人が t=0..4 までスポーン核心 (10,30) に留まり t=4..8 で B へ出る
    atk = {f"A{i}": _walk(15, 10, 50, 1, 3) for i in range(4)}
    atk["B1"] = lambda t: (10, 30) if t <= 4 else (10 + 40 * min(1.0, (t - 4) / 4.0), 45)
    r41 = OP.classify_round(_round(atk), TACTICS, _bm())
    f41 = r41["formation"]
    assert f41["counts"] == {"A": 4, "B": 1}
    assert f41["pattern"] == "4-1"
    assert f41["main_lane"] == "A"
    assert f41["is_single_lane"] is False
    assert f41["t"] is not None and f41["t"] >= 5.0

    # 全員が B へ出る → 5-0 配置
    atk50 = {f"B{i}": _walk(45, 10, 50, 1, 4) for i in range(5)}
    r50 = OP.classify_round(_round(atk50), TACTICS, _bm())
    f50 = r50["formation"]
    assert f50["counts"] == {"B": 5}
    assert f50["pattern"] == "5-0"
    assert f50["main_lane"] == "B"
    assert f50["is_single_lane"] is True


def test_5_0_late_site_entry_is_rush_even_without_site_core():
    # 全員 B へ出たあと（5-0）、2人が rush_t=12 より遅く、かつ SITE_CORE 手前の深進入 (x=96, y=45) まで到達
    atk = {f"B{i}": _walk(45, 10, 50, 1, 4) for i in range(3)}
    atk.update({f"E{i}": _walk(45, 10, 96, 1, 16) for i in range(2)})
    r = OP.classify_round(_round(atk), TACTICS, _bm())
    assert r["formation"]["pattern"] == "5-0"
    assert r["attack"]["type"] == "rush"
    assert r["attack"]["label"] == "Bラッシュ"


def test_4_1_late_site_entry_is_not_auto_rush():
    # 4人が B で遅くサイト進入（t=16..18 > rush_t=12）、1人が A にいる 4-1 配置 → 自動でラッシュにはならない
    atk = {f"B{i}": _walk(45, 10, 104, 1, 18) for i in range(4)}
    atk["A1"] = _walk(15, 10, 50, 1, 4)
    r = OP.classify_round(_round(atk), TACTICS, _bm())
    assert r["formation"]["pattern"] == "4-1"
    assert r["formation"]["is_single_lane"] is False
    assert r["attack"]["type"] == "default"
    assert r["attack"]["label"] == "Bデフォルト"


def test_5_0_without_site_entry_falls_back_to_default():
    # 5-0 配置だがサイト進入が無い場合は従来のデフォルトに落ちる
    atk = {f"A{i}": _walk(15, 10, 50, 1, 6) for i in range(5)}
    r = OP.classify_round(_round(atk), TACTICS, _bm())
    assert r["formation"]["pattern"] == "5-0"
    assert r["formation"]["is_single_lane"] is True
    assert r["attack"]["type"] == "default"
    assert r["attack"]["label"] == "Aデフォルト"


def test_5_0_site_core_entry_is_rush():
    # 5-0 配置のあと、2人が rush_t=12 より遅く SITE_CORE (104, 45) に到達 → ラッシュ
    atk = {f"B{i}": _walk(45, 10, 50, 1, 4) for i in range(3)}
    atk.update({f"E{i}": _walk(45, 10, 104, 1, 16) for i in range(2)})
    r = OP.classify_round(_round(atk), TACTICS, _bm())
    assert r["formation"]["pattern"] == "5-0"
    assert r["attack"]["type"] == "rush"
    assert r["attack"]["label"] == "Bラッシュ"

    # _formation_rush 単体で t_site のみ（t_deep=None）でもラッシュになること
    players = [
        OP.AttackPlayer(agent="p0", site="B", t_site=10.0),
        OP.AttackPlayer(agent="p1", site="B", t_site=12.0),
    ]
    assert OP._formation_rush(players, {"is_single_lane": True, "t": 2.0}, OP.Params()) == "B"


def test_5_0_below_rush_min_is_not_rush():
    # 5-0 配置で 1人だけ（rush_min=2 未満）のサイト進入ではラッシュに倒れない
    atk = {f"B{i}": _walk(45, 10, 50, 1, 4) for i in range(4)}
    atk["E0"] = _walk(45, 10, 104, 1, 16)
    r = OP.classify_round(_round(atk), TACTICS, _bm())
    assert r["formation"]["pattern"] == "5-0"
    assert r["attack"]["type"] == "default"
    assert r["attack"]["label"] == "Bデフォルト"


def test_formation_rush_window_bounds():
    prm = OP.Params(window_t=20.0, rush_min=2)
    fm = {"is_single_lane": True, "t": 5.0}

    # t_form + window_t ちょうど（25.0）は数える
    p_exact = [
        OP.AttackPlayer(agent="p0", site="B", t_site=5.0),
        OP.AttackPlayer(agent="p1", site="B", t_site=25.0),
    ]
    assert OP._formation_rush(p_exact, fm, prm) == "B"

    # t_form + window_t を超える（25.1）は数えない
    p_after = [
        OP.AttackPlayer(agent="p0", site="B", t_site=25.0),
        OP.AttackPlayer(agent="p1", site="B", t_site=25.1),
    ]
    assert OP._formation_rush(p_after, fm, prm) is None

    # t_form より前（4.9）は数えない
    p_before = [
        OP.AttackPlayer(agent="p0", site="B", t_site=4.9),
        OP.AttackPlayer(agent="p1", site="B", t_site=25.0),
    ]
    assert OP._formation_rush(p_before, fm, prm) is None

    # t_deep 側でも同じ境界が適用される
    p_deep_bounds = [
        OP.AttackPlayer(agent="p0", deep_site="A", t_deep=4.9),
        OP.AttackPlayer(agent="p1", deep_site="A", t_deep=25.0),
        OP.AttackPlayer(agent="p2", deep_site="A", t_deep=25.1),
    ]
    assert OP._formation_rush(p_deep_bounds, fm, prm) is None

    # t_form が None ならラッシュにしない
    assert OP._formation_rush(p_exact, {"is_single_lane": True, "t": None}, prm) is None


def test_opening_formation_4_0_when_one_lane_undetermined(monkeypatch):
    # 全員がスポーン核心を出て、t_form 時点で 4人が単一レーン、1人のレーンが定まらないとき 4-0 かつ is_single_lane=True
    atk_raw = {f"B{i}": _walk(45, 10, 50, 1, 3) for i in range(3)}
    # B3 は t=6 までスポーン (10,30) に留まり t=7..8 で B へ出る → t_form >= 7.0
    atk_raw["B3"] = lambda t: (10, 30) if t <= 6 else (10 + 40 * min(1.0, (t - 6) / 2.0), 45)
    # U0 は t=2..3 で (25, 45) に出て帰属した後、t>=6 で (30, 45)（fake_lane_of で不定位置）へ移動
    atk_raw["U0"] = lambda t: (10, 30) if t < 2 else ((25, 45) if t < 6 else (30, 45))
    rnd = _round(atk_raw)
    atk, _ = OP._split_teams(rnd)
    lane_pts = OP._lane_points(CALLOUTS)

    orig_lane_of = OP.lane_of

    def fake_lane_of(p, lp):
        if abs(p[0] - 30 / W) < 1e-6 and abs(p[1] - 45 / H) < 1e-6:
            return None
        return orig_lane_of(p, lp)

    monkeypatch.setattr(OP, "lane_of", fake_lane_of)
    fm = OP.opening_formation(atk, lane_pts, (10 / W, 30 / H), OP.Params())
    assert fm["n_assigned"] == 5
    assert fm["n_total"] == 5
    assert fm["counts"] == {"B": 4}
    assert fm["pattern"] == "4-0"
    assert fm["is_single_lane"] is True


def test_opening_formation_none_assigned_is_not_single_lane():
    # 全員がスポーン核心 (10, 30) 内に留まる
    atk_raw = {f"S{i}": _stay(10, 30) for i in range(5)}
    rnd = _round(atk_raw)
    atk, _ = OP._split_teams(rnd)
    lane_pts = OP._lane_points(CALLOUTS)
    fm = OP.opening_formation(atk, lane_pts, (10 / W, 30 / H), OP.Params())
    assert fm["t"] is None
    assert fm["n_assigned"] == 0
    assert fm["counts"] == {}
    assert fm["is_single_lane"] is False


def test_opening_formation_empty_atk():
    lane_pts = OP._lane_points(CALLOUTS)
    fm = OP.opening_formation({}, lane_pts, (10 / W, 30 / H), OP.Params())
    assert fm["t"] is None
    assert fm["counts"] == {}
    assert fm["pattern"] == ""
    assert fm["is_single_lane"] is False


def test_formation_rush_tie_breaking_and_site_core_priority():
    prm = OP.Params(window_t=20.0, rush_min=2)
    fm = {"is_single_lane": True, "t": 2.0}

    # SITE_CORE 側（by_site）が rush_min を満たせば deep 側（by_deep）より優先
    p_site_vs_deep = [
        OP.AttackPlayer(agent="p0", site="A", t_site=10.0, deep_site="B", t_deep=8.0),
        OP.AttackPlayer(agent="p1", site="A", t_site=11.0, deep_site="B", t_deep=9.0),
        OP.AttackPlayer(agent="p2", deep_site="B", t_deep=10.0),
    ]
    assert OP._formation_rush(p_site_vs_deep, fm, prm) == "A"

    # 同数なら最も早い進入時刻を持つサイトを選ぶ（B の方が 8.0 < 10.0 で早い）
    p_tie_time = [
        OP.AttackPlayer(agent="p0", site="A", t_site=10.0),
        OP.AttackPlayer(agent="p1", site="A", t_site=12.0),
        OP.AttackPlayer(agent="p2", site="B", t_site=8.0),
        OP.AttackPlayer(agent="p3", site="B", t_site=15.0),
    ]
    assert OP._formation_rush(p_tie_time, fm, prm) == "B"

    # 人数も最早進入時刻も同点なら LANES_ORDER（A, B, C, Mid）の順
    p_tie_order = [
        OP.AttackPlayer(agent="p0", site="C", t_site=10.0),
        OP.AttackPlayer(agent="p1", site="C", t_site=11.0),
        OP.AttackPlayer(agent="p2", site="B", t_site=10.0),
        OP.AttackPlayer(agent="p3", site="B", t_site=14.0),
    ]
    assert OP._formation_rush(p_tie_order, fm, prm) == "B"


def test_split_shape_falls_back_to_default():
    # A レーンから2人・B レーンから2人がそれぞれ window_t(20s) 以内（かつ rush_t=12s 超過）に B サイトへ進入
    def a_to_b_site(t):
        if t <= 9:
            return (10 + 40 * min(1.0, max(0.0, t / 3.0)), 15)
        if t <= 15:
            return (50 + 54 * ((t - 9) / 6.0), 15)
        return (104, 15 + 30 * min(1.0, (t - 15) / 3.0))

    def b_to_b_site(t):
        if t <= 9:
            return (10 + 40 * min(1.0, max(0.0, t / 3.0)), 45)
        return (50 + 54 * min(1.0, (t - 9) / 9.0), 45)

    atk = {"A0": a_to_b_site, "A1": a_to_b_site, "B0": b_to_b_site, "B1": b_to_b_site}
    atk.update(_spawn_in(1))
    rnd = _round(atk)
    r = OP.classify_round(rnd, TACTICS, _bm())
    assert r["attack"]["type"] == "default"
    assert r["attack"]["type"] != "split"

    # 前提確認: _split 自体は ("split", ["B"]) を返す入力であること
    atk_t, _ = OP._split_teams(rnd)
    players = [OP.AttackPlayer(agent=p["agent"], t_neutral=p["t_neutral"],
                               lane=p["lane"], site=p["site"], t_site=p["t_site"])
               for p in r["players"] if p["agent"] in atk_t]
    cnt = OP._lane_counts(players, OP.Params().window_t)
    assert OP._split(players, cnt, OP.Params()) == ("split", ["B"])

    # composite=True でも split 形は split にも composite にもならず default へ落ちる
    r_comp = OP.classify_round(rnd, TACTICS, _bm(), OP.Params(composite=True))
    assert r_comp["attack"]["type"] == "default"


def test_summarize_excludes_split_truth():
    def _row(key, truth_attack, v2, v2_type="default", m="Haven", s="openings_batch3.json"):
        return {
            "key": key, "set": s, "map": m, "fallback_v1": False,
            "truth_attack": truth_attack, "v1": "Aデフォルト", "v2": v2, "v2_type": v2_type,
            "truth_defense": "",
        }

    rows = [
        _row("k_def", "Aデフォルト", "Aデフォルト"),
        _row("k_rush", "Bラッシュ", "Bラッシュ", v2_type="rush"),
        _row("k_sp1", "Bスプリット", "MIDデフォルト", m="Abyss"),
        _row("k_sp2", "Cスプリット", "Cデフォルト", m="Haven"),
    ]
    summ = E.summarize(rows)
    assert summ["n_rounds"] == 4
    assert summ["n_attack_labeled"] == 2
    assert summ["n_split_truth_excluded"] == 2
    assert summ["split_truth_keys"] == ["k_sp1", "k_sp2"]
    assert summ["attack"]["all"]["v2"] == (2, 2)
    assert summ["attack"]["batch3"]["v2"] == (2, 2)
    assert summ["attack"]["barrier_maps_only"]["v2"] == (2, 2)
    assert "split" not in summ["by_truth_type"]
    assert "Abyss" not in summ["by_map"]
    assert summ["by_map"]["Haven"]["v2"] == (2, 2)
    assert summ["rush_recall"]["v2"] == (1, 1)
    assert all(not k.startswith("split->") for k in summ["confusion_type_v2"])

