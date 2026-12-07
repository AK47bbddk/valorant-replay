"""ミニマップのエージェントのアイコンを時間でつなぐ（追跡）。

1 枚ずつのアイコン照合（agents.match）は、重なり・スモーク・スキルの印・観戦画面の切り替えで
ときどき別の場所を拾う。人は 1 秒に走れる距離しか動けないので、

  1. エージェントごとに、照合で見つかった (時刻, 位置, 似ている度合い) を並べ、
  2. 「前の点から、走って届く距離にある」点をつないだ鎖のうち、似ている度合いの合計がいちばん大きいものを選び
     （動的計画法。ダッシュのあるエージェントは走る速さの倍率 RUN を広げる。テレポートは「走る」とは別の
     「跳ぶ」遷移で、エージェント別の規則 JUMP（距離・回数・ウルトの窓・持続）を満たすときだけ、コスト C を払う）、
  3. 鎖の点のあいだを一定間隔（既定 5 秒）で補間する（離れすぎた区間は補間しない）。

距離はミニマップの正規化座標（横は aspect 倍）。速さは「両スポーン間の距離」に対する割合で決めるので、
放送ごとの倍率・切り抜きの違いに左右されない（valorant の走る速さ 6.75 m/s・スポーン間はおおむね 90〜110 m）。

壁の形（vreplay.walls.Walls）を渡すと、「走る」遷移の距離は直線ではなく床の上を回り込む道のり（直線が壁に
塞がれているときだけ）で測り、補間も床の上の道に沿わせる（道が無い・走って届かないときは前の点のまま）。
「跳ぶ」遷移（テレポート・ウルト）は壁を越えてよいので、従来どおり直線の距離で判定する。
"""
from __future__ import annotations

import math

import numpy as np

# スポーン間の距離に対する 1 秒あたりの移動の上限（6.75 m/s ÷ 約 95 m ≒ 0.071 に余裕を見て）
SPEED = 0.10
# 位置の読み取りの揺れ（アイコン 1 つぶんくらい）
SLACK = 0.06
# 旧来の「届く距離」の倍率（テレポートを速さとして扱っていた）。best_chain ではもう使わない（計測の比較用に残す）
FAST = {"Neon": 1.5, "Jett": 1.4, "Raze": 1.3, "Waylay": 1.4, "Wayley": 1.4, "Yoru": 4.0, "Omen": 4.0,
        "Chamber": 3.0, "Fade": 1.0, "Iso": 1.0, "Clove": 1.0}
# 走る速さの倍率（テレポートを除く）。best_chain の「走る」遷移・跳躍区間の判定・外れ値の除去・指標に使う
RUN = {**FAST, "Yoru": 1.0, "Omen": 1.0, "Chamber": 1.0}

# 1 m ≒ 0.0105×scale（スポーン間 ≒ 95 m とみて）
M_PER_SCALE = 0.0105
# 跳躍（ウルトの窓の中を除く）は 1 本の鎖（1 ラウンド）にこの回数まで
MAX_JUMPS = 2
# ウルトの窓の中の跳躍の回数の上限（1 イベントにつき 1 回＋窓の中で元へ戻る 1 回）
MAX_ULT_JUMPS = 2
# 重なり（overlap）・灰色の tier の検出、同じ時刻に味方の検出と重なる検出の割り引き
OVERLAP_PENALTY = 0.10
ALLY_NEAR = 0.7             # 味方の検出がアイコン直径のこの倍以内なら「重なり」
LONE_EPS = 1e-6             # 孤立の判定（lone_gap 秒以上）の時刻の差の丸め誤差のゆとり（104.3 − 100.3 = 3.9999… を 4 秒とみる）
BUILD_EVERY = 5.0           # build() の格子の間隔（秒）の既定（本番の tactics.track_every と同じ）
MAX_GAP = 12.0              # 補間・開幕補完の最大ギャップ（秒）
LONE_GRID_MARGIN = 1.0      # 実効 lone_gap の底上げ：格子の間隔 + この秒数（通常の格子の間隔を「孤立」とみない）
ORIGIN_NEAR = 2.0           # 未確認の跳躍：跳んだ後、元の場所（SLACK×scale のこの倍以内）に検出があれば不採用

# エージェント別の跳躍の規則（初期値。Fable 回答 §3。パッチで変わる値は config の tactics.jump で上書き）。
# 距離は max_m（m 相当。M_PER_SCALE×scale を掛ける）か max_scale（scale の倍）に、ゆらぎ SLACK×scale を足したもの。
JUMP: dict = {
    "Omen": {
        "short": {"max_m": 15.0, "cost": 1.0},                       # シュラウドステップ
        "ult": {"before": 1.0, "after": 10.0, "cost": 0.5},          # ウルト：[T−before, T+after] の中だけ距離無制限
        "unconfirmed": {"cost": 1.5, "persist": 3, "min_avg": 0.66,  # 窓の外・射程外の保険
                        "rival_sep": 0.08, "rival_lookback": 3.0, "origin_window": 3.0},
    },
    "Yoru": {"gatecrash": {"max_scale": 0.5, "cost": 1.0, "persist": 2}},
    "Chamber": {"rendezvous": {"max_scale": 0.30, "cost": 1.0, "cooldown": 20.0,
                               "anchor_cost": 0.7, "new_cost": 1.5}},
    "Waylay": {"waylay": {"cost": 1.0, "lookback": 10.0}},
}
JUMP["Wayley"] = JUMP["Waylay"]


def jump_rules(override: dict | None = None) -> dict:
    """JUMP に config の上書き {エージェント: {種類: {値}}} を重ねた新しい表（JUMP 自体は変えない）。
    種類の値を null / false にするとその跳躍を無効に、エージェントを null / false にするとそのエージェントの跳躍を全部無効に。"""
    out = {ag: {k: dict(v) for k, v in kinds.items()} for ag, kinds in JUMP.items()}
    for ag, kinds in (override or {}).items():
        if not kinds:
            out[ag] = {}
            continue
        if not isinstance(kinds, dict):
            continue
        cur = dict(out.get(ag) or {})
        for kind, vals in kinds.items():
            if not vals:
                cur.pop(kind, None)
            elif isinstance(vals, dict):
                cur[kind] = {**(cur.get(kind) or {}), **vals}
        out[ag] = cur
    return out


def run_reach(dt: float, scale: float, agent: str | None = None, speed: float = SPEED,
              slack: float = SLACK) -> float:
    """dt 秒で走って届く距離（テレポートなし）。"""
    return speed * scale * RUN.get(agent or "", 1.0) * max(0.0, dt) + slack * scale


def _dist(a, b, aspect: float = 1.0) -> float:
    return math.hypot((a[0] - b[0]) * aspect, a[1] - b[1])


def _unique(dets, min_score: float) -> list:
    """点の足りない検出を落として時刻順に。同じ時刻（同じフレーム）に 2 つあれば、割り引き後の点が高い方。
    要素は (t, x, y, score, 割り引き後の点)。dets の 5 つ目（あれば）は割り引きの量。"""
    ds = sorted(((float(d[0]), float(d[1]), float(d[2]), float(d[3]),
                  float(d[3]) - (float(d[4]) if len(d) > 4 else 0.0)) for d in dets if d[3] >= min_score),
                key=lambda d: d[0])
    uniq: list = []
    for d in ds:
        if uniq and abs(uniq[-1][0] - d[0]) < 1e-6:
            if d[4] > uniq[-1][4]:
                uniq[-1] = d
            continue
        uniq.append(d)
    return uniq


class _Ctx:
    """best_chain の跳躍の判定に使う材料（検出・走る上限・規則・ウルトの時刻・相手の同名エージェント）。"""

    def __init__(self, ds, scale, aspect, v, sl, rules, ults, rivals, walls=None,
                 ability_jump_run_pad: bool = False):
        self.ds, self.scale, self.aspect, self.v, self.sl = ds, scale, aspect, v, sl
        self.rules = rules or {}
        self.ults = sorted(float(u) for u in ults or [])
        self.rivals = [(float(r[0]), float(r[1]), float(r[2])) for r in rivals or []]
        self.walls = walls
        self.ability_jump_run_pad = bool(ability_jump_run_pad)
        n = len(ds)
        self.persist = [1] * n               # その点から、走って届く次の点が何個続くか（その点を含む）
        for i in range(n - 2, -1, -1):
            dt = ds[i + 1][0] - ds[i][0]
            if dt > 1e-6 and self.can_run(i, i + 1, _dist(ds[i][1:3], ds[i + 1][1:3], aspect), dt):
                self.persist[i] = self.persist[i + 1] + 1

    def reach(self, dt: float) -> float:
        return self.v * max(0.0, dt) + self.sl

    def can_run(self, j: int, i: int, d: float, dt: float) -> bool:
        """j → i を dt 秒で走って届くか。壁の形があれば、直線が塞がれているときは回り込む道のりで測る。"""
        lim = self.reach(dt)
        if d > lim:
            return False
        if self.walls is None:
            return True
        return self.walls.geo(self.ds[j][1:3], self.ds[i][1:3], d) <= lim

    def limit(self, rule: dict, dt: float = 0.0) -> float:
        pad = self.v * max(0.0, dt - 1.0) if (self.ability_jump_run_pad and dt > 1.0) else 0.0
        if "max_m" in rule:
            return float(rule["max_m"]) * M_PER_SCALE * self.scale + self.sl + pad
        if "max_scale" in rule:
            return float(rule["max_scale"]) * self.scale + self.sl + pad
        return math.inf

    def windows(self, tj: float, ti: float) -> list[int]:
        """ウルトの窓 [T−before, T+after] のうち、跳ぶ前か着地の時刻を含むものの番号。"""
        r = self.rules.get("ult")
        if not r:
            return []
        lo, hi = float(r.get("before", 1.0)), float(r.get("after", 10.0))
        return [e for e, T in enumerate(self.ults) if T - lo <= ti <= T + hi or T - lo <= tj <= T + hi]

    def unconfirmed_ok(self, j: int, i: int, rule: dict) -> bool:
        """(a) 着地先に persist フレーム以上続き、平均の点が min_avg 以上 (b) 跳んだ後 origin_window 秒に
        元の場所の検出が無い (c) 着地先が相手チームの同名エージェントの直近 rival_lookback 秒の位置から rival_sep 以上。"""
        ds, need = self.ds, int(rule.get("persist", 3))
        if self.persist[i] < need or sum(d[3] for d in ds[i:i + need]) / need < float(rule.get("min_avg", 0.66)):
            return False
        ti, origin = ds[i][0], ds[j][1:3]
        win, near = float(rule.get("origin_window", 3.0)), ORIGIN_NEAR * self.sl
        if any(ti < d[0] <= ti + win and _dist(d[1:3], origin, self.aspect) <= near for d in ds[i + 1:]):
            return False
        lb, sep = float(rule.get("rival_lookback", 3.0)), float(rule.get("rival_sep", 0.08))
        return not any(ti - lb <= r[0] <= ti and _dist(r[1:3], ds[i][1:3], self.aspect) < sep for r in self.rivals)


