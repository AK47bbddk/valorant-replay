"""プレイブックを Notion にも書く（チーム内でよく使う形にそろえる）。

ページの形（例：「delight split vyse comp」）
  # 概要
    ## ATK summary   … 方針の箇条書き（Claude があればその文章、なければ strong / weak point から）
    [ATK のデータベース] … 1 行 = 1 つの型（初動の配置の型・セット・ポストプラント）。名前は「1-3-1 MID デフォルト」など
    ## DEF summary
    [DEF のデータベース] … 初動の配置の型・リテイク
  ## メモ            … 解説の言及・weak point・データの量

データベースの各行のページは、左に説明（回数・勝率・形・コールアウト・その後の展開）、
右にその型のときの位置（マップ画像に重ねたもの）を並べ、その下に例のラウンドの動画と、
動画のすぐ下にトグルで畳んだそのラウンドの分析（勝因・ミニマップ GIF・開始時の配置図・購入と武器・キル・ULT）を置く。
"""
from __future__ import annotations

import re
from collections import Counter
from pathlib import Path

from . import deck as D
from .notion import Notion, _bullet, _columns, _h, _img, _para, _rt, round_blocks

ATTACK, DEFENSE = D.ATTACK, D.DEFENSE


def page_id(s: str) -> str | None:
    """Notion のページ URL か ID から 32 桁の ID。"""
    if not s:
        return None
    m = re.findall(r"[0-9a-f]{32}", s.replace("-", "").lower())
    return m[-1] if m else None


def _video(url: str) -> dict:
    return {"type": "video", "video": {"type": "external", "external": {"url": url}}}


def _db(nt: Notion, parent: str, title: str, kind_options: list[str] | None = None) -> str:
    r = nt.req("POST", "/databases", {
        "parent": {"type": "page_id", "page_id": parent}, "is_inline": True,
        "title": [_rt(title)],
        "initial_data_source": {"properties": {
            "名前": {"title": {}},
            "種類": {"select": {"options": [{"name": n} for n in (kind_options or D.KINDS)]}},
            "形": {"multi_select": {}},                  # 人数の形（1-3-1・A1 Mid3 B1）
            "言及": {"multi_select": {}},                # 解説が口にした言葉（数字とは分ける）
            "回数": {"number": {}},
            "勝率": {"number": {"format": "percent"}},
            "購入": {"multi_select": {}},
        }}})
    return r["data_sources"][0]["id"]


class _Uploader:
    """1 冊を書くあいだ、同じ画像は 1 回だけアップロードする（例のラウンドは複数の型に出てくる）。"""

    def __init__(self, nt: Notion):
        self.nt, self.ids = nt, {}

    def __call__(self, path) -> str | None:
        if not path or not Path(path).exists():
            return None
        key = str(path)
        if key not in self.ids:
            try:
                self.ids[key] = self.nt.upload(key)
            except Exception:
                self.ids[key] = None
        return self.ids[key]


def _round_toggle(r: dict, rep: dict | None, up) -> dict | None:
    """例のラウンドの動画の下に置く、畳んだ「このラウンドの分析」。"""
    if not rep:
        return None
    rr = next((x for x in rep.get("rounds") or [] if int(x.get("n") or 0) == int(r["n"])), None)
    if rr is None:
        return None
    a = rr.get("assets") or {}
    uploads = {p: up(p) for p in a.values() if p}
    kids = []
    bits = []
    if (r.get("rtype") or {}).get("label"):
        bits.append(f"組み立て：{r['rtype']['label']}")
    if r.get("setup"):
        bits.append(f"初動の形：{r['setup'].get('name')}" + (f"（{r['setup']['shape']}）" if r["setup"].get("shape") else ""))
    if (r.get("branch") or {}).get("tag"):
        bits.append(f"攻め先：{r['branch']['tag']}")
    if r.get("opp_setup"):
        bits.append(f"相手の形：{r['opp_setup'].get('name')}")
    if bits:
        kids.append(_para(_rt("　".join(bits), bold=True)))
    kids += round_blocks(rep, rr, uploads, flat=True)
    title = (f"このラウンドの分析（{r.get('tag')} vs {r.get('opp_tag')} {r.get('map')} R{r['n']}"
             f"・ミニマップ GIF・配置図・キル・武器・ULT）")
    return {"type": "toggle", "toggle": {"rich_text": [_rt(title)], "children": kids[:100]}}


