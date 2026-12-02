import numpy as np

from vreplay import tactics as TT
from vreplay import track as TR
from vreplay import walls as WL


def _spawns():
    return {"attack": (0.15, 0.5), "defense": (0.85, 0.5)}


def test_rescue_missing_recovers_isolated_weak_and_respects_default():
    # t=10 に 1 点だけ孤立した弱い検出（score=0.62 < lone_score=0.70）
    frames = [(10.0, [{"team": 1, "agent": "Jett", "x": 0.3, "y": 0.5, "score": 0.62}])]
    out_off = TR.build(frames, 0.0, 20.0, scale=0.7, every=1.0,
                       lone_gap=4.0, lone_score=0.70, rescue_missing=False)
    assert (1, "Jett") not in out_off

    rescued = {}
    out_on = TR.build(frames, 0.0, 20.0, scale=0.7, every=1.0,
                      lone_gap=4.0, lone_score=0.70, rescue_missing=True, rescued=rescued)
    assert (1, "Jett") in out_on
    assert rescued[(1, "Jett")] == 1
    assert any(p[4] == "det" for p in out_on[(1, "Jett")])


def test_rescue_missing_stage2_lowers_min_score():
    # score=0.50（既定 min_score=0.58 未満）が 2 点連続してある場合、第 2 段で救済される
    frames = [
        (5.0, [{"team": 1, "agent": "Sova", "x": 0.2, "y": 0.5, "score": 0.50}]),
        (6.0, [{"team": 1, "agent": "Sova", "x": 0.22, "y": 0.5, "score": 0.50}]),
    ]
    rescued = {}
    out = TR.build(frames, 0.0, 10.0, scale=0.7, every=1.0, rescue_missing=True, rescued=rescued)
    assert (1, "Sova") in out
    assert rescued[(1, "Sova")] == 2


def test_rescue_missing_does_not_revive_post_death_detections():
    # 死亡時刻 t=8 より後の検出（t=12, 13）は救済でも復活しない
    frames = [
        (12.0, [{"team": 1, "agent": "Omen", "x": 0.4, "y": 0.5, "score": 0.65}]),
        (13.0, [{"team": 1, "agent": "Omen", "x": 0.42, "y": 0.5, "score": 0.65}]),
    ]
    rescued = {}
    out = TR.build(frames, 0.0, 20.0, scale=0.7, every=1.0,
                   deaths={(1, "Omen"): 8.0}, rescue_missing=True, rescued=rescued)
    assert (1, "Omen") not in out
    assert (1, "Omen") not in rescued


def test_anchor_teams_swaps_crossed_pair_and_ignores_one_sided():
    sp = _spawns()
    # 攻撃=team1（左 0.15）、防衛=team2（右 0.85）。開幕 0..3 秒で両方逆側にいる交差パターン
    frames_cross = [
        (float(t), [
            {"team": 1, "agent": "Jett", "x": 0.84, "y": 0.5, "score": 0.8},
            {"team": 2, "agent": "Jett", "x": 0.16, "y": 0.5, "score": 0.8},
        ])
        for t in range(4)
    ]
    out_off = TR.build(frames_cross, 0.0, 5.0, scale=0.7, every=1.0,
                       spawns=sp, attack_team=1, anchor_teams=False)
    assert out_off[(1, "Jett")][0][1] > 0.8
    assert out_off[(2, "Jett")][0][1] < 0.2

    swapped = {}
    out_on = TR.build(frames_cross, 0.0, 5.0, scale=0.7, every=1.0,
                      spawns=sp, attack_team=1, anchor_teams=True, swapped=swapped)
    assert swapped == {(1, "Jett"): 2, (2, "Jett"): 1}
    assert out_on[(1, "Jett")][0][1] < 0.2
    assert out_on[(2, "Jett")][0][1] > 0.8

    # 片側だけ逆（例：防衛 Jett は自陣 0.84、攻撃 Jett だけ 0.80 にいる）なら入れ替えない
    frames_one = [
        (float(t), [
            {"team": 1, "agent": "Jett", "x": 0.80, "y": 0.5, "score": 0.8},
            {"team": 2, "agent": "Jett", "x": 0.84, "y": 0.5, "score": 0.8},
        ])
        for t in range(4)
    ]
    swapped_one = {}
    out_one = TR.build(frames_one, 0.0, 5.0, scale=0.7, every=1.0,
                       spawns=sp, attack_team=1, anchor_teams=True, swapped=swapped_one)
    assert swapped_one == {}
    assert out_one[(1, "Jett")][0][1] > 0.75