def _ult_option(ctx: _Ctx, j: int, i: int, meta: dict):
    """ウルトの窓の中の跳躍（距離無制限）。同じイベントの 2 回目は「元の場所へ戻る」ときだけ。"""
    ds = ctx.ds
    for e in ctx.windows(ds[j][0], ds[i][0]):
        u = meta.get("ult")
        if u and u[0] == e:
            if u[4] >= 2 or _dist(ds[i][1:3], u[1:3], ctx.aspect) > ctx.reach(ds[i][0] - u[3]):
                continue
            nu = (e, u[1], u[2], u[3], 2)
        else:
            nu = (e, ds[j][1], ds[j][2], ds[j][0], 1)
        return ("ult", float(ctx.rules["ult"].get("cost", 0.5)), True, {**meta, "ult": nu})
    return None


def _rendezvous_option(ctx: _Ctx, j: int, i: int, d: float, meta: dict):
    """Chamber：射程内・前の跳躍から cooldown 秒以上。前に着地した点への再着地は安く、新しい点は 2 回目以降高く。"""
    r = ctx.rules.get("rendezvous")
    ti = ctx.ds[i][0]
    dt = ti - ctx.ds[j][0]
    if not r or d > ctx.limit(r, dt):
        return None
    last = meta.get("last_jump")
    if last is not None and ti - last < float(r.get("cooldown", 20.0)):
        return None
    lands = meta.get("lands") or ()
    if not lands:
        c = float(r.get("cost", 1.0))
    elif any(_dist(ctx.ds[i][1:3], p, ctx.aspect) <= ctx.sl for p in lands):
        c = float(r.get("anchor_cost", 0.7))
    else:
        c = float(r.get("new_cost", 1.5))
    return ("rendezvous", c, False, {**meta, "last_jump": ti, "lands": lands + (tuple(ctx.ds[i][1:3]),)})


def _options(ctx: _Ctx, j: int, i: int, d: float, meta: dict, path_back) -> list:
    """j → i（走って届かない）の跳躍の候補 [(種類, コスト, ウルトの窓か, 新しい meta)]。
    meta は鎖のこれまでの跳躍の記録、path_back(t) は鎖の j から t までさかのぼった点の番号。"""
    rules, out = ctx.rules, []
    dt = ctx.ds[i][0] - ctx.ds[j][0]
    ult = _ult_option(ctx, j, i, meta)
    if ult:
        out.append(ult)
    r = rules.get("short")
    is_short = r is not None and d <= ctx.limit(r, dt)
    if is_short:
        out.append(("short", float(r.get("cost", 1.0)), False, meta))
    r = rules.get("unconfirmed")
    if r and not is_short and not ctx.windows(ctx.ds[j][0], ctx.ds[i][0]) and ctx.unconfirmed_ok(j, i, r):
        out.append(("unconfirmed", float(r.get("cost", 1.5)), False, meta))
    r = rules.get("gatecrash")
    if r and d <= ctx.limit(r, dt):
        need_p = int(r.get("persist", 2))
        hi_p1 = r.get("high_score_persist1")
        ti = ctx.ds[i][0]
        no_rival = not any(ti - 3.0 <= rv[0] <= ti and _dist(rv[1:3], ctx.ds[i][1:3], ctx.aspect) < 0.08 for rv in ctx.rivals)
        p_ok = ctx.persist[i] >= need_p or (hi_p1 is not None and ctx.ds[i][3] >= float(hi_p1) and no_rival)
        if p_ok:
            out.append(("gatecrash", float(r.get("cost", 1.0)), False, meta))
    rv = _rendezvous_option(ctx, j, i, d, meta)
    if rv:
        out.append(rv)
    r = rules.get("waylay")
    if r:
        lb = float(r.get("lookback", 10.0))
        if any(_dist(ctx.ds[i][1:3], ctx.ds[m][1:3], ctx.aspect) <= ctx.sl for m in path_back(ctx.ds[i][0] - lb)):
            out.append(("waylay", float(r.get("cost", 1.0)), False, meta))
    return out


def _relax(best: dict, key, val: float, prev, kind, meta) -> None:
    cur = best.get(key)
    if cur is None or val > cur[0]:
        best[key] = (val, prev, kind, meta)


def _path_back(best: dict, ds: list, state):
    """state から鎖をさかのぼる点の番号の生成器（t_from 秒より前で止まる）。"""
    def gen(t_from: float):
        s = state
        while s is not None and ds[s[0]][0] >= t_from:
            yield s[0]
            s = best[s][1]
    return gen


def _dp(ctx: _Ctx) -> dict:
    """best[(点, 跳躍の回数, ウルトの窓の中の跳躍の回数)] = (合計, 前の状態, 跳躍の種類, meta)。"""
    ds, n = ctx.ds, len(ctx.ds)
    K = MAX_JUMPS + 1
    U = MAX_ULT_JUMPS + 1 if ctx.ults and ctx.rules.get("ult") else 1
    best: dict = {}
    for i in range(n):
        best[(i, 0, 0)] = (ds[i][4], None, None, {})          # ここから始める
        for j in range(i):
            dt = ds[i][0] - ds[j][0]
            if dt <= 1e-6:                                      # 同じ時刻どうしはつながない
                continue
            d = _dist(ds[i][1:3], ds[j][1:3], ctx.aspect)
            gap = 0.01 * max(0.0, dt - 5.0)      # 間が空くほど少しだけ割り引く（遠い点どうしを無理につながない）
            run_ok = ctx.can_run(j, i, d, dt)
            for k in range(K):
                for u in range(U):
                    st = best.get((j, k, u))
                    if st is None:
                        continue
                    base = st[0] + ds[i][4] - gap
                    if run_ok:                                  # 走る
                        _relax(best, (i, k, u), base, (j, k, u), None, st[3])
                    elif ctx.rules:                             # 跳ぶ
                        for kind, c, is_ult, meta in _options(ctx, j, i, d, st[3], _path_back(best, ds, (j, k, u))):
                            nk, nu = (k, u + 1) if is_ult else (k + 1, u)
                            if nk < K and nu < U:
                                _relax(best, (i, nk, nu), base - c, (j, k, u), kind, meta)
    return best


def chain_and_jumps(dets: list, scale: float, agent: str | None = None, aspect: float = 1.0,
                    speed: float = SPEED, slack: float = SLACK, min_score: float = 0.58, rules: dict | None = None,
                    ults: list[float] | None = None, rivals: list | None = None,
                    walls=None,
                    ability_jump_run_pad: bool = False) -> tuple[list, list[dict]]:
    """dets: [(t, x, y, score[, 割り引き])]（時刻順でなくてもよい）。返り値 (鎖 [(t, x, y, score)], 跳躍の一覧)。

    遷移は 2 種類：走る（距離 ≤ RUN×SPEED×scale×dt + SLACK×scale。コストは空きの割引だけ。walls があれば
    直線が壁に塞がれているときは床の上を回り込む道のりで測る）と、
    跳ぶ（エージェント別の規則 rules（既定 JUMP[agent]）を満たすときだけ、コスト C を引く）。
    DP の状態は（点, 使った跳躍の回数 0〜MAX_JUMPS, ウルトの窓の中の跳躍の回数）。同じ時刻どうし（dt=0）はつながない。
    ults: ウルトの使用時刻（dets と同じ時刻の軸）。rivals: 相手チームの同名エージェントの検出 [(t, x, y)]。
    跳躍の一覧は [{"t": 着地の時刻, "from": (x, y), "to": (x, y), "kind": 種類}]。"""
    ds = _unique(dets, min_score)
    if not ds:
        return [], []
    if rules is None:
        rules = JUMP.get(agent or "", {})
    ctx = _Ctx(ds, scale, aspect, speed * scale * RUN.get(agent or "", 1.0), slack * scale, rules, ults, rivals,
               walls, ability_jump_run_pad=ability_jump_run_pad)
    best = _dp(ctx)
    s = max(best, key=lambda q: best[q][0])
    out, jumps = [], []
    while s is not None:
        _sc, pv, kind, _m = best[s]
        d = ds[s[0]]
        out.append(d[:4])
        if kind is not None:
            o = ds[pv[0]]
            jumps.append({"t": d[0], "from": (o[1], o[2]), "to": (d[1], d[2]), "kind": kind})
        s = pv
    out.reverse()
    jumps.reverse()
    # 1 点だけの鎖は、よく似ているときだけ使う
    if len(out) == 1 and out[0][3] < 0.6:
        return [], []
    return out, jumps