def _row(nt: Notion, ds: str, g: dict, body_left: list, img_path: Path | None,
         examples: list[dict], reps: dict | None = None, up=None):
    """1 行＝1 つの型（deck.playbook_rows の 1 要素）。"""
    n, w = g["n"], g["w"]
    buys = sorted(b for b in (g.get("buys") or {}) if b and b != "?")
    pg = nt.create_page(ds, {
        "名前": {"title": [_rt(g["name"])]}, "種類": {"select": {"name": g["kind"]}},
        "形": {"multi_select": [{"name": t[:100]} for t in dict.fromkeys(g.get("tags") or []) if t][:4]},
        "言及": {"multi_select": [{"name": t[:100]} for t in dict.fromkeys(g.get("mentions") or []) if t][:4]},
        "回数": {"number": n}, "勝率": {"number": round(w / n, 3) if n else None},
        "購入": {"multi_select": [{"name": b} for b in buys]}})
    left = list(body_left)
    up = up or _Uploader(nt)
    fid = up(img_path) if img_path else None
    right = [_img(fid, "この型のときの位置（全ラウンドの重ね合わせ）")] if fid else []
    cl = _columns(left, right)
    nt.append(pg["id"], [cl] if cl else left)
    # 例のラウンド：動画のすぐ下に、そのラウンドの分析をトグルで畳んで置く
    # （トグルの中に横並びは入れられない＝入れ子の段数の制限。画像は縦に並べる）
    ex = []
    for r in examples:
        ex.append(_para(_rt(f"vs {r['opp_tag']} R{r['n']}（{'勝ち' if r['win'] else '負け'}"
                            + (f"・{r['reason_main']}" if r.get("reason_main") else "") + "）", bold=True)))
        ex.append(_video(r["yt"]))
        tg = _round_toggle(r, (reps or {}).get((str(r["match_id"]), r["order"])), up)
        if tg:
            ex.append(tg)
    for b in ex:                                        # トグルの中身が多いので 1 つずつ送る
        nt.append(pg["id"], [b])


def _plan_blocks(rows: list[dict], side: str, label: str) -> list[dict]:
    """12R の組み立て（何ラウンド目に何をしがちか・試合ごとの並び）と、攻撃なら同じ初動の形からの分岐。"""
    d = D.plan_data(rows).get(side)
    out = []
    if d:
        ps = d["summary"]
        out.append(_h(3, f"{label} 12R の組み立て"))
        for i in range(1, 13):
            c = ps["by_idx"].get(i)
            if not c:
                continue
            w, n = d["wins"].get(i, [0, 0])
            ult = ps["ult_rate"].get(i, 0.0)
            out.append(_bullet(_rt(f"{i}R 目　", bold=True),
                               _rt("・".join(f"{t} {v}" for t, v in c.most_common(3))
                                   + f"　勝ち {w}/{n}　ULT 平均 {ult:.1f}"
                                   + (f"（ULTラウンド {ps['ult_rounds'][i]}）" if ps["ult_rounds"].get(i) else ""))))
        for name, cnt in (("ピストル勝ちの 2R", ps["after_pistol_win"]), ("ピストル負けの 2R", ps["after_pistol_loss"])):
            if cnt:
                out.append(_para(_rt(f"{name}：" + "・".join(f"{t} {v}" for t, v in cnt.most_common()), color="gray")))
        for (dt, opp, mp, h), rs in list(d["seqs"].items())[-4:]:
            out.append(_bullet(_rt(f"vs {opp} {h}　", bold=True),
                               _rt(" → ".join(f"{r['rtype']['label']}{'○' if r['win'] else '✗'}" for r in rs))))
    if side == ATTACK:
        bg = [g for g in D.branch_groups(rows) if g["n"] >= 2]
        if bg:
            out.append(_h(3, "同じ初動の形からの分岐"))
            for g in bg[:8]:
                tags = "・".join(f"{t} {c}" for t, c in g["tags"].most_common())
                seq = "、".join(f"{r['opp_tag']} R{r['n']} {(r.get('branch') or {}).get('tag') or '?'}"
                               f"{'○' if r['win'] else '✗'}" for r in g["rows"][:8])
                out.append(_bullet(_rt(f"{g['name']}（{g['shape']}）　{g['w']}/{g['n']} 勝・フェイク {len(g['fakes'])}　",
                                       bold=True), _rt(f"{tags}｜{seq}")))
    return out


def _code(shape: str) -> str:
    """'A1 Mid3 B1' → '1-3-1'（A-MID-B の人数）。中身は tactics.shape_code。"""
    from . import tactics
    return tactics.shape_code(shape)