def test_backfill_start_fills_from_t0_and_respects_walls():
    sp = _spawns()
    # t=10 に初めて検出（スポーン 0.15, 0.5 → 0.55, 0.5、距離 0.40 <= run_reach(10)=0.76）
    frames = [(10.0, [{"team": 1, "agent": "Sova", "x": 0.55, "y": 0.5, "score": 0.8}])]
    out_off = TR.build(frames, 0.0, 12.0, scale=0.7, every=1.0,
                       spawns=sp, attack_team=1, backfill_start=False)
    # 従来の hold=3.0 なので t=7 より前は無い
    assert min(p[0] for p in out_off[(1, "Sova")]) == 7.0

    out_on = TR.build(frames, 0.0, 12.0, scale=0.7, every=1.0,
                      spawns=sp, attack_team=1, backfill_start=True)
    pts = out_on[(1, "Sova")]
    ts = [p[0] for p in pts]
    assert ts[0] == 0.0
    assert len(ts) == len(set(ts))  # 重複なし
    by_t = {p[0]: p for p in pts}
    assert by_t[0.0][4] == "interp" and abs(by_t[0.0][1] - 0.15) < 1e-4
    assert 0.15 < by_t[5.0][1] < 0.55

    # 壁あり：y=0.5 付近の直線を塞ぎ、上側 (y=0.15) を迂回させる
    walk = np.ones((100, 100), dtype=bool)
    walk[30:90, 45:55] = False  # x=0.45..0.55, y=0.30..0.90 に壁（上側 y<0.30 だけ通れる）
    walls = WL.Walls(walk, tol_px=0, cell=2)
    frames_w = [(10.0, [{"team": 1, "agent": "Sova", "x": 0.75, "y": 0.5, "score": 0.8}])]
    out_w = TR.build(frames_w, 0.0, 12.0, scale=1.0, every=1.0,
                     spawns=sp, attack_team=1, walls=walls, backfill_start=True)
    pts_w = [p for p in out_w[(1, "Sova")] if p[0] < 10.0]
    assert pts_w[0][0] == 0.0
    # 壁（x=0.45..0.55, y>=0.30）を直線で横切らない（x が壁の範囲にあるとき y < 0.32 の迂回路を通る）
    for _t, x, y, _c, _s in pts_w:
        assert not (0.46 <= x <= 0.54 and y >= 0.35)


def test_empty_inputs_do_not_crash():
    assert TR.build([], 0.0, 31.0, scale=0.7, every=1.0,
                    spawns=_spawns(), attack_team=1,
                    rescue_missing=True, anchor_teams=True, backfill_start=True) == {}
    assert TR.build([(0.0, []), (5.0, [])], 0.0, 10.0, scale=0.7, every=1.0,
                    rescue_missing=True, anchor_teams=True, backfill_start=True) == {}


def test_tactics_track_params_reads_new_flags():
    tk = TT._track_params({"tactics": {"track": {
        "rescue_missing": True, "anchor_teams": False, "backfill_start": True,
    }}})
    assert tk["rescue_missing"] is True
    assert tk["anchor_teams"] is False
    assert tk["backfill_start"] is True


def test_anchor_teams_guard_skips_three_or_more_pairs():
    sp = _spawns()

    def _cross_frames(agents):
        return [
            (float(t), [
                d
                for ag in agents
                for d in (
                    {"team": 1, "agent": ag, "x": 0.84, "y": 0.5, "score": 0.8},
                    {"team": 2, "agent": ag, "x": 0.16, "y": 0.5, "score": 0.8},
                )
            ])
            for t in range(4)
        ]

    swapped_3 = {}
    out_3 = TR.build(_cross_frames(["Jett", "Sova", "Omen"]), 0.0, 5.0, scale=0.7, every=1.0,
                     spawns=sp, attack_team=1, anchor_teams=True, swapped=swapped_3)
    assert swapped_3 == {}
    for ag in ("Jett", "Sova", "Omen"):
        assert out_3[(1, ag)][0][1] > 0.8
        assert out_3[(2, ag)][0][1] < 0.2

    swapped_2 = {}
    out_2 = TR.build(_cross_frames(["Jett", "Sova"]), 0.0, 5.0, scale=0.7, every=1.0,
                     spawns=sp, attack_team=1, anchor_teams=True, swapped=swapped_2)
    assert swapped_2 == {(1, "Jett"): 2, (2, "Jett"): 1, (1, "Sova"): 2, (2, "Sova"): 1}
    for ag in ("Jett", "Sova"):
        assert out_2[(1, ag)][0][1] < 0.2
        assert out_2[(2, ag)][0][1] > 0.8


def test_rescue_missing_respects_drop_early_enemy():
    sp = _spawns()
    # ケースA: 開幕 t=1, 2 に敵スポーン位置 (0.85, 0.5) の弱い検出 (score=0.65) だけ
    frames_a = [
        (1.0, [{"team": 1, "agent": "Jett", "x": 0.85, "y": 0.5, "score": 0.65}]),
        (2.0, [{"team": 1, "agent": "Jett", "x": 0.85, "y": 0.5, "score": 0.65}]),
    ]
    rescued_a = {}
    out_a = TR.build(frames_a, 0.0, 15.0, scale=0.7, every=1.0,
                     spawns=sp, attack_team=1, early_enemy_sec=5.0,
                     rescue_missing=True, rescued=rescued_a)
    assert (1, "Jett") not in out_a
    assert (1, "Jett") not in rescued_a

    # ケースB: 同じ敵側の弱い検出 t=1, 2 に加え、自陣寄り (0.3, 0.5) に t=10 の孤立した弱い検出 (score=0.62)
    frames_b = frames_a + [
        (10.0, [{"team": 1, "agent": "Jett", "x": 0.3, "y": 0.5, "score": 0.62}]),
    ]
    rescued_b = {}
    out_b = TR.build(frames_b, 0.0, 15.0, scale=0.7, every=1.0,
                     spawns=sp, attack_team=1, early_enemy_sec=5.0,
                     lone_gap=4.0, lone_score=0.70,
                     rescue_missing=True, rescued=rescued_b)
    assert (1, "Jett") in out_b
    assert (1, "Jett") in rescued_b
    assert all(p[1] < 0.7 for p in out_b[(1, "Jett")])