def best_chain(dets: list, scale: float, agent: str | None = None, aspect: float = 1.0, speed: float = SPEED,
               slack: float = SLACK, min_score: float = 0.58, **kw) -> list[tuple[float, float, float, float]]:
    """chain_and_jumps の鎖だけ。scale: スポーン間の距離（ミニマップの正規化座標）。"""
    return chain_and_jumps(dets, scale, agent, aspect, speed, slack, min_score, **kw)[0]


def resample(chain: list[tuple[float, float, float, float]], times: list[float], max_gap: float = 12.0,
             hold: float = 3.0, reach=None, aspect: float = 1.0, tp_times=None, walls=None,
             lone_times=None, lone_hold: float | None = None,
             kinds: dict | None = None,
             pre_hold: float | None = None,
             drop_unfixable: bool = False,
             interp_max_dist: float | None = None,
             interp_max_detour: float | None = None,
             interp_max_turn_deg: float | None = None,
             scale: float | None = None,
             unknown: dict | None = None,
             ) -> list[tuple[float, float, float, float, str]]:
    """鎖を times の時刻に並べ直す。[(t, x, y, conf, "det"|"interp"|"tp")]。
    鎖の点から 1 秒以内の時刻はその点（det）、点と点のあいだ（max_gap 秒以内）は直線で補間（interp）、
    最初の点の前・最後の点の後は hold 秒までそのまま（pre_hold 指定時は最初の点の前を min(hold, pre_hold)）。
    reach（dt → 走って届く距離）を渡すと、隣の 2 点がその dt で走って届かない区間（跳躍）は直線で滑らせず、
    前の点の位置のまま（interp）にして、次の点の時刻で切り替える（drop_unfixable=True なら点を出さず不明にする）。
    tp_times（採用した跳躍の着地の時刻）の点は src を "tp" にする。着地より 0.5 秒以上前の時刻は、着地の点ではなく
    跳ぶ前の位置のまま。
    walls（壁の形）を渡すと、直線が壁に塞がれる区間は床の上の道（walls.path）に沿って補間し、道が無いか
    道のりが走って届かない（reach）ときは前の点の位置のまま（drop_unfixable=True なら不明にする）。
    interp_max_dist / interp_max_detour / interp_max_turn_deg で不確実性の高い補間区間を不明に落とせる。
    unknown に dict を渡すと、点を出さなかった時刻の理由を記録する。
    また鎖の点に寄せるのは 0.5 秒以内だけにする（1 秒寄せると、回り込みに数秒かかる区間が 1 歩で壁を越える）。
    lone_times（孤立した点の時刻。lone_points）と lone_hold を渡すと、その点は前後の点との補間（滑り）の端にせず、
    lone_hold 秒までだけその場に保持する（相手側の普通の点は、鎖の端と同じく hold 秒まで保持）。"""
    if not chain:
        return []
    tps = {round(float(x), 3) for x in tp_times or ()}
    lones = {round(float(x), 3) for x in lone_times or ()} if lone_hold is not None else set()

    def hold_of(d) -> float:
        return float(lone_hold) if round(d[0], 3) in lones else hold

    def pre_hold_of(d) -> float:
        h = hold_of(d)
        return h if pre_hold is None else min(h, float(pre_hold))

    snap = 1.0 if walls is None else 0.5
    paths: dict = {}
    out = []
    for t in times:
        near = min(chain, key=lambda d: abs(d[0] - t))
        if abs(near[0] - t) <= snap:
            if round(near[0], 3) not in tps:
                out.append((t, near[1], near[2], near[3], "det"))
                continue
            prior = [d for d in chain if d[0] < near[0] - 1e-6]
            if t >= near[0] - 0.5 or not prior:
                out.append((t, near[1], near[2], near[3], "tp"))
            else:
                a = prior[-1]
                out.append((t, a[1], a[2], round(min(a[3], near[3]) * 0.8, 2), "interp"))
                if kinds is not None:
                    kinds[t] = "pre_tp"
            continue
        before = [d for d in chain if d[0] <= t]
        after = [d for d in chain if d[0] >= t]
        if before and after and lones and (round(before[-1][0], 3) in lones or round(after[0][0], 3) in lones):
            a, b = before[-1], after[0]          # 孤立した点が端の区間は滑らせず、近い方の点を保持の秒数まで
            ok = [d for d in (a, b) if abs(t - d[0]) <= hold_of(d)]
            if ok:
                d = min(ok, key=lambda q: abs(t - q[0]))
                out.append((t, d[1], d[2], round(d[3] * 0.7, 2), "interp"))
                if kinds is not None:
                    kinds[t] = "hold"
            elif unknown is not None:
                unknown[t] = "hold_exceeded"
            continue
        if before and after:
            a, b = before[-1], after[0]
            dt = b[0] - a[0]
            if dt > max_gap:
                if unknown is not None:
                    unknown[t] = "long_gap"
                continue
            conf = round(min(a[3], b[3]) * 0.8, 2)
            d_str = _dist(a[1:3], b[1:3], aspect)
            if reach is not None and d_str > reach(dt):
                if drop_unfixable:
                    if unknown is not None:
                        unknown[t] = "unreachable_gap"
                    continue
                out.append((t, a[1], a[2], conf, "interp"))
                if kinds is not None:
                    kinds[t] = "interp_between"
                continue
            w = (t - a[0]) / max(1e-6, dt)
            if walls is None:
                pl = None
                plen = d_str
            else:
                if (a[0], b[0]) not in paths:
                    paths[(a[0], b[0])] = _floor_path(walls, a, b, reach, aspect)
                pl = paths[(a[0], b[0])]
                if pl is None:
                    if drop_unfixable:
                        if unknown is not None:
                            unknown[t] = "wall_blocked"
                        continue
                    out.append((t, a[1], a[2], conf, "interp"))
                    if kinds is not None:
                        kinds[t] = "interp_between"
                    continue
                plen = _polylen(pl, aspect)
                if (interp_max_detour is not None and walls.blocked(a[1:3], b[1:3])
                        and d_str > 1e-6 and (plen / d_str) > float(interp_max_detour)):
                    if unknown is not None:
                        unknown[t] = "wall_blocked"
                    continue
            if interp_max_dist is not None and scale is not None and scale > 0 and plen > float(interp_max_dist) * scale:
                if unknown is not None:
                    unknown[t] = "wall_blocked" if (walls is not None and walls.blocked(a[1:3], b[1:3])) else "high_displacement"
                continue
            if interp_max_turn_deg is not None and (walls is None or not walls.blocked(a[1:3], b[1:3])):
                if _is_sharp_turn(chain, len(before) - 1, a, b, float(interp_max_turn_deg), aspect, scale):
                    if unknown is not None:
                        unknown[t] = "sharp_turn"
                    continue
            if walls is None:
                x, y = a[1] + (b[1] - a[1]) * w, a[2] + (b[2] - a[2]) * w
            else:
                x, y = _point_on(pl, w, aspect)
            out.append((t, x, y, conf, "interp"))
            if kinds is not None:
                kinds[t] = "interp_between"
            continue
        if before:
            if t - before[-1][0] <= hold_of(before[-1]):
                d = before[-1]
                out.append((t, d[1], d[2], round(d[3] * 0.7, 2), "interp"))
                if kinds is not None:
                    kinds[t] = "hold"
            elif unknown is not None:
                unknown[t] = "hold_exceeded"
        elif after:
            if after[0][0] - t <= pre_hold_of(after[0]):
                d = after[0]
                out.append((t, d[1], d[2], round(d[3] * 0.7, 2), "interp"))
                if kinds is not None:
                    kinds[t] = "hold"
            elif unknown is not None:
                unknown[t] = "ungrounded_start"
    return out