def _examples(rows: list[dict], k: int = 3) -> list[dict]:
    rs = [r for r in rows if r.get("yt")]
    rs.sort(key=lambda r: (not r["win"], str(r["date"]), r["n"]))
    return rs[:k]


def _caster_tags(rows: list[dict]) -> list[str]:
    c = Counter(t for r in rows for t in (r.get("caster") or {}).get("tags", []))
    return [t for t, _ in c.most_common(3)]


def _summary_lines(llm_text: str | None, side_label: str, strong: list[dict], weak: list[dict]) -> list[dict]:
    """その側（ATK／DEF）の要約。LLM の文章が無い・途中で切れていた側だけ、従来の箇条書きに戻す。"""
    part = []
    if llm_text:
        from . import llm as L
        part = [_bullet(_rt(x)) for x in L.sections(llm_text).get(side_label) or []]
        if len(part) >= 2:
            return part
    out = part + [_bullet(_rt("強み：", bold=True), _rt(p["title"])) for p in strong]
    out += [_bullet(_rt("弱み：", bold=True), _rt(p["title"])) for p in weak]
    return out or [_para(_rt("まだデータが少なく、はっきりした傾向は出ていません", color="gray"))]


def _howto_blocks(cfg: dict, key: dict, rows: list[dict], prs: dict) -> list[dict]:
    """初心者がそのまま真似できるように、冊子の頭に置く「まず覚えること」。"""
    from . import howto as H
    comp = H.comp_notes(H.agent_roles(cfg, list(key.get("comp") or []), log=None))
    duty = H.duties(rows)
    out = [_h(1, "まず覚えること（この順番でそろえる）"),
           {"type": "callout", "callout": {"rich_text": [_rt(
               "5 人そろったら上から順にそろえてください。カッコの中は回数と勝率です。"
               "回数の多い型から覚えると、同じ形で練習しやすくなります。")],
               "icon": {"type": "emoji", "emoji": "🔰"}}}]
    for st in H.steps(prs[ATTACK], prs[DEFENSE], comp, duty):
        out.append(_h(3, f"{st['no']}. {st['title']}"))
        for it in st["items"]:
            out.append(_bullet(_rt(f"{it['name']}　", bold=True), _rt(it["todo"])))
    out.append(_h(3, "この構成の形"))
    out.append(_para(_rt(comp["line"])))
    for x in comp["strong"]:
        out.append(_bullet(_rt("強み：", bold=True), _rt(x)))
    for x in comp["weak"]:
        out.append(_bullet(_rt("気をつける：", bold=True), _rt(x)))
    alt = H.alternatives(comp.get("roles") or {}, cfg)
    if alt:
        out.append(_h(3, "エージェントが足りないとき（同じ役割で代える）"))
        for a in alt:
            if not a["picks"]:
                continue
            sub = f"（{a['subgroup']}）" if a.get("subgroup") else ""
            out.append(_bullet(_rt(f"{a['agent']}{sub}　", bold=True),
                               _rt("→ " + "、".join(a["picks"]))))
        out.append(_para(_rt("役割が同じというだけで、スキルの中身は違います。スモークの位置や合わせ方は"
                             "型ごとの見本の動画を見て作り直してください。", color="gray")))
    for side, label in ((ATTACK, "攻め"), (DEFENSE, "守り")):
        rs = D.reads([r for r in rows if r["side"] == side], side)
        if not rs:
            continue
        out.append(_h(3, f"相手の形を見てどうするか（{label}）"))
        for g in rs:
            out.append(_bullet(_rt(D.read_line(g, side))))
    return out