def drop_lone_weak(dets: list, gap: float, min_keep: float, min_score: float = 0.58,
                   max_span: float | None = None,
                   scale: float | None = None, agent: str | None = None, aspect: float = 1.0,
                   spatial_gap: float | None = None, spatial_dist: float | None = None) -> list:
    """同じエージェントの前後の検出（点が min_score 以上・別の時刻）から gap 秒以上離れた孤立した検出のうち、
    点が min_keep 未満のものを落とす。dets: [(t, x, y, score[, 割り引き])]。
    max_span を指定すると、gap 秒未満で繋がるクラスタ全体の時間幅が max_span 秒以下で
    その中に min_keep 以上の点が 1 つも無い孤立弱クラスタも落とす。
    spatial_gap と scale を指定すると、時間的には孤立していても、保持される強い検出から
    spatial_gap 秒以内かつ走って届く距離（および spatial_dist*scale 以内）にあれば残す。"""
    if max_span is None:
        ts = sorted({round(float(d[0]), 6) for d in dets if d[3] >= min_score})

        def lone(t: float) -> bool:
            return all(abs(u - t) >= gap - LONE_EPS for u in ts if abs(u - t) > 1e-6)
        kept = [d for d in dets if not (d[3] < min_keep and lone(round(float(d[0]), 6)))]
        if spatial_gap is not None and scale is not None:
            keep_set = {round(float(d[0]), 6) for d in kept}
            anchors = [d for d in kept if d[3] >= min_score]
            max_sd = float(spatial_dist) * scale if spatial_dist is not None else math.inf
            for d in dets:
                tk = round(float(d[0]), 6)
                if tk in keep_set or d[3] < min_score:
                    continue
                if any(0 < abs(o[0] - d[0]) <= float(spatial_gap) + LONE_EPS
                       and _dist(d[1:3], o[1:3], aspect) <= min(run_reach(abs(o[0] - d[0]), scale, agent), max_sd)
                       for o in anchors):
                    keep_set.add(tk)
            return [d for d in dets if round(float(d[0]), 6) in keep_set or d[3] >= min_keep]
        return kept

    good = sorted((d for d in dets if d[3] >= min_score), key=lambda x: x[0])
    if not good:
        return [d for d in dets if d[3] >= min_keep]
    groups: list[list] = [[good[0]]]
    for d in good[1:]:
        if d[0] - groups[-1][-1][0] < gap - LONE_EPS:
            groups[-1].append(d)
        else:
            groups.append([d])
    keep_ts = set()
    for g in groups:
        span = g[-1][0] - g[0][0]
        if any(d[3] >= min_keep for d in g) or span > max_span + LONE_EPS:
            for d in g:
                keep_ts.add(round(float(d[0]), 6))
    if spatial_gap is not None and scale is not None and keep_ts:
        anchors = [d for d in good if round(float(d[0]), 6) in keep_ts or d[3] >= min_keep]
        max_sd = float(spatial_dist) * scale if spatial_dist is not None else math.inf
        for d in good:
            tk = round(float(d[0]), 6)
            if tk in keep_ts:
                continue
            if any(0 < abs(o[0] - d[0]) <= float(spatial_gap) + LONE_EPS
                   and _dist(d[1:3], o[1:3], aspect) <= min(run_reach(abs(o[0] - d[0]), scale, agent), max_sd)
                   for o in anchors):
                keep_ts.add(tk)
    return [d for d in dets if round(float(d[0]), 6) in keep_ts or d[3] >= min_keep]


def drop_early_enemy(dets: list, start: float, early_sec: float, own_spawn: tuple[float, float],
                     enemy_spawn: tuple[float, float], aspect: float = 1.0,
                     ults: list[float] | None = None, max_score: float = 0.75) -> list:
    """開幕 early_sec 秒以内に、ウルト記録無しで自陣より敵側スポーンに著しく近い弱い検出を落とす。"""
    out = []
    for d in dets:
        t = float(d[0])
        if start <= t <= start + early_sec and d[3] < max_score:
            has_ult = any(float(u) <= t + 1.0 for u in (ults or ()))
            if not has_ult:
                de = _dist(d[1:3], enemy_spawn, aspect)
                do = _dist(d[1:3], own_spawn, aspect)
                if de < do * 0.55:
                    continue
        out.append(d)
    return out


def effective_lone_gap(lone_gap: float | None, every: float | None) -> float | None:
    """孤立の判定に実際に使う lone_gap。max(lone_gap, every + LONE_GRID_MARGIN)。
    config の lone_gap（4.0 秒）は約 1 秒格子の照合が前提。格子が粗い（本番 track_every=5.0）と、通常の格子の間隔だけで
    全検出が「孤立」になって落ちるので、実行時に格子の間隔より長く底上げする。every が None なら build の既定 BUILD_EVERY。
    lone_gap が None（孤立の扱いを切）ならそのまま None。"""
    if lone_gap is None:
        return None
    ev = BUILD_EVERY if every is None else float(every)
    return max(float(lone_gap), ev + LONE_GRID_MARGIN)


def lone_points(chain: list, gap: float) -> list[float]:
    """鎖の点のうち、前の点・後の点（無ければ無限に遠い）の両方から gap 秒以上離れた点の時刻。
    鎖の端は片側が無いので、もう片側だけで決まる（開始直後の 1 点のあと長く途切れる型＝Split R1 の Omen を拾うため）。"""
    out = []
    for k, d in enumerate(chain):
        prev_gap = d[0] - chain[k - 1][0] if k > 0 else math.inf
        next_gap = chain[k + 1][0] - d[0] if k + 1 < len(chain) else math.inf
        if prev_gap >= gap - LONE_EPS and next_gap >= gap - LONE_EPS:
            out.append(d[0])
    return out


def _floor_path(walls, a, b, reach, aspect: float):
    """鎖の点 a → b の床の上の道 [(x, y), …]。道が無い・道のりが reach(dt) を超えるなら None。"""
    pl = walls.path(a[1:3], b[1:3])
    if pl is None:
        return None
    if reach is not None and len(pl) > 2 and _polylen(pl, aspect) > reach(b[0] - a[0]):
        return None
    return pl


def _is_sharp_turn(chain: list, idx_a: int, a, b, lim_deg: float, aspect: float, scale: float | None) -> bool:
    """区間 a→b の前後ベクトルと区間ベクトル間の最大折れ角が lim_deg 度を超えるか判定する。"""
    min_mv = 0.04 * (scale if scale else 1.0)
    if _dist(a[1:3], b[1:3], aspect) < min_mv:
        return False
    idx_b = idx_a + 1
    v_gap = ((b[1] - a[1]) * aspect, b[2] - a[2])
    v_in = None
    if idx_a > 0 and a[0] - chain[idx_a - 1][0] <= 4.0:
        cand_in = ((a[1] - chain[idx_a - 1][1]) * aspect, a[2] - chain[idx_a - 1][2])
        if math.hypot(cand_in[0], cand_in[1]) >= min_mv:
            v_in = cand_in
    v_out = None
    if idx_b + 1 < len(chain) and chain[idx_b + 1][0] - b[0] <= 4.0:
        cand_out = ((chain[idx_b + 1][1] - b[1]) * aspect, chain[idx_b + 1][2] - b[2])
        if math.hypot(cand_out[0], cand_out[1]) >= min_mv:
            v_out = cand_out
    return ((v_in is not None and _turn_angle_deg(v_in, v_gap) > lim_deg)
            or (v_out is not None and _turn_angle_deg(v_gap, v_out) > lim_deg)
            or (v_in is not None and v_out is not None and _turn_angle_deg(v_in, v_out) > lim_deg))


def _turn_angle_deg(v1: tuple[float, float], v2: tuple[float, float]) -> float:
    n1 = math.hypot(v1[0], v1[1])
    n2 = math.hypot(v2[0], v2[1])
    if n1 <= 1e-9 or n2 <= 1e-9:
        return 0.0
    cos_a = max(-1.0, min(1.0, (v1[0] * v2[0] + v1[1] * v2[1]) / (n1 * n2)))
    return math.degrees(math.acos(cos_a))


def _polylen(pl: list, aspect: float) -> float:
    return sum(_dist(p, q, aspect) for p, q in zip(pl, pl[1:]))


def _point_on(pl: list, w: float, aspect: float) -> tuple[float, float]:
    from .walls import point_on
    return point_on(pl, w, aspect)


def drop_outliers(pts: list, reach, aspect: float = 1.0, skip=None, walls=None,
                  kinds: dict | None = None) -> tuple[list, list[float]]:
    """格子に並べた軌跡 [(t, x, y, conf, src)] の、孤立した 1 点の外れ値を前後の中点に置き換える（src は interp）。
    条件：前後の点（並びの隣）が、走って届く距離（reach(後 − 前)）以内なのに、
    その点だけが前・後の両方から、走って届く距離の 2 倍以上離れている。
    skip(t) が真の時刻は対象外（ウルトの時間窓などのため）。採用した跳躍の着地（src "tp"）と、その直前の点も対象外。
    walls（壁の形）があれば、置き換える点は床の上の道の中ほど（道が無ければ前の点）。
    返り値 (新しい軌跡, 置き換えた時刻)。"""
    out = list(pts)
    fixed: list[float] = []
    for k in range(1, len(pts) - 1):
        p0, p, p1 = out[k - 1], pts[k], pts[k + 1]
        if (skip is not None and skip(p[0])) or p[4] == "tp" or p1[4] == "tp":
            continue
        if _dist(p0[1:3], p1[1:3], aspect) > reach(p1[0] - p0[0]):
            continue
        if (_dist(p[1:3], p0[1:3], aspect) >= 2 * reach(p[0] - p0[0])
                and _dist(p[1:3], p1[1:3], aspect) >= 2 * reach(p1[0] - p[0])):
            mx, my = (p0[1] + p1[1]) / 2, (p0[2] + p1[2]) / 2
            if walls is not None:
                pl = walls.path(p0[1:3], p1[1:3])
                mx, my = (p0[1], p0[2]) if pl is None else _point_on(pl, 0.5, aspect)
            out[k] = (p[0], mx, my, round(min(p0[3], p1[3]) * 0.8, 2), "interp")
            fixed.append(p[0])
            if kinds is not None:
                kinds[p[0]] = "outlier"
    return out, fixed


def _penalties(frames: list, icon_frac: float | None, aspect: float) -> dict:
    """検出ごとの割り引き {(フレームの番号, 検出の番号): 量}。overlap=True か tier "gray" で OVERLAP_PENALTY、
    同じ時刻に味方（同じチームの別のエージェント）の検出がアイコン直径の ALLY_NEAR 倍以内にあれば、さらに OVERLAP_PENALTY。"""
    out: dict = {}
    near = ALLY_NEAR * icon_frac if icon_frac else None
    for fi, (_t, found) in enumerate(frames):
        found = found or []
        for ei, e in enumerate(found):
            if not e.get("agent"):
                continue
            pen = OVERLAP_PENALTY if (e.get("overlap") or e.get("tier") == "gray") else 0.0
            if near is not None and any(
                    o is not e and o.get("agent") and o.get("team") == e.get("team") and o.get("agent") != e.get("agent")
                    and _dist((float(o["x"]), float(o["y"])), (float(e["x"]), float(e["y"])), aspect) <= near
                    for o in found):
                pen += OVERLAP_PENALTY
            if pen:
                out[(fi, ei)] = pen
    return out


def _dets_by_key(frames: list, icon_frac: float | None, aspect: float) -> dict:
    """{(team, agent): [(t, x, y, score, 割り引き)]}。"""
    pens = _penalties(frames, icon_frac, aspect)
    by: dict = {}
    for fi, (t, found) in enumerate(frames):
        for ei, e in enumerate(found or []):
            if e.get("agent") and e.get("team") in (1, 2):
                by.setdefault((int(e["team"]), e["agent"]), []).append(
                    (float(t), float(e["x"]), float(e["y"]), float(e.get("score") or 0), pens.get((fi, ei), 0.0)))
    return by


def _anchor_teams(by: dict, start: float, spawns: dict, attack_team: int, aspect: float,
                  swapped: dict | None = None) -> None:
    """両チームに同名エージェントがいるペアについて、開幕 5 秒の検出重心が両方とも逆側スポーンに
    著しく近い（交差パターン）ときだけ、2 キーの検出リストを入れ替える。
    誤判定を防ぐため、入れ替え候補が 3 ペア以上の場合はどのペアも入れ替えない。"""
    def reversed_side(c: tuple[float, float], team: int) -> bool:
        is_atk = team == attack_team
        own_sp = spawns["attack"] if is_atk else spawns["defense"]
        en_sp = spawns["defense"] if is_atk else spawns["attack"]
        return _dist(c, en_sp, aspect) < _dist(c, own_sp, aspect) * 0.55

    candidates = []
    for ag in sorted({a for _, a in by}):
        k1, k2 = (1, ag), (2, ag)
        if k1 not in by or k2 not in by:
            continue
        e1 = [d for d in by[k1] if start <= d[0] <= start + 5.0]
        e2 = [d for d in by[k2] if start <= d[0] <= start + 5.0]
        if not e1 or not e2:
            continue
        c1 = (sum(d[1] for d in e1) / len(e1), sum(d[2] for d in e1) / len(e1))
        c2 = (sum(d[1] for d in e2) / len(e2), sum(d[2] for d in e2) / len(e2))
        if reversed_side(c1, 1) and reversed_side(c2, 2):
            candidates.append((k1, k2))

    if len(candidates) >= 3:
        return
    for k1, k2 in candidates:
        by[k1], by[k2] = by[k2], by[k1]
        if swapped is not None:
            swapped[k1] = 2
            swapped[k2] = 1


def _snap_to_floor(pt: tuple[float, float], walls) -> tuple[float, float]:
    """点が床の外にあるとき、walls.walk 上で最も近い床画素の中心（正規化座標）へ補正する。"""
    if walls is None or walls.on_floor(pt):
        return pt
    ys, xs = np.nonzero(walls.walk)
    if not ys.size:
        return pt
    px = float(pt[0]) * walls.W
    py = float(pt[1]) * walls.H
    d2 = (xs.astype(float) - px) ** 2 + (ys.astype(float) - py) ** 2
    i = int(np.argmin(d2))
    return ((float(xs[i]) + 0.5) / walls.W, (float(ys[i]) + 0.5) / walls.H)


def _backfill_start(pts: list, times: list[float], start: float, own_sp: tuple[float, float],
                    reach, aspect: float, walls, spawn_window: float = 8.0,
                    max_gap: float = MAX_GAP, kinds: dict | None = None) -> list:
    """最初の実点より前の格子時刻（0 <= t - start < t_first）をスポーン位置から補完する。
    既存の hold 点と重なる区間は後方補完側で置き換える。
    到達不可（pl is None）または dt > max_gap のときは、spawn_window 以内のみスポーン固定で補完する。"""
    if not pts:
        return pts
    first = next((p for p in pts if p[4] != "interp"), pts[0])
    t1 = first[0]
    dt = t1 - start
    if dt <= 1e-6:
        return pts
    fill_ts = [t for t in times if start - 1e-6 <= t < t1 - 1e-6]
    if not fill_ts:
        return pts
    sp = _snap_to_floor(own_sp, walls)
    conf = round(first[3] * 0.75, 2)
    if _dist(sp, first[1:3], aspect) > reach(dt):
        pl = None
    elif walls is not None:
        pl = _floor_path(walls, (start, sp[0], sp[1]), first, reach, aspect)
    else:
        pl = [sp, (first[1], first[2])]
    capped = pl is None or dt > max_gap
    if capped:
        fill_ts = [t for t in fill_ts if t - start <= spawn_window + 1e-6]
        if not fill_ts:
            return pts
        pl_use = None
    else:
        pl_use = pl
    prefix = []
    for t in fill_ts:
        if pl_use is None:
            x, y = sp
        else:
            w = (t - start) / dt
            if walls is not None:
                x, y = _point_on(pl_use, w, aspect)
            else:
                x = sp[0] + (first[1] - sp[0]) * w
                y = sp[1] + (first[2] - sp[1]) * w
        prefix.append((t, x, y, conf, "interp"))
        if kinds is not None:
            kinds[t] = "backfill"
    if capped:
        rest = [p for p in pts if p[0] >= t1 - 1e-6 or p[0] > start + spawn_window + 1e-6]
    else:
        rest = [p for p in pts if p[0] >= t1 - 1e-6]
    return prefix + rest


def _unid_entry(tf: float, start: float, u: dict, reason: str) -> dict:
    """ID 未確定点（id=None）の出力用コンパクト辞書。"""
    return {
        "t": round(tf - start, 1),
        "x": round(float(u["x"]), 4),
        "y": round(float(u["y"]), 4),
        "team": u.get("team"),
        "agent": None,
        "id": None,
        "score": round(float(u.get("score") or 0.0), 3),
        "color": u.get("color"),
        "rim": u.get("rim", u.get("color")),
        "overlap": bool(u.get("overlap")),
        "yolo_conf": u.get("yolo_conf"),
        "guess": u.get("guess"),
        "reason": reason,
    }


def _solve_hungarian(cost_mat: np.ndarray) -> list[tuple[int, int]]:
    """コスト行列の最小重み 1 対 1 割当を返す。"""
    n, m = cost_mat.shape
    if n == 0 or m == 0:
        return []
    try:
        from scipy.optimize import linear_sum_assignment
        r, c = linear_sum_assignment(cost_mat)
        return list(zip(r.tolist(), c.tolist()))
    except Exception:
        order = sorted((float(cost_mat[i, j]), i, j) for i in range(n) for j in range(m))
        used_r, used_c, out = set(), set(), []
        for _, i, j in order:
            if i in used_r or j in used_c:
                continue
            used_r.add(i)
            used_c.add(j)
            out.append((i, j))
        return out


def _snap_geo_dist(p_xy: tuple[float, float], u_xy: tuple[float, float], reach_lim: float,
                   aspect: float, walls) -> float | None:
    """直線および壁あり測地距離が reach_lim 以内なら距離を、超過なら None を返す。"""
    d = _dist(p_xy, u_xy, aspect)
    if d > reach_lim:
        return None
    if walls is None:
        return d
    g = walls.geo(p_xy, u_xy, d)
    return g if g <= reach_lim else None