def _meta_blocks(cfg: dict, key: dict, rows: list[dict], base: list[dict]) -> list[dict]:
    """マップのメタ（知識ベース）・じゃんけんの相性（同マップの全チーム）・この構成の特徴。"""
    from . import comp as CP
    from . import hands as HN
    from . import kb as K
    kb = K.load(cfg)
    m = kb.map(key["map"])
    if any("hand" not in r for r in base):
        HN.annotate(base, kb)
    out = [_h(2, "マップのメタ（どのエリアをどう取るか）")]
    if m.get("summary"):
        out.append(_para(_rt(m["summary"])))
    for a in m.get("areas") or []:
        ev = a.get("eval") or {}
        tag = "・".join(v for v in (ev.get("distance") and f"距離{ev['distance']}", ev.get("take") and f"テイク{ev['take']}",
                                     ev.get("hold") and f"ホールド{ev['hold']}") if v)
        out.append(_bullet(_rt(f"{a['name']}　", bold=True), _rt((f"［{tag}］" if tag else "") + (a.get("note") or ""))))
    mx = HN.matrix(base)
    cells = sorted(mx["cells"].items(), key=lambda kv: -kv[1][1])[:8]
    if cells:
        out.append(_h(3, "じゃんけん：攻めの手 × 守りの手（同マップの全チーム・攻めの勝ち/回数）"))
        for (a, d), (w, n) in cells:
            edge = HN.kb_edge(m, a, d)
            out.append(_bullet(_rt(f"{a} × {d}　", bold=True),
                               _rt(f"{w}/{n}（攻め {round(100 * w / n)}%）" + (f"　見立て：{edge}有利" if edge else ""))))
    if key.get("comp"):
        rep = CP.report(key["comp"], rows, kb, key["map"])
        out.append(_h(3, "この構成の特徴"))
        for nt_ in rep["notes"]:
            if nt_.get("plan"):
                out.append(_para(_rt(nt_["plan"], bold=True)))
        for sd, lab in (("attack", "攻撃"), ("defense", "防衛")):
            for kind, ja in (("strong", "強み"), ("weak", "弱み")):
                xs = [x for nt_ in rep["notes"] for x in ((nt_.get(sd) or {}).get(kind) or [])] + rep["rules"][sd][kind]
                for x in xs[:4]:
                    out.append(_bullet(_rt(f"{lab}・{ja}：", bold=True), _rt(x)))
        for nt_ in rep["notes"]:
            for a in nt_.get("anti") or []:
                out.append(_bullet(_rt("アンチピック：", bold=True), _rt(f"{a.get('who')}（{a.get('why') or ''}）")))
        for x in rep["data"]["anti"] + rep["data"]["anti_agents"]:
            out.append(_bullet(_rt("データで苦手：", bold=True), _rt(f"{x['name']} {x['w']}/{x['n']}")))
    return out


SMOKE_MARKS = ("1:40", "1:30", "1:15", "1:00")


def _smoke_blocks(rows: list[dict]) -> list[dict]:
    """初動スモーク（各行の 'smokes'）を側ごとに数えた見出しと箇条書き。全行 0 件なら空リスト。"""
    out = []
    for side, label in ((ATTACK, "ATK"), (DEFENSE, "DEF")):
        srows = [r for r in rows or [] if isinstance(r, dict) and r.get("side") == side]
        sms = [s for r in srows for s in (r.get("smokes") or []) if isinstance(s, dict)]
        if not sms:
            continue
        n_with = sum(1 for r in srows if any(isinstance(s, dict) for s in (r.get("smokes") or [])))
        areas = Counter(str(s.get("area") or s.get("zone") or "不明") for s in sms)
        marks = Counter(str(s.get("mark") or "不明") for s in sms)
        mark_order = [m for m in SMOKE_MARKS if marks.get(m)] + sorted(m for m in marks if m not in SMOKE_MARKS)
        out.append(_bullet(_rt(f"{label}　", bold=True),
                           _rt(f"{len(srows)} ラウンド中 {n_with} ラウンドでスモーク　合計 {len(sms)} 個")))
        out.append(_bullet(_rt(f"{label} エリア別：", bold=True),
                           _rt("・".join(f"{a} {c}" for a, c in areas.most_common(8)))))
        out.append(_bullet(_rt(f"{label} 時刻別：", bold=True),
                           _rt("・".join(f"{m} {marks[m]}" for m in mark_order))))
    return [_h(3, "初動スモーク傾向")] + out if out else []