def _snap_cell_cost(
    *,
    u: dict,
    s_face: float,
    tf: float,
    team: int,
    agent: str,
    tc: str | None,
    opp_tc: str | None,
    prev_p: tuple | None,
    next_p: tuple | None,
    start: float,
    scale: float,
    aspect: float,
    walls,
    spawns: dict | None,
    attack_team: int | None,
    spawn_window: float,
    snap_w_face: float,
    snap_w_dist: float,
    snap_w_color: float,
    snap_soft_rim: bool,
) -> tuple[float, float, float] | None:
    """選手 k と未確定候補 u の単一ペアの割当コスト (total_cost, dist_cost, color_cost) を計算する。実行不可なら None。"""
    face_cost = 1.0 - max(0.0, min(1.0, s_face))
    u_col = u.get("color")
    rs = u.get("rim_scores") or {}
    if u_col == "yellow" or tc is None:
        color_cost = 0.0
    elif not snap_soft_rim:
        if u_col != tc:
            return None
        color_cost = 0.0
    else:
        if not rs:
            color_cost = 0.0 if u_col == tc else 1.0
        else:
            own_r = float(rs.get(tc, 0.0))
            opp_r = float(rs.get(opp_tc, 0.0)) if opp_tc else 0.0
            if own_r >= opp_r:
                color_cost = 0.0
            else:
                color_cost = min(1.5, (opp_r - own_r) / 0.20)
                if u.get("overlap"):
                    color_cost *= 0.5

    u_xy = (float(u["x"]), float(u["y"]))
    if prev_p is not None and next_p is not None:
        dt_prev = tf - float(prev_p[0])
        dt_next = float(next_p[0]) - tf
        r_prev = run_reach(dt_prev, scale, agent)
        r_next = run_reach(dt_next, scale, agent)
        g_prev = _snap_geo_dist(prev_p[1:3], u_xy, r_prev, aspect, walls)
        g_next = _snap_geo_dist(next_p[1:3], u_xy, r_next, aspect, walls)
        if g_prev is None or g_next is None:
            return None
        w = dt_prev / max(1e-6, dt_prev + dt_next)
        if walls is not None:
            pl = walls.path(prev_p[1:3], next_p[1:3])
            p_exp = _point_on(pl, w, aspect) if pl is not None else (
                prev_p[1] + (next_p[1] - prev_p[1]) * w,
                prev_p[2] + (next_p[2] - prev_p[2]) * w,
            )
        else:
            p_exp = (
                prev_p[1] + (next_p[1] - prev_p[1]) * w,
                prev_p[2] + (next_p[2] - prev_p[2]) * w,
            )
        d_exp = _dist(p_exp, u_xy, aspect)
        dist_cost = min(
            1.0,
            0.5 * (d_exp / max(0.18 * scale, 1e-6))
            + 0.5 * max(g_prev / max(r_prev, 1e-6), g_next / max(r_next, 1e-6)),
        )
    elif prev_p is not None:
        dt_prev = tf - float(prev_p[0])
        r_prev = run_reach(dt_prev, scale, agent)
        g_prev = _snap_geo_dist(prev_p[1:3], u_xy, r_prev, aspect, walls)
        if g_prev is None:
            return None
        dist_cost = min(
            1.0,
            0.5 * (g_prev / max(r_prev, 1e-6))
            + 0.5 * min(1.0, g_prev / max(0.25 * scale, 1e-6)),
        )
    elif next_p is not None:
        dt_next = float(next_p[0]) - tf
        r_next = run_reach(dt_next, scale, agent)
        g_next = _snap_geo_dist(next_p[1:3], u_xy, r_next, aspect, walls)
        if g_next is None:
            return None
        dist_cost = min(
            1.0,
            0.5 * (g_next / max(r_next, 1e-6))
            + 0.5 * min(1.0, g_next / max(0.25 * scale, 1e-6)),
        )
    elif spawns is not None and attack_team in (1, 2) and (tf - start) <= float(spawn_window):
        own_sp = spawns["attack"] if team == attack_team else spawns["defense"]
        r_sp = run_reach(max(1.0, tf - start), scale, agent)
        g_sp = _snap_geo_dist(own_sp, u_xy, r_sp, aspect, walls)
        if g_sp is None:
            return None
        dist_cost = min(1.0, 0.4 + 0.6 * (g_sp / max(r_sp, 1e-6)))
    else:
        dist_cost = 0.85

    total_cost = float(snap_w_face) * face_cost + float(snap_w_dist) * dist_cost + float(snap_w_color) * color_cost
    return total_cost, dist_cost, color_cost


def _roster_snap(
    *,
    unid_by_frame: list[tuple[float, list[dict]]],
    frames: list[tuple[float, list[dict]]],
    by: dict,
    anchor_chains: dict,
    deaths: dict | None,
    roster: dict[int, list[str]] | list[tuple[int, str]] | None,
    color_team: dict[str, int] | None,
    start: float,
    scale: float,
    aspect: float,
    icon_frac: float | None,
    walls,
    spawns: dict | None,
    attack_team: int | None,
    spawn_window: float,
    snap_w_face: float,
    snap_w_dist: float,
    snap_w_color: float,
    snap_max_cost: float,
    snap_min_face: float,
    snap_min_margin: float,
    snap_min_yolo_conf: float,
    snap_soft_rim: bool,
    snap_max_gap: float,
    snap_bidirectional: bool,
    require_anchor: bool = False,
    unidentified: list[dict] | None,
    snapped: dict | None,
) -> dict[tuple[int, str], list[tuple[float, float, float, float]]]:
    """フレーム単位のロスター拘束ハンガリアン法で id=None 点を未確定生存選手へスナップする。"""
    roster_keys: list[tuple[int, str]] = []
    seen_rk: set[tuple[int, str]] = set()
    if isinstance(roster, dict):
        for tm in sorted(roster):
            for ag in (roster.get(tm) or ()):
                k = (int(tm), str(ag))
                if k[0] in (1, 2) and k[1] and k not in seen_rk:
                    seen_rk.add(k)
                    roster_keys.append(k)
    elif roster is not None:
        for item in roster:
            k = (int(item[0]), str(item[1]))
            if k[0] in (1, 2) and k[1] and k not in seen_rk:
                seen_rk.add(k)
                roster_keys.append(k)
    else:
        for k in sorted(by):
            if k not in seen_rk:
                seen_rk.add(k)
                roster_keys.append(k)
        for k in sorted(deaths or ()):
            if k[0] in (1, 2) and k[1] and k not in seen_rk:
                seen_rk.add(k)
                roster_keys.append(k)
        for _tf, us in unid_by_frame:
            for u in us:
                for c in (u.get("face_candidates") or ()):
                    tm, ag = c.get("team"), c.get("agent")
                    if tm in (1, 2) and ag:
                        k = (int(tm), str(ag))
                        if k not in seen_rk:
                            seen_rk.add(k)
                            roster_keys.append(k)

    team_color: dict[int, str] = {}
    if color_team:
        for c_name, tm in color_team.items():
            if c_name in ("warm", "cool") and tm in (1, 2):
                team_color[int(tm)] = str(c_name)
    else:
        votes: dict[int, dict[str, int]] = {1: {"warm": 0, "cool": 0}, 2: {"warm": 0, "cool": 0}}
        for _tf, found_fr in frames:
            for e_fr in (found_fr or ()):
                tm, col = e_fr.get("team"), e_fr.get("color")
                if e_fr.get("agent") and tm in (1, 2) and col in ("warm", "cool"):
                    votes[int(tm)][str(col)] += 1
        for tm in (1, 2):
            if votes[tm]["warm"] > votes[tm]["cool"]:
                team_color[tm] = "warm"
            elif votes[tm]["cool"] > votes[tm]["warm"]:
                team_color[tm] = "cool"

    active_chains: dict[tuple[int, str], list] = {k: list(ch) for k, ch in anchor_chains.items()}
    snapped_by_key: dict[tuple[int, str], list[tuple[float, float, float, float]]] = {}
    dup_tol = 0.25 * float(icon_frac or 0.058)
    big = 1e6

    for tf, us in unid_by_frame:
        confirmed_pts_t = [
            (float(p[1]), float(p[2]))
            for ch in active_chains.values()
            for p in ch
            if abs(float(p[0]) - tf) <= 0.5
        ]
        cand_u: list[dict] = []
        for u in us:
            y_conf = float(u.get("yolo_conf") or 0.0)
            if y_conf < float(snap_min_yolo_conf):
                if unidentified is not None:
                    unidentified.append(_unid_entry(tf, start, u, "low_yolo_conf"))
                continue
            ux, uy = float(u["x"]), float(u["y"])
            if any(_dist((ux, uy), cp, aspect) <= dup_tol for cp in confirmed_pts_t):
                if unidentified is not None:
                    unidentified.append(_unid_entry(tf, start, u, "dup_confirmed"))
                continue
            cand_u.append(u)

        if not cand_u:
            continue

        rem_players: list[tuple[int, str]] = []
        for k in roster_keys:
            if require_anchor and not anchor_chains.get(k):
                continue
            cut = (deaths or {}).get(k)
            if cut is not None and tf >= float(cut):
                continue
            if any(abs(float(p[0]) - tf) <= 0.5 for p in active_chains.get(k, ())):
                continue
            rem_players.append(k)

        if not rem_players:
            if unidentified is not None:
                for u in cand_u:
                    unidentified.append(_unid_entry(tf, start, u, "no_rem_players"))
            continue

        face_maps: list[dict[tuple[int, str], float]] = []
        for u in cand_u:
            fcs = u.get("face_candidates")
            if fcs is not None:
                fm = {
                    (int(c["team"]), str(c["agent"])): float(c["score"])
                    for c in fcs if c.get("team") in (1, 2) and c.get("agent")
                }
            else:
                fm = {}
                if u.get("guess"):
                    for tm in ((int(u["team"]),) if u.get("team") in (1, 2) else (1, 2)):
                        fm[(tm, str(u["guess"]))] = float(u.get("score") or 0.0)
            face_maps.append(fm)

        m_cnt, n_cnt = len(rem_players), len(cand_u)
        cost_mat = np.full((m_cnt, n_cnt + m_cnt), big, dtype=float)
        cost_mat[:, n_cnt:] = float(snap_max_cost)
        cell_info: dict[tuple[int, int], tuple[float, float, float]] = {}

        for pi, k in enumerate(rem_players):
            team, agent = k
            tc = team_color.get(team)
            opp_tc = "cool" if tc == "warm" else ("warm" if tc == "cool" else None)
            a_ch = active_chains.get(k, ())
            n_ch = anchor_chains.get(k, ())
            prev_candidates = [p for p in a_ch if float(p[0]) < tf - 1e-6 and tf - float(p[0]) <= float(snap_max_gap)]
            prev_p = prev_candidates[-1] if prev_candidates else None
            next_p = None
            if snap_bidirectional:
                next_candidates = [p for p in n_ch if float(p[0]) > tf + 1e-6 and float(p[0]) - tf <= float(snap_max_gap)]
                next_p = next_candidates[0] if next_candidates else None

            for ui, u in enumerate(cand_u):
                s_face = face_maps[ui].get(k, 0.0)
                if s_face < float(snap_min_face):
                    continue
                res = _snap_cell_cost(
                    u=u, s_face=s_face, tf=tf, team=team, agent=agent, tc=tc, opp_tc=opp_tc,
                    prev_p=prev_p, next_p=next_p, start=start, scale=scale, aspect=aspect,
                    walls=walls, spawns=spawns, attack_team=attack_team, spawn_window=spawn_window,
                    snap_w_face=snap_w_face, snap_w_dist=snap_w_dist, snap_w_color=snap_w_color,
                    snap_soft_rim=snap_soft_rim,
                )
                if res is None:
                    continue
                total_cost, dist_cost, color_cost = res
                cost_mat[pi, ui] = total_cost
                cell_info[(pi, ui)] = (s_face, dist_cost, color_cost)

        pairs = _solve_hungarian(cost_mat)
        matched_col_cost: dict[int, float] = {}
        for r_i, c_i in pairs:
            if c_i < n_cnt and cost_mat[r_i, c_i] < float(snap_max_cost):
                matched_col_cost[r_i] = float(cost_mat[r_i, c_i])
            else:
                matched_col_cost[r_i] = math.inf

        accepted_u: set[int] = set()
        reject_reasons: dict[int, str] = {}
        for pi, ui in pairs:
            if ui >= n_cnt:
                continue
            u = cand_u[ui]
            c_val = float(cost_mat[pi, ui])
            if c_val >= float(snap_max_cost):
                reject_reasons[ui] = "infeasible" if c_val >= big * 0.5 else "below_snap_thr"
                continue
            if float(snap_min_margin) > 0.0:
                sec_c = min(
                    (float(cost_mat[pi2, ui]) for pi2 in range(m_cnt)
                     if pi2 != pi and cost_mat[pi2, ui] < big * 0.5
                     and matched_col_cost.get(pi2, math.inf) >= float(cost_mat[pi2, ui]) - 1e-9),
                    default=math.inf,
                )
                if sec_c - c_val < float(snap_min_margin):
                    reject_reasons[ui] = "snap_margin"
                    continue
            k = rem_players[pi]
            s_face, dist_cost, color_cost = cell_info[(pi, ui)]
            pt = (tf, float(u["x"]), float(u["y"]), max(round(s_face, 2), 0.50))
            snapped_by_key.setdefault(k, []).append(pt)
            ch_list = active_chains.setdefault(k, [])
            ch_list.append(pt)
            ch_list.sort(key=lambda x: float(x[0]))
            accepted_u.add(ui)
            if snapped is not None:
                snapped.setdefault(k, []).append({
                    "t": round(tf - start, 1),
                    "x": round(float(u["x"]), 4),
                    "y": round(float(u["y"]), 4),
                    "cost": round(c_val, 4),
                    "face": round(s_face, 3),
                    "dist_cost": round(dist_cost, 3),
                    "color_cost": round(color_cost, 3),
                    "color": u.get("color"),
                    "yolo_conf": u.get("yolo_conf"),
                })

        if unidentified is not None:
            for ui, u in enumerate(cand_u):
                if ui in accepted_u:
                    continue
                if ui in reject_reasons:
                    rsn = reject_reasons[ui]
                else:
                    # ダミー列 (snap_max_cost < big) への退避で未割当となった候補は列最小コストから理由を確定する
                    min_c = float(cost_mat[:, ui].min()) if m_cnt > 0 else big
                    rsn = "infeasible" if min_c >= big * 0.5 else "below_snap_thr"
                unidentified.append(_unid_entry(tf, start, u, rsn))

    return snapped_by_key