def export(nt: Notion, cfg: dict, key: dict, rows: list[dict], base: list[dict], parent: str, img_dir: Path,
           log=print, reps: dict | None = None) -> str:
    """1 冊ぶんを Notion に書く。同じ名前のページが親の下にあれば中身を作り直す。返り値はページ URL。"""
    title = key["title"]
    pid = None
    for b in nt.children(parent):
        if b.get("type") == "child_page" and (b.get("child_page") or {}).get("title") == title:
            pid = b["id"]
            break
    if pid:
        nt.clear(pid)
    else:
        pid = nt.req("POST", "/pages", {"parent": {"page_id": parent},
                                        "properties": {"title": {"title": [_rt(title)]}}})["id"]
    maps = sorted({(r["date"], r["opp"]) for r in rows}, key=lambda x: str(x[0]))
    n_al = sum(1 for r in rows if r["aligned"])
    nt.append(pid, [{"type": "callout", "callout": {"rich_text": [_rt(
        f"{key['map']}・{' / '.join(key.get('comp') or [])}｜{len(maps)} マップ（"
        + "、".join(f"{o} {d or ''}".strip() for d, o in maps[-6:]) + f"）｜位置データ {n_al}/{len(rows)} ラウンド｜"
        "動画の自動解析から作った叩き台です")], "icon": {"type": "emoji", "emoji": "📘"}}},
        _h(1, "概要")])
    meta = D.tactics_meta(cfg, key["map"])
    up = _Uploader(nt)
    prs = {sd: D.playbook_rows([r for r in rows if r["side"] == sd], sd) for sd in (ATTACK, DEFENSE)}
    nt.append(pid, _howto_blocks(cfg, key, rows, prs))
    try:
        nt.append(pid, _meta_blocks(cfg, key, rows, base))
    except Exception as e:                      # メタの節が書けなくても、型のデータベースは書く
        log(f"  Notion：メタの節を書けませんでした（{e}）")
    for side, label in ((ATTACK, "ATK"), (DEFENSE, "DEF")):
        srows = [r for r in rows if r["side"] == side]
        ms = D.evaluate(rows, base, side)
        strong, weak = D.points(ms, True), D.points(ms, False, k=2)
        nt.append(pid, [_h(2, f"{label} summary")] + _summary_lines(key.get("llm"), label, strong, weak))
        if not srows:
            continue
        nt.append(pid, _plan_blocks(rows, side, label))
        ds = _db(nt, pid, label, D.KINDS)
        for g in prs[side]:
            left = [{"type": "callout", "callout": {"rich_text": [_rt(g.get("todo") or g["lines"][0])],
                                                    "icon": {"type": "emoji", "emoji": "🎯"}}},
                    _para(_rt(g["lines"][0], bold=True))]
            left += [_bullet(_rt(x)) for x in g["lines"][1:]]
            d = g.get("difficulty") or {}
            if d:
                left.append(_bullet(_rt(f"真似する難しさ：{d['level']}　", bold=True), _rt(d.get("note") or "")))
            if g["mentions"]:
                left.append(_bullet(_rt("解説の言及：" + "・".join(g["mentions"]))))
            # 初動の型は「5 人がどこに立つか」の図。無ければアイコン照合の配置図か、点の重ね描き
            img = None
            if g["kind"] in ("Default", "Push"):
                img = D.setup_png(cfg, key["map"], g, img_dir / f"np_{label}_{g['slug']}_set.jpg", meta, rows)
            if img is None:
                img = next((Path(b) for b in g.get("boards") or [] if Path(b).exists()), None)
            if img is None:
                im = g.get("img") or {}
                img = D.position_png(cfg, key["map"], g["rows"], im.get("mark"),
                                     img_dir / f"np_{label}_{g['slug']}.jpg", meta,
                                     plant=bool(im.get("plant")))
            _row(nt, ds, g, left, img, D._ex_rows(g["rows"]), reps, up)
    try:
        sm = _smoke_blocks(rows)
        if sm:
            nt.append(pid, [_h(2, "初動スモーク")] + sm)
    except Exception as e:                      # スモークの節が書けなくても、冊子は最後まで書く
        log(f"  Notion：初動スモークの節を書けませんでした（{e}）")
    # メモ
    memo = [_h(2, "メモ")]
    if key.get("llm"):
        from . import llm as L
        for x in (L.sections(key["llm"]).get("memo") or [])[:3]:
            memo.append(_bullet(_rt("対策：", bold=True), _rt(x)))
    it = D.intent_summary(rows)
    for side, label in ((ATTACK, "ATK"), (DEFENSE, "DEF")):
        if it.get(side):
            memo.append(_bullet(_rt(f"{label} 解説の言及：", bold=True),
                                _rt("・".join(f"{t} {c}" for t, c in it[side]["tags"]))))
            for q in it[side]["quotes"][:3]:
                memo.append(_bullet(_rt(q, color="gray")))
    for side, label in ((ATTACK, "ATK"), (DEFENSE, "DEF")):
        for p in D.points(D.evaluate(rows, base, side), False, k=2):
            memo.append(_bullet(_rt(f"{label} 弱み：", bold=True), _rt(p["title"])))
    from . import howto as H
    gl = H.glossary_for([g["name"] for sd in prs for g in prs[sd]]
                        + [g.get("todo") or "" for sd in prs for g in prs[sd]])
    if gl:
        memo.append({"type": "toggle", "toggle": {
            "rich_text": [_rt("この冊子で使っている言葉（クリックで開く）")],
            "children": [_bullet(_rt(f"{w}：", bold=True), _rt(d)) for w, d in gl]}})
    nt.append(pid, memo)
    return f"https://www.notion.so/{pid.replace('-', '')}"