def build(frames: list[tuple[float, list[dict]]], start: float, end: float, scale: float,
          every: float | None = BUILD_EVERY,
          aspect: float = 1.0, deaths: dict | None = None, fixed: dict | None = None, skip=None,
          ults: dict | None = None, jumps: dict | None = None, icon_frac: float | None = None,
          rules: dict | None = None, walls=None, lone_gap: float | None = None,
          lone_score: float | None = None, lone_hold: float | None = None,
          lone_span: float | None = None, early_enemy_sec: float | None = None,
          spawns: dict | None = None, attack_team: int | None = None,
          rescue_missing: bool = False, anchor_teams: bool = False,
          backfill_start: bool = False, spawn_window: float = 8.0,
          rescued: dict | None = None, swapped: dict | None = None,
          interp_kind: dict | None = None,
          interp_max_gap: float | None = None,
          interp_max_dist: float | None = None,
          interp_max_detour: float | None = None,
          interp_max_turn_deg: float | None = None,
          drop_unfixable_interp: bool = False,
          max_hold: float | None = None,
          pre_hold: float | None = None,
          unknown_reasons: dict | None = None,
          lone_spatial_gap: float | None = None,
          lone_spatial_dist: float | None = None,
          ability_jump_run_pad: bool = False,
          roster: dict[int, list[str]] | list[tuple[int, str]] | None = None,
          color_team: dict[str, int] | None = None,
          unidentified: list[dict] | None = None,
          snapped: dict | None = None,
          roster_snap: bool = False,
          snap_w_face: float = 0.45,
          snap_w_dist: float = 0.35,
          snap_w_color: float = 0.20,
          snap_max_cost: float = 0.55,
          snap_min_face: float = 0.42,
          snap_min_margin: float = 0.0,
          snap_min_yolo_conf: float = 0.25,
          snap_soft_rim: bool = True,
          snap_max_gap: float = 12.0,
          snap_bidirectional: bool = True,
          snap_rechain: bool = False) -> dict:
    """1 ラウンドぶんの照合結果 [(時刻, agents.match の結果)] から、エージェントごとの軌跡。
    返り値 {(team, agent): [(開始からの秒, x, y, conf, src)]}。src は det / interp / tp（採用した跳躍の着地）。
    deaths: {(team, agent): 死んだ時刻} があれば、その時刻以降の検出は鎖に入れず、格子もそこで切る。
    ults: {(team, agent): [ウルトの使用時刻]}（frames と同じ時刻の軸）。Omen のウルトの窓に使う。
    rules: エージェント別の跳躍の規則の表（既定 JUMP。jump_rules で config の上書きを重ねたもの）。
    icon_frac: アイコンの直径（高さの比）。味方の検出と重なる検出の割り引きに使う（無ければその割り引きはしない）。
    鎖を格子に並べるとき、走って届かない区間は直線で補間せず、孤立した外れ値は前後の中点に置き換える（drop_outliers）。
    fixed に dict を渡すと、置き換えた点を {(team, agent): [開始からの秒]} で足す。
    jumps に dict を渡すと、採用した跳躍を {(team, agent): [{"t": 開始からの秒, "from", "to", "kind"}]} で足す。
    skip(team, agent, 時刻) が真の点は外れ値の置き換えの対象外。
    walls: 壁の形（vreplay.walls.Walls）。走る遷移・補間・外れ値の置き換えが壁を越えないようにする（無ければ従来どおり）。
    lone_gap（秒）: 同じエージェントの前後の検出から lone_gap 秒以上離れた孤立した検出の扱い（None で切＝従来どおり）。
      lone_score: 点がこれ未満の孤立した検出は鎖に入れない（None なら落とさない）。
      lone_hold: 鎖の中で孤立した点（lone_points）は、保持をこの秒数までにし、前後の点との補間の端にしない（None なら制限しない）。
      孤立の判定（drop_lone_weak の 1 点・クラスタの連結、lone_points）には実効値 effective_lone_gap(lone_gap, every)
      = max(lone_gap, every + 1.0) を使う（格子が粗いときに通常の格子の間隔を孤立とみないためのガード）。
      lone_span（クラスタの時間幅の上限）はそのまま。
    every: 格子の間隔（秒）。None なら BUILD_EVERY。
    rescue_missing: True のとき、主ループで軌跡が得られなかったキーを緩和条件（1: drop_lone_weak なし、2: min_score=0.45）で組み直す。
      rescued に dict を渡すと救済したキーを {(team, agent): 段数} で記録する。
    anchor_teams: True かつ spawns・attack_team があるとき、両チーム同名エージェントの開幕 5 秒重心が両方逆側なら検出を入れ替える。
      swapped に dict を渡すと入れ替えたキーを {(team, agent): 相手チーム} で記録する。
    backfill_start: True かつ spawns・attack_team があるとき、最初の点より前の格子時刻をスポーン位置から補完する。"""
    every = BUILD_EVERY if every is None else float(every)
    gap = effective_lone_gap(lone_gap, every)
    table = JUMP if rules is None else rules
    by = _dets_by_key(frames, icon_frac, aspect)
    out = {}
    missed = []
    anchor_chains: dict = {}
    anchor_jumps: dict = {}
    anchor_use_lone: dict = {}
    anchor_cuts: dict = {}
    anchor_dets_base: dict = {}
    anchor_rivals: dict = {}
    has_spawns = bool(spawns and attack_team in (1, 2) and "attack" in spawns and "defense" in spawns)
    if anchor_teams and has_spawns:
        _anchor_teams(by, start, spawns, attack_team, aspect, swapped)
    times = []
    e = 0.0
    while start + e <= end + 1e-6:
        times.append(start + e)
        e += every

    def finalize(key, ch, jp, cut, use_lone, record_anchor=False):
        ts = [t for t in times if cut is None or t < cut]

        def reach(dt, _a=key[1]):
            return run_reach(dt, scale, _a)
        lt = lone_points(ch, gap) if use_lone and gap is not None and lone_hold is not None else None
        kinds: dict | None = {} if interp_kind is not None else None
        unk: dict | None = {} if unknown_reasons is not None else None
        mgap = MAX_GAP if interp_max_gap is None else float(interp_max_gap)
        mhold = 3.0 if max_hold is None else float(max_hold)
        pts = resample(ch, ts, max_gap=mgap, hold=mhold, reach=reach, aspect=aspect,
                       tp_times=[j["t"] for j in jp], walls=walls,
                       lone_times=lt, lone_hold=lone_hold if use_lone else None, kinds=kinds,
                       pre_hold=pre_hold, drop_unfixable=drop_unfixable_interp,
                       interp_max_dist=interp_max_dist, interp_max_detour=interp_max_detour,
                       interp_max_turn_deg=interp_max_turn_deg, scale=scale, unknown=unk)
        sk = (lambda t, _k=key: skip(_k[0], _k[1], t)) if skip is not None else None
        pts, fx = drop_outliers(pts, reach, aspect=aspect, skip=sk, walls=walls, kinds=kinds)
        if backfill_start and has_spawns and pts:
            own_sp = spawns["attack"] if key[0] == attack_team else spawns["defense"]
            pts = _backfill_start(pts, ts, start, own_sp, reach, aspect, walls,
                                  spawn_window=spawn_window, max_gap=MAX_GAP, kinds=kinds)
        if not pts:
            if unknown_reasons is not None and unk is not None:
                uk = {round(t - start, 1): unk.get(t, "dropped_empty") for t in ts}
                if uk:
                    unknown_reasons[key] = uk
            return False
        if record_anchor:
            # 格子時刻上で drop_outliers / lone_points に置換・除外された点は確定アンカーから外し out[key] と整合させる
            # （5秒格子等の間引き時でも格子外 1 秒点は位置連続性アンカーとして保持する）
            ts_set = {round(float(t), 6) for t in ts}
            det_ts = {round(float(p[0]), 6) for p in pts if p[4] in ("det", "tp")}
            ch_eff = [p for p in ch if (round(float(p[0]), 6) not in ts_set) or (round(float(p[0]), 6) in det_ts)]
            if ch_eff:
                anchor_chains[key] = ch_eff
                anchor_jumps[key] = jp
                anchor_use_lone[key] = use_lone
        if fx and fixed is not None:
            fixed[key] = [round(t - start, 1) for t in fx]
        if jp and jumps is not None:
            jumps[key] = [{"t": round(j["t"] - start, 1), "from": [round(v, 4) for v in j["from"]],
                           "to": [round(v, 4) for v in j["to"]], "kind": j["kind"]} for j in jp]
        if interp_kind is not None and kinds is not None:
            ks = {round(t - start, 1): kinds[t] for t, _x, _y, _c, s in pts if s == "interp" and t in kinds}
            if ks:
                interp_kind[key] = ks
        if unknown_reasons is not None and unk is not None:
            present = {round(p[0], 6) for p in pts}
            uk = {round(t - start, 1): unk[t] for t in ts if t in unk and round(t, 6) not in present}
            if uk:
                unknown_reasons[key] = uk
            else:
                unknown_reasons.pop(key, None)
        out[key] = [(round(t - start, 1), round(x, 4), round(y, 4), c, s) for t, x, y, c, s in pts]
        return True

    for key, dets in by.items():
        cut = (deaths or {}).get(key)
        if cut is not None:
            dets = [d for d in dets if d[0] < cut]
        if early_enemy_sec is not None and has_spawns:
            is_atk = key[0] == attack_team
            own_sp = spawns["attack"] if is_atk else spawns["defense"]
            en_sp = spawns["defense"] if is_atk else spawns["attack"]
            dets = drop_early_enemy(dets, start, early_enemy_sec, own_sp, en_sp,
                                    aspect=aspect, ults=(ults or {}).get(key))
        dets_base = dets
        anchor_cuts[key] = cut
        anchor_dets_base[key] = dets_base
        if gap is not None and lone_score is not None:
            dets = drop_lone_weak(dets, gap, lone_score, max_span=lone_span,
                                  scale=scale, agent=key[1], aspect=aspect,
                                  spatial_gap=lone_spatial_gap, spatial_dist=lone_spatial_dist)
        rivals = [d[:3] for d in by.get((3 - key[0], key[1]), [])]
        anchor_rivals[key] = rivals
        ch, jp = chain_and_jumps(dets, scale, agent=key[1], aspect=aspect, rules=table.get(key[1], {}),
                                 ults=(ults or {}).get(key), rivals=rivals, walls=walls,
                                 ability_jump_run_pad=ability_jump_run_pad)
        if not ch or not finalize(key, ch, jp, cut, True, record_anchor=True):
            if rescue_missing and dets_base:
                missed.append((key, dets_base, cut, rivals))

    for key, dets_base, cut, rivals in missed:
        for stage, min_sc in ((1, 0.58), (2, 0.45)):
            ch, jp = chain_and_jumps(dets_base, scale, agent=key[1], aspect=aspect, min_score=min_sc,
                                     rules=table.get(key[1], {}), ults=(ults or {}).get(key),
                                     rivals=rivals, walls=walls,
                                     ability_jump_run_pad=ability_jump_run_pad)
            if ch and finalize(key, ch, jp, cut, False, record_anchor=True):
                if rescued is not None:
                    rescued[key] = stage
                break

    unid_by_frame: list[tuple[float, list[dict]]] = []
    for t_fr, found_fr in sorted(frames, key=lambda x: float(x[0])):
        tf = float(t_fr)
        if tf < start - 1e-6 or tf > end + 1e-6:
            continue
        us = [e_u for e_u in (found_fr or []) if e_u.get("agent") is None]
        if us:
            unid_by_frame.append((tf, us))

    if not roster_snap:
        if unidentified is not None:
            for tf, us in unid_by_frame:
                for u in us:
                    unidentified.append(_unid_entry(tf, start, u, str(u.get("reason") or "unidentified")))
    elif unid_by_frame:
        snapped_by_key = _roster_snap(
            unid_by_frame=unid_by_frame,
            frames=frames,
            by=by,
            anchor_chains=anchor_chains,
            deaths=deaths,
            roster=roster,
            color_team=color_team,
            start=start,
            scale=scale,
            aspect=aspect,
            icon_frac=icon_frac,
            walls=walls,
            spawns=spawns if has_spawns else None,
            attack_team=attack_team,
            spawn_window=spawn_window,
            snap_w_face=snap_w_face,
            snap_w_dist=snap_w_dist,
            snap_w_color=snap_w_color,
            snap_max_cost=snap_max_cost,
            snap_min_face=snap_min_face,
            snap_min_margin=snap_min_margin,
            snap_min_yolo_conf=snap_min_yolo_conf,
            snap_soft_rim=snap_soft_rim,
            snap_max_gap=snap_max_gap,
            snap_bidirectional=snap_bidirectional,
            require_anchor=not snap_rechain,
            unidentified=unidentified,
            snapped=snapped,
        )
        for key, s_pts in snapped_by_key.items():
            if not s_pts:
                continue
            if not snap_rechain and not anchor_chains.get(key):
                continue
            cut = (deaths or {}).get(key)
            if fixed is not None:
                fixed.pop(key, None)
            if jumps is not None:
                jumps.pop(key, None)
            if interp_kind is not None:
                interp_kind.pop(key, None)
            if unknown_reasons is not None:
                unknown_reasons.pop(key, None)
            if snap_rechain:
                base_dets = list(anchor_dets_base.get(key) or ())
                for st_t, st_x, st_y, st_sc in s_pts:
                    base_dets.append((st_t, st_x, st_y, max(st_sc, 0.58), 0.0))
                if gap is not None and lone_score is not None:
                    cand_dets = drop_lone_weak(
                        base_dets, gap, lone_score, max_span=lone_span,
                        scale=scale, agent=key[1], aspect=aspect,
                        spatial_gap=lone_spatial_gap, spatial_dist=lone_spatial_dist,
                    )
                else:
                    cand_dets = base_dets
                rivals = anchor_rivals.get(key) or [d[:3] for d in by.get((3 - key[0], key[1]), [])]
                ch2, jp2 = chain_and_jumps(
                    cand_dets, scale, agent=key[1], aspect=aspect, min_score=0.45,
                    rules=table.get(key[1], {}), ults=(ults or {}).get(key),
                    rivals=rivals, walls=walls, ability_jump_run_pad=ability_jump_run_pad,
                )
                if not ch2 or not finalize(key, ch2, jp2, cut, False):
                    if key in anchor_chains:
                        finalize(key, anchor_chains[key], anchor_jumps.get(key, []), cut, anchor_use_lone.get(key, True))
            else:
                merged_map: dict[int, tuple[float, float, float, float]] = {}
                for pt in anchor_chains.get(key, ()):
                    merged_map[int(round(float(pt[0]) * 1000))] = tuple(pt[:4])
                for pt in s_pts:
                    tk_ms = int(round(float(pt[0]) * 1000))
                    if tk_ms not in merged_map:
                        merged_map[tk_ms] = tuple(pt[:4])
                merged_ch = [merged_map[k_ms] for k_ms in sorted(merged_map)]
                finalize(key, merged_ch, anchor_jumps.get(key, []), cut, anchor_use_lone.get(key, False))
    if unknown_reasons is not None:
        for key in by:
            if key not in out and key not in unknown_reasons:
                cut = (deaths or {}).get(key)
                ts = [t for t in times if cut is None or t < cut]
                if ts:
                    unknown_reasons[key] = {round(t - start, 1): "no_valid_chain" for t in ts}
    return out


def at(track: list, e: float, tol: float = 2.6):
    """軌跡の、開始から e 秒にいちばん近い点（tol 秒以内）。"""
    if not track:
        return None
    p = min(track, key=lambda q: abs(q[0] - e))
    return p if abs(p[0] - e) <= tol else None


def path_length(track: list, aspect: float = 1.0) -> float:
    return sum(_dist(a[1:3], b[1:3], aspect) for a, b in zip(track, track[1:]))
