"""ミニマップからサイト・位置の傾向を拾う。

放送のミニマップに映るチーム色の点を検出し、Valorant API のコールアウト
（A/B/C サイト、Mid、スポーンなど）に近い順で分類する。座標は
ミニマップ画像の左上を (0,0)、右下を (1,1) に正規化する。

前提と限界:
- ミニマップは試合中ずっと同じ切り抜きで、北が上（または一定の向き）と仮定する。
- チーム色は暖色（赤・橙）と寒色（青・水色）の 2 系統を検出する。
- スポーン位置の点の偏りから、必要なら 90 度単位の回転・反転と
  「暖色がチーム1か」を自動で補正する。補正できないときは信頼度を下げる。
- サイト名はコールアウトとの近さで決めるため、どうしても近似になる。
  実フレームで確認できるまでは「目安」として扱う。
"""
from __future__ import annotations

import json
import math
import re
import time
from collections import Counter
from pathlib import Path
from urllib.request import urlopen

import cv2
import numpy as np

from .config import crop
from .video import iter_frames

API = "https://valorant-api.com/v1/maps"
CACHE_DAYS = 30
GRID = 16

# 放送のミニマップのアイコンの縁（赤系・青緑系）。くすんでも拾えるよう彩度・明度は低めから
WARM_RANGES = [((0, 70, 90), (14, 255, 255)), ((160, 70, 90), (179, 255, 255))]
COOL_RANGES = [((78, 50, 70), (108, 255, 255))]   # 青緑（H≈85〜95）。背景の青（H≈115）は含めない
SITE_SUPERS = {"A", "B", "C"}
# valorant-api の変換係数（xScalarToAdd など）がずれていて、コールアウトが displayIcon の床から
# 外れるマップの補正（0..1 → 0..1 のアフィン [a, b, c, d, e, f]：x' = a x + b y + c, y' = d x + e y + f）。
# Sunset は係数が仮の値（0.5 / 0.515625）らしく、スポーンが床の外・サイトが通路に落ちていた。
# TactiVal で 4 点（両スポーン・A・B）に駒を置いたボードと、TactiVal の絵＝displayIcon という対応から出した。
CALLOUT_FIX = {"sunset": (1.0029, -0.0801, 0.1319, 0.1005, 1.0385, -0.1653)}
# CALLOUT_FIX の残差で displayIcon の床から外れる地点だけ、個別の確定値で置き直す（補正後と同じ 0..1 の空間）。
# Sunset の B Boba：補正後 (0.230, 0.205) は床の外（最寄りまで 0.044）。B Site の領域アンカーなので元座標に戻す。
CALLOUT_OVERRIDE = {"sunset": {"B Boba": (0.1256, 0.3440)}}


# ---------------------------------------------------------------- API メタデータ
def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


def _cache_path(cfg: dict) -> Path:
    return Path(cfg["output"]["dir"]) / "_cache" / "valorant_maps.json"


def _fetch_maps(cfg: dict, log=None) -> list[dict] | None:
    p = _cache_path(cfg)
    if p.exists() and time.time() - p.stat().st_mtime < CACHE_DAYS * 86400:
        try:
            return json.loads(p.read_text("utf-8"))
        except Exception:
            pass
    try:
        with urlopen(API, timeout=30) as r:
            data = json.load(r)["data"]
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(data, ensure_ascii=False), "utf-8")
        return data
    except Exception as e:
        if log:
            log(f"    マップ情報を取得できませんでした（{e}）")
        return None


def load_map(name: str, cfg: dict, log=None) -> dict | None:
    """マップ名からコールアウトを読み、ミニマップ内の 0..1 座標に直す。"""
    data = _fetch_maps(cfg, log)
    if not data:
        return None
    key = _norm(name)
    m = next((x for x in data if _norm(x.get("displayName", "")) == key), None)
    if m is None:
        # VLR 側の表記ゆれ（"Corrode" など）をゆるく拾う
        m = next((x for x in data if key and (key in _norm(x.get("displayName", ""))
                                              or _norm(x.get("displayName", "")) in key)), None)
    if m is None or not m.get("callouts"):
        if log:
            log(f"    コールアウトが見つかりません: {name}")
        return None
    xm, ym = float(m.get("xMultiplier") or 0), float(m.get("yMultiplier") or 0)
    xa, ya = float(m.get("xScalarToAdd") or 0), float(m.get("yScalarToAdd") or 0)
    raw = []
    key_map = _norm(m.get("displayName", ""))
    fix = CALLOUT_FIX.get(key_map)
    ov = CALLOUT_OVERRIDE.get(key_map) or {}
    for c in m["callouts"]:
        loc = c.get("location") or {}
        x, y = float(loc.get("x") or 0), float(loc.get("y") or 0)
        region = c.get("regionName") or ""
        super_ = c.get("superRegionName") or ""
        # valorant-api の変換は x と y が入れ替わる：画像の横 = ゲームの y、画像の縦 = ゲームの x
        nx, ny = (y * xm + xa, x * ym + ya) if xm or ym else (x, y)
        if fix and (xm or ym):
            nx, ny = (fix[0] * nx + fix[1] * ny + fix[2], fix[3] * nx + fix[4] * ny + fix[5])
        label = f"{super_} {region}" if super_ in SITE_SUPERS else region
        if label in ov:                       # 補正しきれない地点だけ、個別の確定値で置き直す
            nx, ny = ov[label]
        raw.append((nx, ny, region, super_))
    xs = [p[0] for p in raw]
    ys = [p[1] for p in raw]
    inside = all(-0.25 <= v <= 1.25 for v in xs + ys)
    x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
    callouts = []
    for nx, ny, region, super_ in raw:
        if not inside:                       # 変換係数が無い・おかしいときだけ、外接矩形で 0..1 に直す
            nx = (nx - x0) / (x1 - x0) if x1 > x0 else 0.5
            ny = (ny - y0) / (y1 - y0) if y1 > y0 else 0.5
        callouts.append({"name": region, "super": super_, "x": float(nx), "y": float(ny)})
    return {
        "name": m.get("displayName") or name,
        "icon": m.get("displayIcon"),
        "callouts": callouts,
        "spawns": _spawns(callouts),
        # ゲーム内座標 ↔ 画像の 0..1 の係数（作戦ボードアプリ向けに戻すときに使う）
        "scale": {"xm": xm, "ym": ym, "xa": xa, "ya": ya, "inside": bool(inside)},
    }


def _spawns(callouts: list[dict]) -> dict[str, tuple[float, float]]:
    out = {}
    for c in callouts:
        if c["name"].lower() != "spawn":
            continue
        s = c["super"].lower()
        if "attacker" in s:
            out[ATTACK] = (c["x"], c["y"])
        elif "defender" in s:
            out[DEFENSE] = (c["x"], c["y"])
    return out


def nearest(callouts: list[dict], x: float, y: float) -> tuple[dict | None, float]:
    best, bd = None, 9.0
    for c in callouts:
        d = math.hypot(c["x"] - x, c["y"] - y)
        if d < bd:
            best, bd = c, d
    return best, bd


# ---------------------------------------------------------------- 点の検出
def _mask(hsv, ranges):
    out = np.zeros(hsv.shape[:2], np.uint8)
    for lo, hi in ranges:
        out |= cv2.inRange(hsv, np.array(lo, np.uint8), np.array(hi, np.uint8))
    return out


ICON_FRAC = 0.058          # ミニマップのアイコンの直径（切り抜きの高さに対する比）。1080p の放送で約 24px


def _rot_metrics(comp_patch: np.ndarray, area: int) -> tuple[float, float]:
    ys, xs = np.nonzero(comp_patch)
    if len(xs) <= 1:
        return 1.0, 1.0
    pts = np.column_stack([xs, ys]).astype(np.float32)
    _, (rw, rh), _ = cv2.minAreaRect(pts)
    rw1, rh1 = float(rw) + 1.0, float(rh) + 1.0
    r_asp = max(rw1, rh1) / max(1.0, min(rw1, rh1))
    r_ext = float(area) / max(1.0, rw1 * rh1)
    return r_asp, r_ext


def detect_dots(img, min_area: int = 4, max_area: int = 450, per_color: int = 5,
                icon_frac: float | None = None, *, mask: np.ndarray | None = None,
                require_minimap: bool = False, edge_tol_px: int | None = None,
                art_alpha: np.ndarray | None = None, T_art: dict | None = None) -> list[dict]:
    """選手のアイコン（チーム色の縁のついた丸い顔アイコン）を検出する。

    縁の色は試合画面の明るさでくすむので色の範囲は広めに取り、アイコン 1 つが縁の切れ目で何個にも割れないよう、
    アイコンの大きさに合わせて塊をつなげてから数える。重なった 2〜3 人は 1 つの大きな塊になるので、大きさから
    人数（k）も見積もる。``mask``・``art_alpha``/``T_art`` または ``require_minimap=True`` が指定されたときは、
    プレイ可能領域（``dot_mask``）外の候補を上位 ``per_color`` の切り捨て前に除外する。"""
    if img is None or not isinstance(img, np.ndarray) or img.size == 0 or img.ndim != 3 or img.shape[2] < 3:
        return []
    if per_color <= 0:
        return []
    h, w = img.shape[:2]
    if mask is not None and (not isinstance(mask, np.ndarray) or mask.ndim != 2 or mask.shape != (h, w)):
        return []
    from . import agent_dots as AD
    eff_icon_frac = AD._sanitize_icon_frac(icon_frac)
    has_art = bool(art_alpha is not None and isinstance(T_art, dict) and T_art.get("ok"))
    dot_mask = None
    if require_minimap:
        from . import minimap as MM
        ok, auto_mask = MM.detect_minimap_region(img, mask=mask)
        if not ok or auto_mask is None:
            return []
        _, dot_mask = MM.playable_region(
            img, mask=auto_mask, art_alpha=art_alpha, T_art=T_art, tol_px=edge_tol_px
        )
        if dot_mask is None:
            return []
    elif has_art or mask is not None:
        from . import minimap as MM
        _, dot_mask = MM.playable_region(
            img, mask=mask, art_alpha=art_alpha, T_art=T_art, tol_px=edge_tol_px
        )
        if dot_mask is None:
            return []

    if dot_mask is not None:
        from . import yolo_onnx as YO
        y_sess = YO.load_session()
        if y_sess is not None:
            yres = YO.detect_minimap_objects(
                img, session=y_sess, mask=dot_mask, art_alpha=art_alpha, T_art=T_art,
            )
            if yres is not None:
                ags = yres.get("agents") or []
                return ags[: 2 * per_color]

    learned = AD.detect_agent_dots(
        img,
        min_area=min_area,
        max_area=max_area,
        per_color=per_color,
        icon_frac=eff_icon_frac,
        dot_mask=dot_mask,
    )
    if learned is not None:
        return learned

    D = (eff_icon_frac or ICON_FRAC) * h
    hsv = cv2.cvtColor(img[:, :, :3], cv2.COLOR_BGR2HSV)
    ko = min(31, max(3, int(round(D * 0.25))) | 1)
    k_open = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (ko, ko))
    pad = ko // 2 + 1
    out = []
    for color, ranges in (("warm", WARM_RANGES), ("cool", COOL_RANGES)):
        cmask = _mask(hsv, ranges)
        k = min(51, max(3, int(D * 0.4)) | 1)
        cmask = cv2.morphologyEx(cmask, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k)))
        n, lab, stats, cents = cv2.connectedComponentsWithStats(cmask, 8)
        found = []
        for i in range(1, n):
            x, y, ww, hh, area = (int(v) for v in stats[i])
            side = max(ww, hh)
            if area < min_area or side < 0.38 * D or area < 0.09 * D * D:
                continue
            aspect_r = max(ww / max(1, hh), hh / max(1, ww))
            extent = area / max(1, ww * hh)
            patch = lab[y:y + hh, x:x + ww] == i
            r_asp, r_ext = _rot_metrics(patch, area)
            too_big = side > 3.2 * D or area > max(max_area, 12 * D * D)
            elongated = aspect_r > 2.4 or r_asp > 2.4 or (side > 1.8 * D and min(extent, r_ext) < 0.25)
            # 観戦視線・バリア線などの細長い形状や視線連結塊は選択的 MORPH_OPEN で分離を試みる
            if elongated or (too_big and (r_asp > 1.8 or min(extent, r_ext) < 0.35)):
                if side >= 0.8 * D:
                    buf = np.zeros((hh + 2 * pad, ww + 2 * pad), np.uint8)
                    buf[pad:pad + hh, pad:pad + ww] = patch.astype(np.uint8)
                    opened = cv2.morphologyEx(buf, cv2.MORPH_OPEN, k_open)[pad:pad + hh, pad:pad + ww]
                    sn, slab, sstats, sc = cv2.connectedComponentsWithStats(opened, 8)
                    for si in range(1, sn):
                        sx, sy, sww, shh, sarea = (int(v) for v in sstats[si])
                        s_side = max(sww, shh)
                        if sarea < max(min_area, int(0.18 * D * D)) or s_side < 0.50 * D:
                            continue
                        if s_side > 3.2 * D or sarea > max(max_area, 12 * D * D):
                            continue
                        spatch = slab[sy:sy + shh, sx:sx + sww] == si
                        sr_asp, sr_ext = _rot_metrics(spatch, sarea)
                        if sr_asp > 2.0 or sr_ext < 0.42:
                            continue
                        scx = float(x + sc[si][0])
                        scy = float(y + sc[si][1])
                        if dot_mask is not None:
                            cx_px = min(w - 1, max(0, int(round(scx))))
                            cy_px = min(h - 1, max(0, int(round(scy))))
                            if not dot_mask[cy_px, cx_px]:
                                continue
                        kk = int(min(3, max(1, round(s_side / (D * 1.15)))))
                        pen = (1.0 if sr_asp <= 1.8 else 0.5 / sr_asp) * (1.0 if sr_ext >= 0.40 else 0.6)
                        found.append((float(sarea) * pen, sarea, scx / w, scy / h, kk, sww, shh))
                continue
            if too_big:
                continue
            if dot_mask is not None:
                cx_px = min(w - 1, max(0, int(round(cents[i][0]))))
                cy_px = min(h - 1, max(0, int(round(cents[i][1]))))
                if not dot_mask[cy_px, cx_px]:
                    continue
            kk = int(min(3, max(1, round(side / (D * 1.15)))))
            pen = (1.0 if r_asp <= 1.8 else 0.5 / r_asp) * (1.0 if r_ext >= 0.40 else 0.6)
            found.append((float(area) * pen, area, float(cents[i][0] / w), float(cents[i][1] / h), kk, ww, hh))
        found.sort(key=lambda item: item[0], reverse=True)
        for _score, area, fx, fy, kk, ww, hh in found[:per_color]:
            out.append({"color": color, "x": fx, "y": fy, "area": area, "k": kk, "w": ww, "h": hh})
    return out


# ---------------------------------------------------------------- 向き・色の補正
def _tf(x: float, y: float, k: int) -> tuple[float, float]:
    dx, dy = x - 0.5, y - 0.5
    if k == 0:
        a, b = dx, dy
    elif k == 1:
        a, b = -dy, dx
    elif k == 2:
        a, b = -dx, -dy
    elif k == 3:
        a, b = dy, -dx
    elif k == 4:
        a, b = -dx, dy
    elif k == 5:
        a, b = dx, -dy
    elif k == 6:
        a, b = dy, dx
    else:
        a, b = -dy, -dx
    return a + 0.5, b + 0.5


ATTACK, DEFENSE = "攻撃", "防衛"


def _canon(side: str | None) -> str | None:
    if not side:
        return None
    if "攻" in side:
        return ATTACK
    if "防" in side or "衛" in side or "衞" in side:
        return DEFENSE
    return None


def _opp(side: str | None) -> str | None:
    s = _canon(side)
    return DEFENSE if s == ATTACK else ATTACK if s == DEFENSE else None


def _calibrate(early: list[dict], spawns: dict, log=print) -> tuple[int, bool, float, str]:
    """スポーン付近の点から (回転/反転, 暖色=チーム1, スコア, 説明) を選ぶ。"""
    if not spawns.get(ATTACK) or not spawns.get(DEFENSE) or len(early) < 3:
        return 0, True, 1.0, "色・向きの補正なし（材料不足）"
    best = None
    for k in range(8):
        atk = _tf(*spawns[ATTACK], k)
        dfd = _tf(*spawns[DEFENSE], k)
        for warm1 in (True, False):
            total = n = 0.0
            for s in early:
                side1 = _canon(s.get("side1"))
                if not side1 or s.get("warm") is None or s.get("cool") is None:
                    continue
                wside = side1 if warm1 else _opp(side1)
                tw = atk if wside == ATTACK else dfd
                tc = dfd if wside == ATTACK else atk
                total += math.hypot(s["warm"][0] - tw[0], s["warm"][1] - tw[1])
                total += math.hypot(s["cool"][0] - tc[0], s["cool"][1] - tc[1])
                n += 2
            if n == 0:
                continue
            score = total / n
            if best is None or score < best[0]:
                best = (score, k, warm1, int(n // 2))
    if best is None:
        return 0, True, 1.0, "色・向きの補正なし"
    score, k, warm1, n = best
    ok = n >= 3 and score <= 0.30
    msg = (f"向き {k * 45}°・暖色={'チーム1' if warm1 else 'チーム2'} "
           f"（スポーン誤差 {score:.2f}、{n} サンプル）")
    if not ok:
        msg += " → 自信なし。標準の向きで集計"
        return 0, True, score, msg
    return k, warm1, score, msg


# ---------------------------------------------------------------- 動画の解析
# ラウンドの経過秒 → タイマー表示（1:40 始まり）。プレイブックの「1:00 までに MID から減らす」などに使う
MARKS = {"1:40": 1, "1:30": 10, "1:15": 25, "1:00": 40, "0:40": 60, "0:20": 80}   # 開始からの秒
ZONE_JA = {"attacker side": "攻撃側", "defender side": "防衛側"}


def zone_of(callout: dict | None) -> str:
    if not callout:
        return "?"
    sup = callout.get("super") or ""
    if sup in SITE_SUPERS:
        return sup
    low = sup.lower()
    if "mid" in low:
        return "Mid"
    return ZONE_JA.get(low, sup or "?")


def _wanted_times(rlist: list[dict], every: float) -> list[float]:
    """ラウンドごとに、開始直前（スポーン）・タイマーの節目・一定間隔・設置直後の時刻。"""
    out = []
    for r in rlist:
        st, en = float(r["start"]), float(r["end"])
        out += [st - 5.0, st - 3.0, st - 1.0]
        # 節目は前後 1 秒も読む（アイコンの照合を数枚で確かめるため）
        out += [st + e + d for e in MARKS.values() for d in (-1.0, 0.0, 1.0) if st + e + d < en]
        e = 4.0
        while st + e < en:
            out.append(st + e)
            e += every
        if r.get("plant") is not None:
            p = float(r["plant"])
            out += [p + 1.0, p + 5.0, p + 10.0]
    return sorted(t for t in out if t >= 0)


def is_valid_minimap_frame(
    mm: np.ndarray | None,
    mask: np.ndarray | None,
    *,
    outline: np.ndarray | None = None,
    strict_shape: bool = False,
) -> bool:
    """ミニマップ枠の単一フレームが有効なミニマップ（暗転・カットアウェイでない）かを判定する。
    mask が None の場合は True。shape 不一致時は strict_shape=True なら False（旧 analyze_video 互換）、
    False なら True（縮小/別サイズ入力を弾かない）を返す。"""
    if mm is None or not isinstance(mm, np.ndarray) or mm.size == 0:
        if outline is None or not isinstance(outline, np.ndarray) or outline.size == 0:
            return False
        shape = outline.shape[:2]
    else:
        shape = mm.shape[:2]
    if mask is None:
        return True
    if mask.shape[:2] != shape:
        return not strict_shape
    from . import minimap as MM
    line = outline if outline is not None else MM._outline(mm)
    return bool(MM._frame_matches_mask(mask, line, min_f=0.30, max_line_frac=0.048))


def analyze_video(cfg: dict, path: Path, map_name: str, rounds: list[dict],
                  out_dir: Path | None = None, log=print, store=None, obs=None, alive_fn=None,
                  agent_teams: dict | None = None) -> dict | None:
    """rounds: [{"n": 1, "start": 10.0, "end": 120.0, "side1": "攻撃"|"防御", "plant": 秒|None}, ...]"""
    from . import minimap as MM
    if not rounds or path is None:
        return None
    meta = load_map(map_name, cfg, log=log)
    if not meta:
        return None
    tcfg = cfg.get("tactics") or {}
    every = max(1.0, float(tcfg.get("sample_seconds") or 6))
    spawn_window = float(tcfg.get("spawn_window_seconds") or 8)
    site_after = float(tcfg.get("site_after_seconds") or 20)
    min_area = int(tcfg.get("min_dot_area") or 4)
    max_area = int(tcfg.get("max_dot_area") or 450)

    rlist = sorted(rounds, key=lambda r: float(r["start"]))
    start = max(0.0, min(float(r["start"]) for r in rlist) - 6.0)
    end = max(float(r["end"]) for r in rlist) + 1.0
    roi = cfg["hud"]["roi"]["minimap"]
    bg_path = fit_path = None
    if out_dir:
        bg_path = Path(out_dir) / "_tactics" / f"{_norm(map_name) or 'map'}.jpg"
        fit_path = bg_path.with_name(bg_path.stem + "_fit.jpg")
        bg_path.parent.mkdir(parents=True, exist_ok=True)

    def round_of(t: float):
        for r in rlist:
            if float(r["start"]) - 6.0 <= t < float(r["end"]):
                return r
        return None

    def scan_source():
        """スキャン時に保存したミニマップを使い、動画の二度デコードを避ける。"""
        if store is not None and obs is not None and len(obs.get("t") or []) and obs.get("idx"):
            getter = getattr(store, "get_nearest", None) or store.get
            ts = np.asarray(obs["t"], float)
            used = set()
            for w in _wanted_times(rlist, every):
                j = int(np.argmin(np.abs(ts - w)))
                if abs(ts[j] - w) > max(1.5, every / 2) or j in used:
                    continue
                used.add(j)
                mm = getter(int(obs["idx"][j]), "minimap")
                if mm is None or mm.size == 0:
                    continue
                yield float(ts[j]), mm
            return
        for t, frame in iter_frames(Path(path), 1.0 / min(every, 3.0), start, end - start, hwaccel=False):
            mm = crop(frame, roi)
            if mm is not None and mm.size:
                yield t, mm

    samples: list[dict] = []
    dots: list[dict] = []
    raw: list = []
    bgs: list[np.ndarray] = []
    aspect = 1.0
    # エージェントのアイコン照合に使う、タイマーの節目のミニマップ（ラウンド・節目ごとに 1 枚）
    keep: dict = {}
    # 追跡用：開始から track_every 秒ごとに 1 枚（節目の 3 枚もあわせて使う）
    track_every = float(tcfg.get("track_every", 5) or 0)
    snap_every = float(tcfg.get("snap_every", 10) or 10)
    keep_trk: dict = {}
    # アイコンの大きさは放送（レイアウト・解像度）で違うので、最初の何枚かから見積もってから点を数える
    from . import agents as AG
    icons = AG.load_icons(cfg, [a for ags in (agent_teams or {}).values() for a in ags if a], log=log) \
        if agent_teams else {}
    icon_frac = float(tcfg.get("icon_frac") or 0) or None
    pending: list = []

    def flush():
        for t_, r_, mm_ in pending:
            raw.append((t_, r_, detect_dots(mm_, min_area, max_area, per_color=15, icon_frac=icon_frac), MM._outline(mm_)))
        pending.clear()

    n_seen = 0
    for t, mm in scan_source():
        r = round_of(t)
        if r is None or mm is None or mm.size == 0:
            continue
        if icon_frac is None:
            pending.append((t, r, mm.copy()))
            if len(pending) >= 16:
                sample = [x[2] for x in pending if x[0] >= float(x[1]["start"]) + 5][:8] or [x[2] for x in pending[:8]]
                icon_frac = (AG.estimate_icon_frac(sample, icons=icons or None, teams=agent_teams if icons else None)
                             or ICON_FRAC)
                if log:
                    log(f"    ミニマップのアイコンの大きさ：高さの {icon_frac:.3f}（{icon_frac * mm.shape[0]:.0f}px）")
                flush()
        if agent_teams and track_every > 0:
            st_ = float(r["start"])
            e_ = t - st_
            g_ = round(e_ / track_every) * track_every
            if 0 <= g_ <= float(r["end"]) - st_ + 0.5 and abs(e_ - g_) <= 1.25:
                cur = keep_trk.get((int(r["n"]), g_))
                if cur is None or abs(e_ - g_) < cur[0]:
                    keep_trk[(int(r["n"]), g_)] = (abs(e_ - g_), t, mm.copy())
        st_ = float(r["start"])
        for label, e in MARKS.items():
            if not agent_teams and label not in ("1:40", "1:30", "1:15", "1:00"):
                continue
            d_, key = abs(t - st_ - e), (int(r["n"]), label)
            if d_ <= 2.0:
                lst = keep.setdefault(key, [])
                lst.append((d_, t, mm.copy()))
                lst.sort(key=lambda x: x[0])
                del lst[3:]
        h, w = mm.shape[:2]
        aspect = w / max(1, h)
        if len(bgs) < 40 and (len(bgs) < 5 or n_seen % 7 == 0) and (not bgs or bgs[0].shape == mm.shape):
            bgs.append(mm.copy())
        n_seen += 1
        if icon_frac is not None:
            raw.append((t, r, detect_dots(mm, min_area, max_area, per_color=15, icon_frac=icon_frac), MM._outline(mm)))
    if pending:
        if icon_frac is None:
            icon_frac = AG.estimate_icon_frac([x[2] for x in pending[:8]], icons=icons or None,
                                              teams=agent_teams if icons else None) or ICON_FRAC
        flush()
    if not raw:
        return None
    # 背景：点や UI の動く部分を消すため、何枚かの中央値
    background = np.median(np.stack(bgs), axis=0).astype(np.uint8) if len(bgs) >= 3 else bgs[0]
    # 床（歩ける場所）の 2 値画像。カットアウェイ優勢なら有効ミニマップから再構築し、全滅なら終了する
    is_black_canvas = bool((background == 0).all(axis=2).mean() > 0.90 and int(MM._outline(background).sum()) == 0)
    mask = MM.map_mask(background)
    if mask is None or not MM.detect_minimap_region(background, mask=mask)[0]:
        valid_bgs: list[np.ndarray] = []
        valid_masks: list[np.ndarray] = []
        for bf in bgs:
            ok_bf, m_bf = MM.detect_minimap_region(bf)
            if ok_bf and m_bf is not None:
                valid_bgs.append(bf)
                valid_masks.append(m_bf)
        if valid_bgs:
            background = np.median(np.stack(valid_bgs), axis=0).astype(np.uint8) if len(valid_bgs) >= 3 else valid_bgs[0]
            mask = MM.map_mask(background)
            if mask is None or not MM.detect_minimap_region(background, mask=mask)[0]:
                mask = valid_masks[0]
        elif not is_black_canvas:
            return None
        else:
            mask = None
    if bg_path is not None:
        cv2.imwrite(str(bg_path), background, [cv2.IMWRITE_JPEG_QUALITY, 92])
    # 公式のマップ画像の床の縁を放送の白い縁の線に重ねる。重なれば、床・位置合わせはそれを使う
    # （放送の色から作る床は、半透明の床の後ろの試合画面の色で穴が開いたり、床の外に島ができたりする）
    T_art, art_crop, art_alpha = None, None, None
    T_mask = MM.fit_mask(mask, meta, bg=background) if mask is not None else {"ok": False, "msg": "床が見つかりません"}
    eff_map_name = (meta.get("name") if meta else None) or map_name
    art = map_art(cfg, eff_map_name) if eff_map_name else None
    if art is not None:
        art_alpha = art[:, :, 3]
    elif eff_map_name:
        art_alpha = MM.load_bundled_alpha(eff_map_name)
    if art_alpha is not None:
        try:
            T_art = MM.register_art(background, art_alpha, T_mask if T_mask.get("ok") else None, mask_hint=mask)
            if T_art.get("ok"):
                mask = MM.warp_art(art_alpha, T_art, background.shape) > 128
                if art is not None:
                    art_crop = MM.warp_art(art, T_art, background.shape)
            elif log:
                log(f"    {T_art['msg']}")
        except Exception as e:
            T_art = None
            if log:
                log(f"    公式のマップ画像で合わせられませんでした（{e}）")
    near = None
    if mask is not None:
        _, near = MM.playable_region(background, mask=mask, art_alpha=art_alpha, T_art=T_art)
        if near is None:
            dist = cv2.distanceTransform((~mask).astype(np.uint8), cv2.DIST_L2, 3)
            near = dist <= max(3.0, 0.02 * mask.shape[0])
    by_round: dict[int, list[tuple[float, dict, list[dict], bool]]] = {}
    for t, r, found, line_mm in raw:
        is_valid = is_valid_minimap_frame(None, mask, outline=line_mm, strict_shape=True)
        if is_valid:
            if near is not None:
                hh, ww = near.shape
                found = [d for d in found if near[min(hh - 1, max(0, int(d["y"] * hh))), min(ww - 1, max(0, int(d["x"] * ww)))]]
            found = ([d for d in found if d["color"] == "warm"][:5] + [d for d in found if d["color"] == "cool"][:5])
        else:
            found = []
        by_round.setdefault(int(r["n"]), []).append((t, r, found, is_valid))
    use_temporal_dots = bool(tcfg.get("temporal_dots", True))
    if use_temporal_dots:
        from . import temporal as TMP
    for rn, entries in by_round.items():
        entries.sort(key=lambda e: e[0])
        if use_temporal_dots:
            seq = [{"t": e[0], "dots": e[2], "valid": e[3]} for e in entries]
            alive_seq = None
            if alive_fn is not None:
                alive_seq = []
                for e in entries:
                    try:
                        a1, a2 = alive_fn(e[0])
                        if a1 is not None and a2 is not None:
                            alive_seq.append({"total": max(0, int(a1)) + max(0, int(a2))})
                        else:
                            alive_seq.append(None)
                    except Exception:
                        alive_seq.append(None)
            corr_lists = TMP.correct_agent_dots_sequence(
                seq, per_color=5, aspect=aspect, dot_mask=near, alive_counts=alive_seq,
            )
        else:
            corr_lists = [e[2] for e in entries]
        for (t, r, _orig, is_valid), found in zip(entries, corr_lists):
            if not is_valid:
                continue
            warm = [d for d in found if d["color"] == "warm"]
            cool = [d for d in found if d["color"] == "cool"]
            samples.append({"t": t, "n": rn, "side1": _canon(r.get("side1")),
                            "warm": _centroid(warm), "cool": _centroid(cool), "n_dots": len(found),
                            "n_warm": len(warm), "n_cool": len(cool)})
            for d in found:
                dots.append({"t": t, "n": rn, "side1": _canon(r.get("side1")),
                             "color": d["color"], "x": d["x"], "y": d["y"], "area": d.get("area", 0),
                             "k": int(d.get("k") or 1)})
    if not samples:
        return None
    # 重なったアイコン（同じ場所に 2〜3 人）は 1 つの塊になる。検出時に塊の大きさから見積もった人数（k）を使う
    cnt = {}
    for d in dots:
        key = (d["t"], d["color"])
        cnt[key] = min(5, cnt.get(key, 0) + d["k"])
    for smp in samples:
        smp["n_warm"], smp["n_cool"] = cnt.get((smp["t"], "warm"), 0), cnt.get((smp["t"], "cool"), 0)

    start_by_n = {int(r["n"]): float(r["start"]) for r in rlist}
    # まず地形（床の形）でコールアウトを重ねる。だめなら試合中の点で合わせる
    T = T_art if T_art is not None and T_art.get("ok") else T_mask
    if T.get("ok"):
        placed = MM.place(T, meta["callouts"])
        warm1, votes = _warm_team1(samples, placed, start_by_n, alive_fn)
        T["warm1"] = warm1
        T["msg"] += f"・暖色={'チーム1' if warm1 else 'チーム2'}（スポーンで {votes}）"
    else:
        T2 = MM.fit(samples, [(d["x"], d["y"]) for d in dots
                              if d["t"] >= start_by_n.get(d["n"], 0.0) + 3], meta, aspect, start_by_n)
        T2["msg"] = f"{T.get('msg', '')}／{T2.get('msg', '')}"
        T = T2
    if T.get("ok"):
        placed = MM.place(T, meta["callouts"])
        warm1, k, score, cal_msg = T["warm1"], 0, 1.0 - T["confidence"], T["msg"]
    else:
        # 合わせられないときは従来どおり（90 度単位の向きとスポーン）で目安だけ出す
        early = [s for s in samples if 0 <= s["t"] - start_by_n.get(s["n"], 0.0) <= spawn_window]
        k, warm1, score, cal_msg = _calibrate(early, meta["spawns"], log=log)
        cal_msg = f"{T.get('msg', '')}／{cal_msg}"
        placed = [{**c, "x": _tf(c["x"], c["y"], k)[0], "y": _tf(c["x"], c["y"], k)[1]}
                  for c in meta["callouts"]]
    if cal_msg and log:
        log(f"    {cal_msg}")
    # プレイブックの重ね合わせ図の下地（放送のミニマップをコールアウトの座標に写したもの）
    uv_path = None
    if T.get("ok") and bg_path is not None:
        try:
            up = bg_path.with_name(bg_path.stem + "_uv.jpg")
            cv2.imwrite(str(up), uv_base(background, T), [cv2.IMWRITE_JPEG_QUALITY, 90])
            uv_path = str(up)
        except Exception:
            uv_path = None
    if fit_path is not None:
        try:
            _fit_overlay(background, placed, dots, fit_path)
        except Exception:
            fit_path = None
    # 色の決まり方は放送で 2 通り：チームで決まる（暖色＝いつも同じチーム）か、攻守で決まる（暖色＝いつも攻め）。
    # 攻守で決まる放送（Champions 2026 など）を 1 つの対応で数えると、後半のラウンドの攻守が全部逆になる。
    # 前半・後半で別々に「暖色＝チーム1か」を決め、食い違えば攻守で決まる放送とみなす
    side1_by_n = {int(r["n"]): _canon(r.get("side1")) for r in rlist}
    warm1_of: dict[int, bool] = {}
    color_mode = "team"
    color_note = ""
    color_uncertain = False
    if T.get("ok"):
        face_votes = _face_warm_by_half(cfg, keep, keep_trk, agent_teams, icons, icon_frac or ICON_FRAC,
                                        mask=mask, background=background)
        warm1_of, color_mode, cmsg = color_by_round(samples, placed, start_by_n, alive_fn, side1_by_n,
                                                    face_votes=face_votes)
        if color_mode == "side":
            warm1 = warm1_of.get(1, warm1)
            color_note = cmsg
            if log:
                log(f"    {cmsg}")
        else:
            # 顔スコアが両ハーフ一致して team と確定した場合はその team 対応を優先する
            f1 = (face_votes.get(1) or (None, ""))[0]
            f2 = (face_votes.get(2) or (None, ""))[0]
            if f1 is not None and f1 == f2:
                warm1 = f1
            if cmsg:
                color_note = cmsg
                color_uncertain = "判定できなかった" in cmsg
                if log:
                    log(f"    {cmsg}")

    def ct(n_) -> dict:
        w_ = warm1_of.get(int(n_), warm1)
        return {"warm": 1 if w_ else 2, "cool": 2 if w_ else 1}
    color_team = ct(1)

    grid = np.zeros((GRID, GRID), int)
    grid_team = {1: np.zeros((GRID, GRID), int), 2: np.zeros((GRID, GRID), int)}
    grid_side = {ATTACK: np.zeros((GRID, GRID), int), DEFENSE: np.zeros((GRID, GRID), int)}
    sites_all: Counter = Counter()
    callouts_all: Counter = Counter()
    round_tac: dict[int, dict] = {
        int(r["n"]): {
            "start": round(float(r["start"]), 1), "end": round(float(r["end"]), 1),
            "plant": r.get("plant"), "side1": _canon(r.get("side1")),
            "samples": 0, "dots": 0, "sites": Counter(), "callouts": Counter(),
            "teams": {1: Counter(), 2: Counter()},
        } for r in rlist
    }
    positions = []
    by_sample: dict[tuple[int, float], dict[int, Counter]] = {}
    by_sample_area: dict[tuple[int, float], dict[int, Counter]] = {}

    reg = MM.region_labels(mask, placed) if (mask is not None and T.get("ok")) else None
    ranks = area_ranks(meta)                      # エリア名 → 両スポーンからの距離（前後・陣地の判定）
    # 生存人数より多く数えないように、重なりの人数（k）を減らす
    if alive_fn is not None:
        by_t: dict = {}
        for d in dots:
            by_t.setdefault((d["t"], ct(d["n"]).get(d["color"])), []).append(d)
        for (tt, team), ds in by_t.items():
            try:
                al = alive_fn(tt)
            except Exception:
                al = (None, None)
            lim = al[0] if team == 1 else al[1] if team == 2 else None
            if lim is None:
                continue
            ds.sort(key=lambda d: -d["k"])
            while sum(d["k"] for d in ds) > max(lim, len(ds)) and ds[0]["k"] > 1:
                ds[0]["k"] -= 1
                ds.sort(key=lambda d: -d["k"])
    for d in dots:
        x, y = d["x"], d["y"]
        n = int(d["n"])
        if d["t"] < start_by_n.get(n, 0.0):           # 開始前（スポーン）の点は位置の集計に入れない
            continue
        gx, gy = min(GRID - 1, max(0, int(x * GRID))), min(GRID - 1, max(0, int(y * GRID)))
        grid[gy, gx] += 1
        team = ct(n).get(d["color"])
        grid_team[team][gy, gx] += 1
        side = d.get("side1") if team == 1 else _opp(d.get("side1"))
        if side in grid_side:
            grid_side[side][gy, gx] += 1
        c = MM.region_of(reg, placed, x, y) if reg else None
        if c is None:
            c, dist = MM.nearest(placed, x, y, aspect)
            if dist > 0.18:
                c = None
        site = zone_of(c)
        callout = f"{site} {c['name']}" if c and site in SITE_SUPERS else (c["name"] if c else "?")
        k = int(d.get("k") or 1)
        callouts_all[callout] += k
        by_sample.setdefault((n, float(d["t"])), {1: Counter(), 2: Counter()})[team][site] += k
        an = area_name(site, c["name"]) if c else None
        by_sample_area.setdefault((n, float(d["t"])), {1: Counter(), 2: Counter()})[team][an or site] += k
        rt = round_tac.get(n)
        if rt is None:
            continue
        rt["dots"] += 1
        rt["sites"][site] += 1
        rt["callouts"][callout] += 1
        rt["teams"][team][site] += 1
        if d["t"] >= start_by_n.get(n, 0.0) + site_after:
            sites_all[site] += 1
        for _ in range(k):
            if len(positions) < 20000:
                positions.append([n, round(float(d["t"]), 1), round(x, 3), round(y, 3), int(team),
                                  1 if side == ATTACK else 2, site, callout])

    for n, rt in round_tac.items():
        rt["samples"] = sum(1 for s in samples if s["n"] == n and s["t"] >= start_by_n.get(n, 0.0))
        for key in ("sites", "callouts"):
            rt[key] = dict(rt[key])
        rt["teams"] = {str(kk): dict(v) for kk, v in rt["teams"].items()}
        abc = {s: c for s, c in rt["sites"].items() if s in SITE_SUPERS}
        if abc:
            site, cnt = max(abc.items(), key=lambda kv: kv[1])
            rt["site"] = site
            rt["site_conf"] = round(cnt / max(1, sum(abc.values())), 2)
        else:
            rt["site"] = None
            rt["site_conf"] = 0.0
        # タイマーの節目ごとの、チーム別の人数（点の数）
        st = start_by_n[n]
        mine = sorted((t, cnts) for (nn, t), cnts in by_sample.items() if nn == n)
        tl = {}
        for label, e in MARKS.items():
            near = [(abs(t - st - e), cnts) for t, cnts in mine if abs(t - st - e) <= 3.5]
            if near:
                cnts = min(near, key=lambda x: x[0])[1]
                tl[label] = {str(tm): dict(c) for tm, c in cnts.items() if c}
        rt["timeline"] = tl
        rt["setups"] = {str(tm): su for tm in (1, 2)
                        if (su := setup_of([p for p in positions if p[0] == n and p[4] == tm], st,
                                           ATTACK if (rt["side1"] == ATTACK) == (tm == 1) else DEFENSE,
                                           ranks=ranks))}
        plant = rt.get("plant")
        rt["plant_site"] = None
        if plant is not None:
            after = [cnts for t, cnts in mine if float(plant) <= t <= float(plant) + 11]
            atk_team = 1 if rt["side1"] == ATTACK else 2 if rt["side1"] == DEFENSE else None
            if after and atk_team:
                tot = Counter()
                for cnts in after:
                    tot.update({z: v for z, v in cnts[atk_team].items() if z in SITE_SUPERS})
                if tot:
                    rt["plant_site"] = tot.most_common(1)[0][0]
                rt["plant_zones"] = {str(tm): dict(c) for tm, c in after[0].items() if c}
        if rt["plant_site"]:
            rt["site"] = rt["plant_site"]
            rt["site_conf"] = max(rt["site_conf"], 0.8 if T.get("ok") else 0.5)

        smokes_by_mark: dict[str, list[dict]] = {}
        if keep and background is not None:
            try:
                from . import smokes as SM
                from . import temporal as TMP
                eff_T = T if T.get("ok") else None
                eff_map = (meta.get("name") if meta else None) or map_name
                all_agents = (
                    [a for ags in (agent_teams or {}).values() for a in (ags or []) if a]
                    if agent_teams else None
                )
                for lbl in ("1:40", "1:30", "1:15", "1:00"):
                    frames = keep.get((n, lbl))
                    if not frames:
                        continue
                    if isinstance(frames, tuple):
                        frames = [frames]
                    valid_frs: list[tuple[float, float, np.ndarray]] = []
                    for d_, t_, cand_mm in frames:
                        if mask is not None and cand_mm.shape[:2] == mask.shape[:2]:
                            if not is_valid_minimap_frame(cand_mm, mask):
                                continue
                        elif not is_black_canvas and not MM.detect_minimap_region(cand_mm)[0]:
                            continue
                        valid_frs.append((float(d_), float(t_), cand_mm))
                    if not valid_frs:
                        smokes_by_mark[lbl] = []
                        continue
                    valid_frs.sort(key=lambda x: x[1])
                    best_idx = min(range(len(valid_frs)), key=lambda idx: valid_frs[idx][0])
                    seq_sm = []
                    for _d, t_, cand_mm in valid_frs:
                        det = SM.detect_smokes(
                            cand_mm,
                            background,
                            transform=eff_T,
                            map_name=eff_map,
                            placed=placed,
                            reg=reg,
                            aspect=aspect,
                            mask=mask,
                            icon_frac=icon_frac,
                            art_alpha=art_alpha,
                            T_art=T_art,
                        )
                        seq_sm.append({"t": t_, "smokes": det, "valid": True})
                    corr_sm = TMP.correct_smokes_sequence(
                        seq_sm,
                        aspect=aspect,
                        controller_agents=all_agents,
                    )
                    smokes_by_mark[lbl] = corr_sm[best_idx] if best_idx < len(corr_sm) else []
            except Exception:
                smokes_by_mark = {}
        rt["smokes"] = smokes_by_mark

    # エージェントごとの位置（アイコン照合）と、Valotactics のような配置図
    agent_info = None
    mcache: dict = {}                     # 節目の照合結果を追跡でも使い回す（id(ミニマップ) → 照合結果）
    opening_fn = None
    if agent_teams and T.get("ok") and mask is not None:
        try:
            from . import barriers as BR
            dist_maps = BR.opening_dist_maps(mask, T, meta, meta["name"] or map_name)
            if dist_maps:
                _scale = spawn_scale(placed, aspect)

                def opening_fn(n_: int, t_: float):
                    rt_ = round_tac.get(n_)
                    if rt_ is None:
                        return None
                    dt_ = float(t_) - float(rt_["start"])
                    if dt_ > 3.0:
                        return None
                    s1 = rt_.get("side1")
                    if s1 not in (ATTACK, DEFENSE):
                        return None
                    m1 = BR.opening_mask(dist_maps, s1, dt_, _scale)
                    m2 = BR.opening_mask(dist_maps, _opp(s1), dt_, _scale)
                    out_m = {}
                    if m1 is not None:
                        out_m[1] = m1
                    if m2 is not None:
                        out_m[2] = m2
                    return out_m or None
        except Exception:
            opening_fn = None
    if agent_teams and keep:
        agent_info = _agent_positions(cfg, meta, keep, agent_teams, ct, mask, reg, placed, aspect,
                                      T if T.get("ok") else None, background, out_dir, round_tac, log,
                                      icons=icons, icon_frac=icon_frac, alive_fn=alive_fn, art=art_crop,
                                      cache=mcache, opening_fn=opening_fn)
        _agent_setups(agent_info, round_tac, ranks)
    if agent_teams and (keep_trk or keep):
        try:
            _agent_tracks(cfg, keep_trk, keep, agent_teams, ct, mask, reg, placed, aspect, background,
                          round_tac, log, icons=icons, icon_frac=icon_frac, alive_fn=alive_fn,
                          every=track_every or 5.0, cache=mcache, threads=int(tcfg.get("track_threads") or 4),
                          out_dir=out_dir, deaths_by_n={int(r["n"]): _round_deaths(r) for r in rlist},
                          ults_by_n={int(r["n"]): _round_ults(r) for r in rlist},
                          walls=_track_walls(tcfg, mask, art_crop is not None, log),
                          opening_fn=opening_fn)
        except Exception as e:                       # 追跡に失敗しても、ほかの結果は出す
            if log:
                log(f"    エージェントの追跡はスキップしました（{e}）")
    _snaps(round_tac, by_sample, by_sample_area, start_by_n, snap_every)
    top_callouts = [{"name": n, "count": c} for n, c in callouts_all.most_common(12)]
    top_sites = [{"site": s, "count": c} for s, c in sites_all.most_common()]
    mean_dots = sum(s["n_dots"] for s in samples) / len(samples)
    confidence = round(min(1.0, mean_dots / 10.0) * (T["confidence"] if T.get("ok") else 0.5), 2)
    return {
        "map": meta["name"],
        "background": str(bg_path) if bg_path and bg_path.exists() else None,
        "fit_image": str(fit_path) if fit_path and fit_path.exists() else None,
        "uv_base": uv_path,
        "samples": len(samples),
        "mean_dots": round(mean_dots, 2),
        "confidence": confidence,
        "aligned": bool(T.get("ok")),
        "align_method": T.get("method"),
        "transform": {k_: T[k_] for k_ in ("mirror", "theta", "scale", "tx", "ty", "aspect", "confidence")
                      if k_ in T} if T.get("ok") else None,
        "orientation": k,
        "warm_team1": bool(warm1),
        "color_mode": color_mode,                     # team＝色がチームで決まる／side＝攻守で決まる
        "color_note": color_note or None,
        "color_uncertain": color_uncertain,
        "warm_team1_by_round": {str(k_): v_ for k_, v_ in sorted(warm1_of.items())} if warm1_of else None,
        "calibration": cal_msg,
        "calibration_score": round(float(score), 3),
        "callouts_placed": [{"name": c["name"], "super": c["super"], "x": round(c["x"], 4), "y": round(c["y"], 4)}
                            for c in placed],
        "sites": top_sites,
        "callouts": top_callouts,
        "grid": grid.tolist(),
        "grid_team": {str(t): g.tolist() for t, g in grid_team.items()},
        "grid_side": {s: g.tolist() for s, g in grid_side.items()},
        "rounds": {str(n): v for n, v in sorted(round_tac.items())},
        "positions": positions,
        "agents": agent_info,
    }


CORE_ZONES = ("A", "Mid", "B", "C")
SPAWN_ZONES = ("攻撃側", "防衛側")
SETUP_WINDOW = (15.0, 25.0)        # 散ったあと（1:15 の節目まで）。ここで取れなければ 6〜20 秒
SETUP_FALLBACK = (6.0, 20.0)


def area_name(zone: str | None, callout: str | None) -> str | None:
    """ゾーンとコールアウトから、コーチの呼び方のエリア名（「B Main」「Mid Vent」「A Ramps」）。"""
    c = str(callout or "").strip()
    if not c or c == "?":
        return None
    z = str(zone or "")
    if z in CORE_ZONES and not c.startswith(z + " "):
        return f"{z} {c}"
    return c


def is_spawn(zone: str | None, callout: str | None = None) -> bool:
    """スポーン（攻撃側／防衛側の区域）か。初動の形には数えない。"""
    return str(zone or "") in SPAWN_ZONES or "spawn" in str(callout or "").lower()


def shape_code(shape: str) -> str:
    """'A1 Mid3 B1' → '1-3-1'（A-MID-B の人数）。C があるマップは 'A1 B2 C1 Mid1' → '1-2-1・MID1'"""
    z = {m.group(1): int(m.group(2)) for m in re.finditer(r"(A|B|C|Mid)(\d+)", shape or "")}
    if not z:
        return ""
    if "C" in z:
        return f"{z.get('A', 0)}-{z.get('B', 0)}-{z.get('C', 0)}" + (f"・MID{z['Mid']}" if z.get("Mid") else "")
    return f"{z.get('A', 0)}-{z.get('Mid', 0)}-{z.get('B', 0)}"


def area_ranks(meta) -> dict[str, tuple[float, float]]:
    """エリア名 → （攻撃側スポーンからの距離, 防衛側スポーンからの距離）。
    どちらの陣地の場所か（守りの「前目」）と、どこがいちばん前かを測るのに使う。"""
    calls = meta.get("callouts") if isinstance(meta, dict) else meta
    sp: dict[str, tuple[float, float]] = {}
    for c in calls or []:
        if str(c.get("name") or "").lower() != "spawn":
            continue
        low = str(c.get("super") or "").lower()
        if "attacker" in low:
            sp[ATTACK] = (float(c["x"]), float(c["y"]))
        elif "defender" in low:
            sp[DEFENSE] = (float(c["x"]), float(c["y"]))
    out = {}
    for c in calls or []:
        z = zone_of(c)
        nm = area_name(z, c.get("name"))
        if not nm or is_spawn(z, c.get("name")):
            continue
        d = []
        for side in (ATTACK, DEFENSE):
            if side in sp:
                d.append(math.hypot(float(c["x"]) - sp[side][0], float(c["y"]) - sp[side][1]))
            else:
                d.append(None)
        out[nm] = (d[0], d[1])
    return out


def attacker_half(area: str | None, ranks: dict | None, margin: float = 0.4) -> bool:
    """そのエリアが攻め側の陣地（攻撃側スポーンの方がはっきり近い）か。守りがここにいれば「前目」。

    マップの角の部分（B Garage など）は直線距離だと攻め側スポーンの方が近く出てしまうので、
    「攻めスポーンからの距離 ÷ 両スポーンからの距離の和」が margin より小さいときだけ攻め側とする。
    """
    da, dd = (ranks or {}).get(area or "", (None, None))
    if da is None or dd is None or da + dd <= 0:
        return False
    return da / (da + dd) < margin


def key_area(counts: dict, side: str | None = None, ranks: dict | None = None, min_count: int = 2) -> str | None:
    """取りに行く場所（キーエリア）。2 人以上入っているエリア、無ければいちばん前に出ている所。"""
    c = {k: int(v) for k, v in (counts or {}).items() if k and v}
    if not c:
        return None
    top = max(c.values())
    cand = [k for k, v in c.items() if v == top] if top >= min_count else list(c)
    if len(cand) == 1:
        return cand[0]
    i = 1 if side == ATTACK else 0            # 攻めは守りスポーンに近い方、守りは攻めスポーンに近い方が「前」
    return min(cand, key=lambda k: ((ranks or {}).get(k, (9.0, 9.0))[i] if ranks else 9.0, k))


def setup_name(zones: dict, side: str | None, area: str | None = None, ranks: dict | None = None,
               code: str | None = None) -> str:
    """初動のゾーン別人数とキーエリアから、コーチの書き方に合わせた型の名前。

    攻め：「<キーエリア> テイクデフォ」（決まらなければ「<形> <ゾーン> default」）
    守り：「<場所> 前目」「<サイト> 3人守り」（＝<サイト>強気）「mid focus」「守りデフォ（<形>）」
    　　　どのゾーンにも 2 人いない散った形は「広がる配置（<形>）」
    """
    r = {k: int(v) for k, v in (zones or {}).items() if k in CORE_ZONES and v}
    if code is None:
        code = shape_code(" ".join(f"{z}{r[z]}" for z in CORE_ZONES if r.get(z)))
    if not r and not area:
        return "不明"
    top_z, top_n = max(r.items(), key=lambda kv: (kv[1], kv[0] != "Mid")) if r else (None, 0)
    if side == ATTACK:
        if area:
            return f"{area} テイクデフォ"
        zone = "MID" if top_z == "Mid" else top_z
        return " ".join(x for x in (code, zone, "default") if x)
    if attacker_half(area, ranks):
        return f"{area} 前目"
    if top_z and top_z != "Mid" and top_n >= 3:
        return f"{top_z} 3人守り"
    if r.get("Mid", 0) >= 2:
        return "mid focus"
    if r and max(r.values()) <= 1:
        return f"広がる配置（{code}）" if code else "広がる配置"
    return f"守りデフォ（{code}）" if code else "守りデフォ"


def setup_of(ps: list, start: float, side: str | None, ranks: dict | None = None,
             t0: float | None = None, t1: float | None = None) -> dict | None:
    """1 チーム・1 ラウンドの初動の配置。

    スポーン（攻撃側／防衛側の区域）の点は数えず、散ったあと（既定 15〜25 秒・1:15 の節目に近い方を優先、
    そこで取れなければ 6〜20 秒）で、点がいちばん多く見えたサンプルのエリアとゾーンを使う。
    """
    def pick(lo: float, hi: float):
        by_t: dict[float, list] = {}
        for p in ps:
            if is_spawn(p[6] if len(p) > 6 else None, p[7] if len(p) > 7 else None):
                continue
            e = float(p[1]) - start
            if lo <= e <= hi:
                by_t.setdefault(float(p[1]), []).append(p)
        if not by_t:
            return None
        return max(by_t.items(), key=lambda kv: (min(len(kv[1]), 5), -abs(kv[0] - start - MARKS["1:15"])))

    lo, hi = (t0 if t0 is not None else SETUP_WINDOW[0], t1 if t1 is not None else SETUP_WINDOW[1])
    got = pick(lo, hi) or pick(*SETUP_FALLBACK)
    if not got:
        return None
    t, arr = got
    if len(arr) < 3:
        return None
    zones = Counter(p[6] for p in arr if p[6] in CORE_ZONES)
    areas = Counter(a for p in arr if (a := area_name(p[6], p[7] if len(p) > 7 else None)))
    # callouts はエリア名（areas）ではなく、データのコールアウト表記そのまま（"A Elbow" など）
    calls = Counter(str(p[7]) for p in arr if len(p) > 7 and p[7] and p[7] != "?")
    shape = " ".join(f"{z}{zones[z]}" for z in CORE_ZONES if zones.get(z))
    code = shape_code(shape)
    area = key_area(areas, side, ranks)
    az = next((p[6] for p in arr if area_name(p[6], p[7] if len(p) > 7 else None) == area), None)
    return {"name": setup_name(zones, side, area=area, ranks=ranks, code=code), "shape": shape, "code": code,
            "zones": dict(zones), "areas": dict(areas), "area": area, "area_zone": az,
            "callouts": sorted(calls.elements()),
            "t": round(t - start, 1), "side": side, "n": len(arr)}


def fight_zone(tac: dict, n: int, t: float, window: float = 4.0) -> str | None:
    """t 秒（キルの時刻）の直前に、両チームの点がいちばん近づいていた場所のゾーン（初動のファイトの場所）。"""
    ps = [p for p in tac.get("positions") or [] if p[0] == n and t - window <= float(p[1]) <= t + 0.6]
    best = None
    for tt in sorted({float(p[1]) for p in ps}, reverse=True):
        a = [p for p in ps if float(p[1]) == tt and p[4] == 1]
        b = [p for p in ps if float(p[1]) == tt and p[4] == 2]
        for p in a:
            for q in b:
                d = math.hypot(float(p[2]) - float(q[2]), float(p[3]) - float(q[3]))
                if best is None or d < best[0]:
                    best = (d, p, q)
        if best:
            break
    if not best or best[0] > 0.25:
        return None
    zs = [z for z in (best[1][6], best[2][6]) if z in CORE_ZONES]
    return zs[0] if zs else None


def _warm_team1(samples: list[dict], placed: list[dict], starts: dict, alive_fn=None) -> tuple[bool, str]:
    """暖色がチーム1か。2 つの手がかりの多数決：
    ① 生き残りの人数：カードから分かるチームごとの生存人数と、ミニマップの色ごとの点の数が合う方（人数に差があるときだけ）
    ② ラウンド開始直前、攻撃側の色の重心は攻撃側スポーンに近い"""
    yes = no = 0
    cy = cn = 0
    if alive_fn is not None:
        for s in samples:
            try:
                a1, a2 = alive_fn(s["t"])
            except Exception:
                continue
            if a1 is None or abs(a1 - a2) < 2 or s.get("n_warm") is None:
                continue
            nw, nc = s["n_warm"], s["n_cool"]
            same = abs(nw - a1) + abs(nc - a2)
            swap = abs(nw - a2) + abs(nc - a1)
            if same < swap:
                cy += 1
            elif swap < same:
                cn += 1
        if cy + cn >= 6 and max(cy, cn) >= 0.65 * (cy + cn):
            return cy >= cn, f"生存人数で {max(cy, cn)}/{cy + cn}"
    sp = {("攻" if "attacker" in c["super"].lower() else "防"): (c["x"], c["y"]) for c in placed
          if c["name"].lower() == "spawn"}
    if "攻" not in sp:
        return cy >= cn, f"生存人数で {max(cy, cn)}/{cy + cn}" if cy + cn else "材料なし"
    ax, ay = sp["攻"]
    for s in samples:
        st = starts.get(s["n"])
        if st is None or not (st - 6 <= s["t"] <= st + 2) or not s.get("warm") or not s.get("cool"):
            continue
        dw = math.hypot(s["warm"][0] - ax, s["warm"][1] - ay)
        dc = math.hypot(s["cool"][0] - ax, s["cool"][1] - ay)
        warm_is_atk = dw < dc
        team1_atk = s.get("side1") == ATTACK
        if s.get("side1") not in (ATTACK, DEFENSE):
            continue
        if warm_is_atk == team1_atk:
            yes += 1
        else:
            no += 1
    yes, no = yes + cy, no + cn
    return yes >= no, f"スポーンと生存人数で {max(yes, no)}/{yes + no}"


def _pick_half_frames(keep: dict, keep_trk: dict, lo: int, hi: int, limit: int = 16) -> list[np.ndarray]:
    """指定ハーフ（lo <= round <= hi）からラウンドに偏りなく最大 limit 枚のミニマップを選ぶ。"""
    by_n: dict[int, list[np.ndarray]] = {}
    for (n, _label), lst in sorted(keep.items()):
        if lo <= int(n) <= hi:
            items = lst if isinstance(lst, list) else [lst]
            for it in items:
                if len(it) >= 3 and it[2] is not None and it[2].size:
                    by_n.setdefault(int(n), []).append(it[2])
    for (n, _g), it in sorted(keep_trk.items()):
        if lo <= int(n) <= hi and len(it) >= 3 and it[2] is not None and it[2].size:
            by_n.setdefault(int(n), []).append(it[2])
    picked: list[np.ndarray] = []
    idx = 0
    while len(picked) < limit:
        added = False
        for n in sorted(by_n):
            if idx < len(by_n[n]):
                picked.append(by_n[n][idx])
                added = True
                if len(picked) >= limit:
                    break
        if not added:
            break
        idx += 1
    return picked


def _face_warm_by_half(cfg: dict, keep: dict, keep_trk: dict, agent_teams: dict | None, icons: dict | None,
                       icon_frac: float, mask=None, background=None, limit: int = 16
                       ) -> dict[int, tuple[bool | None, str]]:
    """前半（1〜12）と後半（13〜24）それぞれで warm=team1 / warm=team2 の両方で顔照合を試し、
    両チームで共通でない固有エージェントの検出数・スコア合計から暖色がチーム1かを判定する。"""
    if not agent_teams or not icons:
        return {}
    t1 = set(agent_teams.get(1) or [])
    t2 = set(agent_teams.get(2) or [])
    unique = (t1 - t2) | (t2 - t1)
    if not unique:
        return {}
    from concurrent.futures import ThreadPoolExecutor
    from . import agents as AG

    am = _agent_match_params(cfg)
    am["icon_cls_enabled"] = False
    neg_icons = AG.load_neg_icons() if am.get("neg_diff") is not None else None
    out: dict[int, tuple[bool | None, str]] = {}

    def eval_frame(mm: np.ndarray) -> tuple[int, float, int, float]:
        m_ = mask if mask is not None and mask.shape[:2] == mm.shape[:2] else None
        bg_ = background if background is not None and background.shape[:2] == mm.shape[:2] else None
        rt = AG.match(mm, icons, agent_teams, {"warm": 1, "cool": 2}, icon_frac=icon_frac,
                      mask=m_, background=bg_, neg_icons=neg_icons, **am)
        rf = AG.match(mm, icons, agent_teams, {"warm": 2, "cool": 1}, icon_frac=icon_frac,
                      mask=m_, background=bg_, neg_icons=neg_icons, **am)
        ut = [e for e in rt if e.get("agent") in unique]
        uf = [e for e in rf if e.get("agent") in unique]
        return len(ut), sum(float(e.get("score") or 0.0) for e in ut), len(uf), sum(float(e.get("score") or 0.0) for e in uf)

    threads = max(1, min(4, int((cfg.get("tactics") or {}).get("track_threads") or 4)))
    for half, (lo, hi) in ((1, (1, 12)), (2, (13, 24))):
        frs = _pick_half_frames(keep, keep_trk, lo, hi, limit=limit)
        if not frs:
            continue
        with ThreadPoolExecutor(max_workers=threads, thread_name_prefix="色判定") as ex:
            stats = list(ex.map(eval_frame, frs))
        cnt_t = sum(x[0] for x in stats)
        sum_t = sum(x[1] for x in stats)
        cnt_f = sum(x[2] for x in stats)
        sum_f = sum(x[3] for x in stats)
        hi_s, lo_s = max(sum_t, sum_f), min(sum_t, sum_f)
        clear = (cnt_t + cnt_f >= 4 and abs(sum_t - sum_f) >= 0.5
                 and (lo_s <= 0.0 or hi_s >= 1.15 * lo_s))
        w = (sum_t > sum_f) if clear else None
        desc = f"固有顔スコア T1={cnt_t}件({sum_t:.1f}) vs T2={cnt_f}件({sum_f:.1f})"
        out[half] = (w, desc)
    return out


def color_by_round(samples: list[dict], placed: list[dict], starts: dict, alive_fn, side1_by_n: dict,
                   face_votes: dict[int, tuple[bool | None, str]] | None = None
                   ) -> tuple[dict[int, bool], str, str]:
    """色の決まり方（チームで決まる／攻守で決まる）を見分け、ラウンドごとの「暖色＝チーム1か」を返す。
    ① 開始直後のスポーンとの位置関係、② 固有エージェントの顔照合スコア、③ 生存人数＋スポーン、の順で判定する。
    前後半で食い違えば攻守で決まる放送（side）とみなし、どれでも決められない場合のみ team にフォールバックして警告を残す。"""
    h1 = [s_ for s_ in samples if s_["n"] <= 12]
    h2 = [s_ for s_ in samples if 13 <= s_["n"] <= 24]
    if not h1 or not h2:
        return {}, "team", ""
    # ① 位置：開始の前後（−6〜+6 秒）に、暖色の重心が攻め側スポーンの方に近いラウンドの割合（前半・後半それぞれ）。
    #    生存人数の手がかりは、カードの左右とチームの対応にも左右されるので、まずこちらで決める
    sp = {("a" if "attacker" in str(c.get("super", "")).lower() else "d"): (c["x"], c["y"]) for c in placed or []
          if str(c.get("name", "")).lower() == "spawn"}
    if "a" in sp and "d" in sp:
        def frac(hs):
            per: dict = {}
            for s_ in hs:
                st = starts.get(s_["n"])
                if st is None or not (st - 6 <= s_["t"] <= st + 6) or not s_.get("warm") or not s_.get("cool"):
                    continue
                dw = math.hypot(s_["warm"][0] - sp["a"][0], s_["warm"][1] - sp["a"][1]) - \
                    math.hypot(s_["warm"][0] - sp["d"][0], s_["warm"][1] - sp["d"][1])
                dc = math.hypot(s_["cool"][0] - sp["a"][0], s_["cool"][1] - sp["a"][1]) - \
                    math.hypot(s_["cool"][0] - sp["d"][0], s_["cool"][1] - sp["d"][1])
                if abs(dw - dc) > 0.02:
                    per.setdefault(s_["n"], []).append(dw < dc)
            vals = [sum(v) / len(v) >= 0.5 for v in per.values() if v]
            return (sum(vals) / len(vals), len(vals)) if vals else (None, 0)
        f1, n1 = frac(h1)
        f2, n2 = frac(h2)
        if f1 is not None and f2 is not None and n1 >= 4 and n2 >= 4:
            sure = lambda f: f >= 0.7 or f <= 0.3
            if sure(f1) and sure(f2) and (f1 >= 0.7) == (f2 >= 0.7):
                warm_is_atk = f1 >= 0.7
                out = {n_: (sd == ATTACK) == warm_is_atk for n_, sd in side1_by_n.items() if sd in (ATTACK, DEFENSE)}
                return out, "side", (f"ミニマップの色は攻守で決まる放送です（暖色＝{'攻め' if warm_is_atk else '守り'}・"
                                     f"開始直後に暖色が攻め側スポーン寄りのラウンド 前半 {f1:.0%}／後半 {f2:.0%}）"
                                     f"→ ラウンドごとに色とチームを対応づけます")
            if sure(f1) and sure(f2):
                return {}, "team", ""
    # ② 位置で決められないときは、固有エージェントの顔照合スコアで前後半それぞれを判定する
    s1 = next((v for k_, v in sorted(side1_by_n.items()) if k_ <= 12 and v in (ATTACK, DEFENSE)), None)
    if face_votes:
        fw1, d1 = face_votes.get(1) or (None, "")
        fw2, d2 = face_votes.get(2) or (None, "")
        if fw1 is not None and fw2 is not None:
            if fw1 != fw2 and s1 is not None:
                warm_is_atk = fw1 == (s1 == ATTACK)
                out = {n_: (sd == ATTACK) == warm_is_atk for n_, sd in side1_by_n.items() if sd in (ATTACK, DEFENSE)}
                return out, "side", (f"ミニマップの色は攻守で決まる放送です（暖色＝{'攻め' if warm_is_atk else '守り'}・"
                                     f"前半 {d1}／後半 {d2}）→ ラウンドごとに色とチームを対応づけます")
            if fw1 == fw2:
                return {}, "team", f"ミニマップの色はチームで決まる放送です（前半 {d1}／後半 {d2}）"
    # ③ 顔スコアでも決まらないときだけ従来の生存人数＋スポーンへ
    w1, v1 = _warm_team1(h1, placed, starts, alive_fn)
    w2, v2 = _warm_team1(h2, placed, starts, alive_fn)
    if w1 != w2 and s1 is not None:
        warm_is_atk = w1 == (s1 == ATTACK)
        out = {n_: (sd == ATTACK) == warm_is_atk for n_, sd in side1_by_n.items() if sd in (ATTACK, DEFENSE)}
        return out, "side", (f"ミニマップの色は攻守で決まる放送です（暖色＝{'攻め' if warm_is_atk else '守り'}・"
                             f"前半 {v1}／後半 {v2}）→ ラウンドごとに色とチームを対応づけます")
    return {}, "team", f"色とチームの対応（攻守固定／チーム固定）を十分な確信度で判定できなかったため、単一対応（team モード）のままにします（前半 {v1}／後半 {v2}）"


def _agent_setups(agent_info: dict | None, round_tac: dict, ranks: dict | None = None) -> None:
    """アイコンで 4 人以上を読めたチームは、初動の配置（型・形）をエージェントの位置で上書きする。
    点の数え方（重なり・スモークの誤検出）より確か。誰がどこにいるか（'A: Sova・Jett'）も付ける。"""
    if not agent_info:
        return
    for n, rt in round_tac.items():
        marks = agent_info.get(str(n)) or {}
        for tm in (1, 2):
            best = None
            for label in ("1:15", "1:30", "1:00"):
                ents = [e for e in marks.get(label) or [] if e.get("team") == tm]
                if len(ents) >= 4 and (best is None or len(ents) > len(best[1])):
                    best = (label, ents)
            if not best:
                continue
            label, ents = best
            ents = [e for e in ents if not is_spawn(e.get("zone"), e.get("callout"))]
            zones = Counter(e["zone"] for e in ents if e.get("zone") in CORE_ZONES)
            if sum(zones.values()) < 4:
                continue
            side = ATTACK if (rt.get("side1") == ATTACK) == (tm == 1) else DEFENSE
            who, who_area = {}, {}
            for e in sorted((e for e in ents if e.get("agent")), key=lambda e: e["agent"]):
                who.setdefault(e.get("zone") or "?", []).append(e["agent"])
                if (a := area_name(e.get("zone"), e.get("callout"))):
                    who_area.setdefault(a, []).append(e["agent"])
            old_su = (rt.get("setups") or {}).get(str(tm)) or {}
            areas = Counter(a for e in ents if (a := area_name(e.get("zone"), e.get("callout"))))
            # callouts はエリア名（areas）ではなく、データのコールアウト表記そのまま（"A Elbow" など）
            calls = Counter(str(e.get("callout")) for e in ents if e.get("callout") and e.get("callout") != "?")
            shape = " ".join(f"{z}{zones[z]}" for z in CORE_ZONES if zones.get(z))
            code = shape_code(shape)
            area = key_area(areas, side, ranks)
            az = next((e.get("zone") for e in ents
                       if area_name(e.get("zone"), e.get("callout")) == area), None)
            rt.setdefault("setups", {})[str(tm)] = {
                **old_su, "name": setup_name(zones, side, area=area, ranks=ranks, code=code),
                "shape": shape, "code": code,
                "zones": dict(zones), "areas": dict(areas), "area": area, "area_zone": az,
                "callouts": sorted(calls.elements()),
                "side": side, "n": len(ents), "source": "agents", "mark": label,
                "who": {z: v for z, v in who.items() if z in CORE_ZONES},
                "who_area": who_area,           # 誰がどのエリアに立つか（5 人の担当）
                "dots_shape": old_su.get("shape")}


def map_art(cfg: dict, map_name: str):
    """valorant-api の公式のマップ画像（displayIcon、透過つき RGBA の正方形）。取れなければ None。
    床（不透明の部分）の形が放送のミニマップとそのまま重なるので、位置合わせ・床の判定・配置図の下地に使う。"""
    from urllib.request import urlopen
    d = Path(cfg["output"]["dir"]) / "_cache" / "map_icons"
    p = d / f"{_norm(map_name)}.png"
    if not p.exists():
        meta = load_map(map_name, cfg, log=None) or {}
        url = meta.get("icon")
        if not url:
            return None
        try:
            d.mkdir(parents=True, exist_ok=True)
            with urlopen(url, timeout=30) as r:
                p.write_bytes(r.read())
        except Exception:
            return None
    img = cv2.imread(str(p), cv2.IMREAD_UNCHANGED)
    if img is None or img.ndim != 3 or img.shape[2] != 4:
        return None
    return img


def map_icon(cfg: dict, map_name: str, size: int = 512):
    """valorant-api のマップ画像（ミニマップの絵）。透過部分は明るい灰色にして size×size で返す。"""
    from urllib.request import urlopen
    d = Path(cfg["output"]["dir"]) / "_cache" / "map_icons"
    p = d / f"{_norm(map_name)}.png"
    if not p.exists():
        meta = load_map(map_name, cfg, log=None) or {}
        url = meta.get("icon")
        if url:
            try:
                d.mkdir(parents=True, exist_ok=True)
                with urlopen(url, timeout=30) as r:
                    p.write_bytes(r.read())
            except Exception:
                return None
    if not p.exists():
        return None
    img = cv2.imread(str(p), cv2.IMREAD_UNCHANGED)
    if img is None:
        return None
    if img.ndim == 3 and img.shape[2] == 4:
        a = img[:, :, 3:4].astype(np.float32) / 255.0
        img = (img[:, :, :3].astype(np.float32) * a + 245 * (1 - a)).astype(np.uint8)
    return cv2.resize(img, (size, size), interpolation=cv2.INTER_AREA)


def _uv(T: dict, x: float, y: float, aspect: float = 1.0) -> tuple[float, float]:
    """切り抜きの正規化座標（横 0..1）→ マップ画像の座標（minimap.apply の逆）。"""
    px, py = x * aspect - T["tx"], y - T["ty"]
    c, s_ = math.cos(-T["theta"]), math.sin(-T["theta"])
    a, b = (c * px - s_ * py) / T["scale"], (s_ * px + c * py) / T["scale"]
    if T.get("mirror"):
        a, b = b, a
    return a + 0.5, b + 0.5


def board_base(background: np.ndarray, mask: np.ndarray | None, width: int = 560,
               art: np.ndarray | None = None) -> np.ndarray:
    """配置図の下地：放送のミニマップ（背景の中央値）の床だけを残し、床の外（後ろの試合画面）は白く飛ばす。
    art（放送の座標に写した公式のマップ画像、RGBA）があれば、それを白地に重ねたもの（スキルの線や後ろの画面が映らない）。"""
    if art is not None and art.shape[:2] == background.shape[:2]:
        a = art[:, :, 3:4].astype(np.float32) / 255.0
        img = (art[:, :, :3].astype(np.float32) * a + 250 * (1 - a)).astype(np.uint8)
        h = int(round(width * img.shape[0] / img.shape[1]))
        return cv2.resize(img, (width, h), interpolation=cv2.INTER_CUBIC)
    img = background.copy()
    if mask is not None and mask.shape[:2] == img.shape[:2]:
        m = cv2.dilate(mask.astype(np.uint8), np.ones((3, 3), np.uint8)).astype(bool)
        img[~m] = (img[~m].astype(np.float32) * 0.15 + 250 * 0.85).astype(np.uint8)
    h = int(round(width * img.shape[0] / img.shape[1]))
    return cv2.resize(img, (width, h), interpolation=cv2.INTER_CUBIC)


def uv_base(background: np.ndarray, T: dict, size: int = 512) -> np.ndarray:
    """放送のミニマップの背景を、コールアウトの座標（valorant-api の 0..1）の向き・大きさに写した画像。
    プレイブックの重ね合わせ図（uv 座標）の下地にすると、マップ画像の座標の基準の違いに左右されない。"""
    from . import minimap as MM
    H = background.shape[0]
    dst = np.float32([[0, 0], [size, 0], [0, size]])
    src = np.float32([[v * H for v in MM.apply(T, u, w)] for u, w in ((0, 0), (1, 0), (0, 1))])
    M = cv2.getAffineTransform(dst, src)
    return cv2.warpAffine(background, M, (size, size), flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP,
                          borderMode=cv2.BORDER_CONSTANT, borderValue=(245, 245, 245))


def board_png(base: np.ndarray, entries: list[dict], icons: dict, path: Path, to_xy, title: str = "") -> Path:
    """Valotactics のような配置図：地図の上に各エージェントのアイコン（チーム色の縁つき）を置く。
    to_xy(entry) → 画像上の (x, y) ピクセル。誰か分からないアイコンはチーム色の丸に「?」。"""
    img = base.copy()
    Hh, Ww = img.shape[:2]
    R = max(10, int(min(Hh, Ww) * 0.03))
    for e in entries:
        xy = to_xy(e)
        if xy is None:
            continue
        x, y = int(round(xy[0])), int(round(xy[1]))
        col = ((60, 60, 230) if e.get("color") == "warm"
               else (200, 180, 30) if e.get("color") == "cool"
               else (0, 210, 255) if e.get("color") == "yellow"
               else (160, 160, 160))
        ic = icons.get(e.get("agent"))
        if ic is not None:
            t = cv2.resize(ic, (2 * R, 2 * R))
            m = np.zeros((2 * R, 2 * R), np.uint8)
            cv2.circle(m, (R, R), R - 1, 255, -1)
            # 端にかかるときは見える部分だけ貼る
            x0, y0 = x - R, y - R
            ax0, ay0, ax1, ay1 = max(0, x0), max(0, y0), min(Ww, x0 + 2 * R), min(Hh, y0 + 2 * R)
            if ax1 > ax0 and ay1 > ay0:
                sub_t = t[ay0 - y0:ay1 - y0, ax0 - x0:ax1 - x0]
                sub_m = m[ay0 - y0:ay1 - y0, ax0 - x0:ax1 - x0] > 0
                roi = img[ay0:ay1, ax0:ax1]
                roi[sub_m] = sub_t[sub_m]
        else:
            cv2.circle(img, (x, y), R, col, -1, cv2.LINE_AA)
            cv2.putText(img, "?", (x - 5, y + 5), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 2, cv2.LINE_AA)
        cv2.circle(img, (x, y), R, col, 3, cv2.LINE_AA)
    if title:
        cv2.putText(img, title, (8, 22), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 0, 0), 3, cv2.LINE_AA)
        cv2.putText(img, title, (8, 22), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 1, cv2.LINE_AA)
    path.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(path), img, [cv2.IMWRITE_JPEG_QUALITY, 88])
    return path


def _agent_match_params(cfg: dict) -> dict:
    """config の tactics.agent_match から、agents.match に渡す厳しさの設定だけを取り出す。"""
    am = (cfg.get("tactics") or {}).get("agent_match") or {}
    keys = ("thr", "margin", "crowded_margin", "min_face_std",
            "filled_rescue", "tpl_fill_min", "margin_exclusive", "margin_pair",
            "gray_floor", "gray_margin", "gray_face_std", "gray_ring", "face_inner",
            "bg_mode", "cand_nms", "cand_per_color", "face_search", "cap_over", "gray_crowded",
            "fs_point", "fs_margin", "gray_w", "self_norm", "exclusive_dist", "neg_diff",
            "static_diff", "static_max_score", "spawn_radius",
            "mpass2_min_score", "mpass2_reject_worse",
            "yolo_enabled", "yolo_mode", "yolo_conf", "yolo_iou",
            "yolo_merge_dist", "yolo_model_path", "yolo_face_search", "yolo_trust_cand",
            "yolo_ability_conf", "yolo_ability_dist", "yolo_ability_max_score", "spike_guard",
            "yolo_crowded_only", "yolo_rescue_conf", "yolo_rescue_thr", "yolo_rescue_margin",
            "yolo_rescue_std", "yolo_hi_margin_conf", "yolo_hi_margin", "yolo_hi_score",
            "keep_unidentified", "yolo_unid_conf", "soft_rim_color", "soft_rim_penalty",
            "icon_cls_enabled", "icon_cls_mode", "icon_cls_model_path", "icon_cls_weight",
            "icon_cls_temperature", "icon_cls_yolo_only", "icon_cls_min_yolo_conf",
            "icon_cls_min_tmpl", "icon_cls_min_prob")
    return {k: am[k] for k in keys if k in am}


def _build_temporal_params(tp: dict) -> dict:
    """tactics.agent_temporal の辞書から照合・再照合用パラメータ辞書を組み立てる。"""
    m = {
        "prior_bonus": float(tp.get("bonus", 0.08)),
        "prior_move": float(tp.get("max_move", 0.08)),
        "prior_relax": float(tp.get("relax", 0.06)),
        "prior_search": bool(tp.get("search", True)),
    }
    if "speed_scale" in tp:
        m["prior_speed_scale"] = bool(tp["speed_scale"])
    if "min_sep" in tp:
        m["prior_min_sep"] = float(tp["min_sep"])
    if "fs_margin" in tp and tp["fs_margin"] is not None:
        m["prior_fs_margin"] = float(tp["fs_margin"])
    out = {"window": float(tp.get("window", 2.5)), "strong": float(tp.get("strong", 0.66)), "match": m}
    if "overlap_margin" in tp and tp["overlap_margin"] is not None:
        out["overlap_margin"] = float(tp["overlap_margin"])
    return out


def _agent_temporal(cfg: dict) -> dict | None:
    """config の tactics.agent_temporal（照合の前に前後のフレームの検出を prior として使う）。切なら None。"""
    tp = (cfg.get("tactics") or {}).get("agent_temporal") or {}
    if not tp.get("enabled"):
        return None
    return _build_temporal_params(tp)


def _track_params(cfg: dict) -> dict:
    """config の tactics.track（追跡の細かい値）。無い値は既定。
    death_grace: 死んだ時刻からこの秒数以降の検出は使わない。
    lone_gap / lone_score / lone_hold: 同じエージェントの前後の検出から lone_gap 秒以上離れた孤立した検出は、
    点が lone_score 未満なら軌跡に使わず、使うときも lone_hold 秒までしか保持せず、滑り（補間）の端にしない。"""
    tk = (cfg.get("tactics") or {}).get("track") or {}

    def num(key, default):
        v = tk.get(key, default)
        return None if v is None else float(v)
    return {"death_grace": num("death_grace", 1.0), "lone_gap": num("lone_gap", None),
            "lone_score": num("lone_score", None), "lone_hold": num("lone_hold", None),
            "lone_span": num("lone_span", None), "early_enemy_sec": num("early_enemy_sec", None),
            "rescue_missing": bool(tk.get("rescue_missing", False)),
            "anchor_teams": bool(tk.get("anchor_teams", False)),
            "backfill_start": bool(tk.get("backfill_start", False)),
            "interp_max_gap": num("interp_max_gap", None),
            "interp_max_dist": num("interp_max_dist", None),
            "interp_max_detour": num("interp_max_detour", None),
            "interp_max_turn_deg": num("interp_max_turn_deg", None),
            "drop_unfixable_interp": bool(tk.get("drop_unfixable_interp", False)),
            "max_hold": num("max_hold", None),
            "pre_hold": num("pre_hold", None),
            "lone_spatial_gap": num("lone_spatial_gap", None),
            "lone_spatial_dist": num("lone_spatial_dist", None),
            "ability_jump_run_pad": bool(tk.get("ability_jump_run_pad", False)),
            "roster_snap": bool(tk.get("roster_snap", False)),
            "snap_w_face": float(tk.get("snap_w_face", 0.45)),
            "snap_w_dist": float(tk.get("snap_w_dist", 0.35)),
            "snap_w_color": float(tk.get("snap_w_color", 0.20)),
            "snap_max_cost": float(tk.get("snap_max_cost", 0.55)),
            "snap_min_face": float(tk.get("snap_min_face", 0.42)),
            "snap_min_margin": float(tk.get("snap_min_margin", 0.0)),
            "snap_min_yolo_conf": float(tk.get("snap_min_yolo_conf", 0.25)),
            "snap_soft_rim": bool(tk.get("snap_soft_rim", True)),
            "snap_max_gap": float(tk.get("snap_max_gap", 12.0)),
            "snap_bidirectional": bool(tk.get("snap_bidirectional", True)),
            "snap_rechain": bool(tk.get("snap_rechain", False))}


def _spawns_of(placed: list[dict] | None) -> dict[str, tuple[float, float]]:
    """placed から攻撃側・防衛側スポーンの座標 {"attack": (x, y), "defense": (x, y)} を取り出す。"""
    sp: dict[str, tuple[float, float]] = {}
    for c in placed or []:
        if str(c.get("name") or "").lower() != "spawn":
            continue
        low = str(c.get("super") or "").lower()
        if "attacker" in low:
            sp["attack"] = (float(c["x"]), float(c["y"]))
        elif "defender" in low:
            sp["defense"] = (float(c["x"]), float(c["y"]))
    return sp


def _agent_positions(cfg, meta, keep, agent_teams, color_team, mask, reg, placed, aspect, T, background,
                     out_dir, round_tac, log, icons=None, icon_frac=None, alive_fn=None, art=None, cache=None,
                     opening_fn=None):
    """節目ごとのミニマップ（前後 1 秒の数枚）でエージェントのアイコンを照合し、位置・ゾーンと配置図を作る。"""
    from . import agents as AG
    from . import minimap as MM
    if icons is None:
        icons = AG.load_icons(cfg, [a for ags in agent_teams.values() for a in ags if a], log=log)
    if not icons:
        return None
    icon_frac = icon_frac or ICON_FRAC
    am = _agent_match_params(cfg)
    neg_icons = AG.load_neg_icons() if am.get("neg_diff") is not None else None
    tp = _agent_temporal(cfg)
    spawns = _spawns_of(placed)
    spawn_window = float((cfg.get("tactics") or {}).get("spawn_window_seconds", 8.0))
    ct_fn = color_team if callable(color_team) else (lambda n_, _c=color_team: _c)
    base = board_base(background, mask, art=art)
    out = {}
    first = None
    n_found = n_try = n_frames = 0
    for (n, label), frames in sorted(keep.items()):
        if isinstance(frames, tuple):                 # 古い形（1 枚）
            frames = [frames]
        t = frames[0][1]
        color_team_n = ct_fn(n)
        team_color = {v: k for k, v in color_team_n.items()}
        alive = None
        if alive_fn is not None:
            try:
                a1, a2 = alive_fn(t)
                alive = {1: a1, 2: a2} if a1 is not None and a2 is not None else None
            except Exception:
                alive = None
        per = []

        def mt(mm, **kw):
            if not is_valid_minimap_frame(mm, mask):
                return []
            return AG.match(mm, icons, agent_teams, color_team_n, icon_frac=icon_frac,
                            mask=mask if mask is not None and mask.shape[:2] == mm.shape[:2] else None,
                            alive=alive, background=background if background.shape[:2] == mm.shape[:2] else None,
                            neg_icons=neg_icons, **am, **kw)
        rt_n = (round_tac or {}).get(n)
        start = rt_n.get("start") if isinstance(rt_n, dict) else None
        for d_, t_, mm in frames:
            t_masks = opening_fn(n, t_) if opening_fn is not None else None
            elapsed = (float(t_) - float(start)) if start is not None else None
            per.append((t_ - frames[0][1] + d_, mt(mm, team_masks=t_masks, elapsed=elapsed,
                                                  spawn_window=spawn_window, spawns=spawns)))
        if tp is not None and len(per) > 1:
            # 節目の前後の何枚かで、ほかのフレームで確かに見つかった検出を prior にして照合し直す
            res2 = AG.rematch_with_priors(
                [x[0] for x in per], [x[1] for x in per],
                lambda k, pr: mt(frames[k][2], prior=pr,
                                 team_masks=(opening_fn(n, frames[k][1]) if opening_fn is not None else None),
                                 elapsed=((float(frames[k][1]) - float(start)) if start is not None else None),
                                 spawn_window=spawn_window, spawns=spawns,
                                 **tp["match"]),
                window=tp["window"], strong=tp["strong"],
                overlap_margin=tp.get("overlap_margin"),
            )
            per = [(x[0], f2) for x, f2 in zip(per, res2)]
        for (_d, _t, mm), (_dt, f_) in zip(frames, per):
            if cache is not None:
                cache[id(mm)] = f_
            if f_ and (first is None or len(f_) > len(first[1])):
                first = (mm, f_)
        found = AG.consensus(per, alive=alive, cap_over=am.get("cap_over")) if len(per) > 1 else per[0][1]
        n_try += 1
        n_frames += len(frames)
        n_found += len(found)
        ents = []
        for f in found:
            c = MM.region_of(reg, placed, f["x"], f["y"]) if reg else None
            if c is None:
                c, dist = MM.nearest(placed, f["x"], f["y"], aspect)
                if dist > 0.18:
                    c = None
            zone = zone_of(c)
            ents.append({"agent": f["agent"], "team": f["team"], "x": round(f["x"], 4), "y": round(f["y"], 4),
                         "zone": zone, "callout": (f"{zone} {c['name']}" if c and zone in SITE_SUPERS else
                                                    (c["name"] if c else "?")),
                         "score": round(f["score"], 2), "color": team_color.get(f["team"]) or f.get("color"),
                         "rim": f.get("rim")})
        out.setdefault(str(n), {})[label] = ents
        rt = round_tac.get(n)
        if rt is not None and out_dir and label == "1:40":     # 配置図はラウンド開始時だけ
            p = Path(out_dir) / "_tactics" / f"board_r{n:02d}_140.jpg"
            bw, bh = base.shape[1], base.shape[0]
            if len(ents) >= 3:
                # 放送のミニマップの座標のまま描く（下地は放送の座標に写した公式のマップ画像）
                board_png(base, ents, icons, p, lambda e: (e["x"] * bw, e["y"] * bh), f"R{n} 1:40")
            else:
                # 開始直後はスポーンでアイコンが重なって照合しきれないことがある。そのときは別の時刻の図にせず、
                # 開始時の放送のミニマップそのものを載せる
                raw = cv2.resize(frames[0][2], (bw, bh), interpolation=cv2.INTER_CUBIC)
                board_png(raw, ents, icons, p, lambda e: (e["x"] * bw, e["y"] * bh), f"R{n} 1:40")
            rt.setdefault("boards", {})["1:40"] = str(p)
    if first is not None and out_dir:
        AG.contact_sheet(first[0], first[1], icons, Path(out_dir) / "_tactics" / "agents_check.jpg", icon_frac=icon_frac)
    if log:
        log(f"    エージェントの位置：{n_try} 個の節目（{n_frames} 枚）で平均 {n_found / max(1, n_try):.1f} 人"
            f"（アイコン {len(icons)} 種・前後のフレームで確かめたもの）")
    return out


def spawn_scale(placed: list[dict], aspect: float = 1.0) -> float:
    """両スポーン間の距離（ミニマップの正規化座標）。追跡の「走って届く距離」の物差し。"""
    sp = {}
    for c in placed or []:
        if str(c.get("name") or "").lower() != "spawn":
            continue
        low = str(c.get("super") or "").lower()
        key = "a" if "attacker" in low else "d" if "defender" in low else None
        if key:
            sp[key] = (float(c["x"]), float(c["y"]))
    if len(sp) == 2:
        d = math.hypot((sp["a"][0] - sp["d"][0]) * aspect, sp["a"][1] - sp["d"][1])
        if d > 0.15:
            return d
    return 0.75


def _dump_sheets(tiles: list, d: Path, per: int = 12, cols: int = 3) -> None:
    """書き出したフレームを 2 倍に拡大し、残した検出（緑の丸＋「名前 点」）と捨てた候補
    （赤の ×＋理由）を重ねて並べる。1 枚に per フレームまで、あふれたら sheet_2.jpg…。"""
    for page in range(0, len(tiles), per):
        cells = []
        for fname, mm, found, dbg in tiles[page:page + per]:
            img = cv2.resize(mm, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
            h, w = img.shape[:2]
            for f in found:
                x, y = int(f["x"] * w), int(f["y"] * h)
                cv2.circle(img, (x, y), 12, (0, 220, 0), 2, cv2.LINE_AA)
                label = f"{f.get('agent') or '?'} {f['score']:.2f}"
                cv2.putText(img, label, (x + 6, y - 6), cv2.FONT_HERSHEY_SIMPLEX, 0.4, (0, 0, 0), 3, cv2.LINE_AA)
                cv2.putText(img, label, (x + 6, y - 6), cv2.FONT_HERSHEY_SIMPLEX, 0.4, (0, 255, 0), 1, cv2.LINE_AA)
            for r in dbg:
                x, y = int(r["x"] * w), int(r["y"] * h)
                cv2.drawMarker(img, (x, y), (0, 0, 255), cv2.MARKER_TILTED_CROSS, 14, 2)
                cv2.putText(img, str(r["reason"]), (x + 6, y - 6), cv2.FONT_HERSHEY_SIMPLEX, 0.4,
                            (0, 0, 255), 1, cv2.LINE_AA)
            cv2.putText(img, fname, (4, h - 6), cv2.FONT_HERSHEY_SIMPLEX, 0.4, (255, 255, 255), 1, cv2.LINE_AA)
            cells.append(img)
        cw = max(c.shape[1] for c in cells)
        ch = max(c.shape[0] for c in cells)
        padded = []
        for c in cells:
            p = np.full((ch, cw, 3), 30, np.uint8)
            p[:c.shape[0], :c.shape[1]] = c
            padded.append(p)
        rows = []
        for i in range(0, len(padded), cols):
            row = padded[i:i + cols]
            row += [np.full((ch, cw, 3), 30, np.uint8)] * (cols - len(row))
            rows.append(np.hstack(row))
        name = "sheet.jpg" if page == 0 else f"sheet_{page // per + 1}.jpg"
        cv2.imwrite(str(d / name), np.vstack(rows), [cv2.IMWRITE_JPEG_QUALITY, 85])


def _agents_dump(cfg, todo, out_dir, agent_teams, icons, icon_frac, params, ct_fn, alive_fn, mask,
                 background, starts, log=None):
    """確認用に、照合するフレーム（todo）をラウンドと時刻にまんべんなく散るよう等間隔に選び、
    <out_dir>/_tactics/agents_dump/ に書き出す。meta.json・sheet.jpg から照合の良し悪しを実データで数える
    （tools/agents_eval.py）。選んだフレームはキャッシュを使わず、debug を付けてもう一度照合する。"""
    from . import agents as AG
    n_dump = int((cfg.get("tactics") or {}).get("agents_dump") or 0)
    if n_dump < 1 or not todo:
        return
    d = Path(out_dir) / "_tactics" / "agents_dump"
    d.mkdir(parents=True, exist_ok=True)
    step = max(1, len(todo) // n_dump)
    picked = todo[::step][:n_dump]
    icons_dir = d / "icons"
    icons_dir.mkdir(parents=True, exist_ok=True)
    for name, ic in icons.items():
        if ic is not None and ic.size:
            cv2.imwrite(str(icons_dir / f"{AG._norm(name)}.png"), ic)
    if mask is not None and mask.size:
        cv2.imwrite(str(d / "mask.png"), (np.asarray(mask).astype(np.uint8) * 255)
                    if mask.dtype == bool else np.asarray(mask).astype(np.uint8))
    if background is not None and background.size:
        cv2.imwrite(str(d / "background.png"), background)
    frames_meta, tiles = [], []
    stat = Counter()
    for n, (t, mm) in picked:
        color_team_n = ct_fn(n)
        alive = None
        if alive_fn is not None:
            try:
                a1, a2 = alive_fn(t)
                alive = {1: a1, 2: a2} if a1 is not None and a2 is not None else None
            except Exception:
                alive = None
        dbg: list = []
        neg_icons = AG.load_neg_icons() if params.get("neg_diff") is not None else None
        found = AG.match(mm, icons, agent_teams, color_team_n, icon_frac=icon_frac,
                         mask=mask if mask is not None and mask.shape[:2] == mm.shape[:2] else None,
                         alive=alive,
                         background=background if background is not None and background.shape[:2] == mm.shape[:2] else None,
                         debug=dbg, neg_icons=neg_icons, **params)
        sec = t - starts.get(n, t)
        fname = f"r{n:02d}_t{max(0, int(round(sec))):03d}.png"
        cv2.imwrite(str(d / fname), mm)
        frames_meta.append({"file": fname, "round": int(n), "t": round(sec, 1),
                            "color_team": {k: int(v) for k, v in color_team_n.items()},
                            "alive": ({str(k): int(v) for k, v in alive.items()} if alive else None),
                            "found": found, "rejected": dbg})
        stat["cand"] += len(found) + len(dbg)
        stat["kept"] += len(found)
        for r in dbg:
            stat[r["reason"]] += 1
        tiles.append((fname, mm, found, dbg))
    (d / "meta.json").write_text(json.dumps(
        {"teams": {str(k): list(v) for k, v in agent_teams.items()},
         "icon_frac": round(float(icon_frac), 4), "params": dict(params), "frames": frames_meta},
        ensure_ascii=False), "utf-8")
    _dump_sheets(tiles, d)
    if log:
        log(f"    エージェントの照合：候補 {stat['cand']}・残した {stat['kept']}・捨てた"
            f"（filled {stat['filled']} / flat {stat['flat']} / margin {stat['margin']} / "
            f"thr {stat['thr']} / cap {stat['cap']}）")


def _match_dump(out_dir, res: list, starts: dict, log=None) -> Path:
    """追跡に使ったフレームごとの agents.match の結果（ring・margin・overlap・rim を含むそのまま）を
    <out_dir>/_tactics/agents_dump/match_dump.json に書く。形は {"frames": [{"round", "t"（開始からの秒）, "found"}]}。"""
    d = Path(out_dir) / "_tactics" / "agents_dump"
    d.mkdir(parents=True, exist_ok=True)
    frames = [{"round": int(n), "t": round(float(t) - starts.get(n, float(t)), 2), "found": found or []}
              for n, (t, found) in sorted(res, key=lambda x: (x[0], x[1][0]))]
    p = d / "match_dump.json"
    p.write_text(json.dumps({"frames": frames}, ensure_ascii=False, default=float), "utf-8")
    if log:
        log(f"    照合の生の結果：{len(frames)} フレームを {p.name} に書き出しました")
    return p


def _round_deaths(r: dict) -> dict | None:
    """ラウンドの入力の "deaths"（[{"team": 1|2, "agent", "t"（動画の秒）}]）を {(team, agent): 時刻} に。"""
    out = {}
    for e in r.get("deaths") or []:
        try:
            key, t = (int(e["team"]), str(e["agent"])), float(e["t"])
        except (KeyError, TypeError, ValueError):
            continue
        if key[0] in (1, 2) and key[1]:
            out[key] = min(t, out.get(key, t))
    return out or None


def _round_ults(r: dict) -> dict | None:
    """ラウンドの入力の "ults"（[{"team": 1|2, "agent", "t"（ラウンド内の秒）}]）を {(team, agent): [時刻]} に。"""
    out: dict = {}
    for e in r.get("ults") or []:
        try:
            key, t = (int(e["team"]), str(e["agent"])), float(e["t"])
        except (KeyError, TypeError, ValueError):
            continue
        if key[0] in (1, 2) and key[1]:
            out.setdefault(key, []).append(t)
    return out or None


def _track_walls(tcfg: dict, mask, art_ok: bool, log=None):
    """追跡に使う壁の形（vreplay.walls.Walls）。公式のマップ画像で位置合わせできた床のマスクがあり、
    tactics.track_walls が偽でないときだけ（放送の色から作った床は穴・島があり、偽の壁になるので使わない）。"""
    if not art_ok or mask is None or not tcfg.get("track_walls", True):
        return None
    from . import walls as WL
    try:
        return WL.Walls(mask)
    except ValueError as e:
        if log:
            log(f"    壁の形を作れませんでした（{e}）。追跡は壁なしで続けます")
        return None


def _agent_tracks(cfg, keep_trk, keep, agent_teams, color_team, mask, reg, placed, aspect, background,
                  round_tac, log, icons=None, icon_frac=None, alive_fn=None, every: float = 5.0,
                  cache: dict | None = None, threads: int = 4, out_dir=None, deaths_by_n: dict | None = None,
                  ults_by_n: dict | None = None, walls=None, opening_fn=None):
    """track_every 秒ごと（＋節目の前後）のミニマップでアイコンを照合し、走れる速さの制約で
    エージェントごとの軌跡にする（vreplay.track）。rt["tracks"] = {"1": {"Jett": [[e, x, y, conf, src, zone, callout]]}}
    deaths_by_n: {ラウンド: {(team, agent): 死んだ時刻}}。あればその時刻で軌跡を切る（死んだ後の検出は使わない）。
    ults_by_n: {ラウンド: {(team, agent): [ウルトの使用時刻（ラウンド内の秒）]}}。Omen のウルトの窓に使う。
    walls: 壁の形（_track_walls）。あれば走る遷移・補間が壁を通り抜けない。"""
    from . import agents as AG
    from . import minimap as MM
    from . import track as TR
    if icons is None:
        icons = AG.load_icons(cfg, [a for ags in agent_teams.values() for a in ags if a], log=log)
    if not icons:
        return
    icon_frac = icon_frac or ICON_FRAC
    am = _agent_match_params(cfg)
    neg_icons = AG.load_neg_icons() if am.get("neg_diff") is not None else None
    scale = spawn_scale(placed, aspect)
    spawns = _spawns_of(placed)
    frames_by_n: dict[int, list] = {}
    for (n, _g), (_d, t, mm) in keep_trk.items():
        frames_by_n.setdefault(n, []).append((t, mm))
    for (n, _label), lst in keep.items():
        for item in (lst if isinstance(lst, list) else [lst]):
            frames_by_n.setdefault(n, []).append((item[1], item[2]))
    n_pts = n_det = 0
    cache = cache if cache is not None else {}

    ct_fn = color_team if callable(color_team) else (lambda n_, _c=color_team: _c)

    tp = _agent_temporal(cfg)
    tk = _track_params(cfg)
    spawn_window = float((cfg.get("tactics") or {}).get("spawn_window_seconds", 8.0))
    valid_cache: dict[int, bool] = {}

    def _is_valid(m_img: np.ndarray | None) -> bool:
        key = id(m_img)
        v = valid_cache.get(key)
        if v is None:
            v = is_valid_minimap_frame(m_img, mask)
            valid_cache[key] = v
        return v

    def one(item, n=0, prior=None):
        t, mm = item
        if not _is_valid(mm):
            return t, []
        deaths_n = (deaths_by_n or {}).get(n)
        if prior is None and id(mm) in cache:
            return t, AG.drop_dead(cache[id(mm)], t, deaths_n, tk["death_grace"])
        alive = None
        if alive_fn is not None:
            try:
                a1, a2 = alive_fn(t)
                alive = {1: a1, 2: a2} if a1 is not None and a2 is not None else None
            except Exception:
                alive = None
        t_masks = opening_fn(n, t) if opening_fn is not None else None
        rt_n = (round_tac or {}).get(n)
        start = rt_n.get("start") if isinstance(rt_n, dict) else None
        elapsed = (float(t) - float(start)) if start is not None else None
        found = AG.match(mm, icons, agent_teams, ct_fn(n), icon_frac=icon_frac,
                         mask=mask if mask is not None and mask.shape[:2] == mm.shape[:2] else None,
                         alive=alive, background=background if background.shape[:2] == mm.shape[:2] else None,
                         neg_icons=neg_icons, team_masks=t_masks,
                         elapsed=elapsed, spawn_window=spawn_window, spawns=spawns,
                         **am, **({"prior": prior, **tp["match"]} if prior else {}))
        # 死んだ選手（キルの時刻 + death_grace 秒以降）の検出は、cap_over で残したものも含めて使わない
        return t, AG.drop_dead(found, t, deaths_n, tk["death_grace"])

    # 照合（1 枚 0.1〜0.2 秒）は OpenCV が GIL を外すので、スレッドで並べる
    from concurrent.futures import ThreadPoolExecutor
    todo = [(n, it) for n, frs in sorted(frames_by_n.items()) for it in sorted(frs, key=lambda x: x[0])]
    if out_dir and int((cfg.get("tactics") or {}).get("agents_dump") or 0) >= 1:
        _agents_dump(cfg, todo, out_dir, agent_teams, icons, icon_frac, am, ct_fn, alive_fn, mask,
                     background, {n: float(rt["start"]) for n, rt in round_tac.items()}, log)
    with ThreadPoolExecutor(max_workers=max(1, threads), thread_name_prefix="素材-追跡") as ex:
        res = list(ex.map(lambda x: (x[0], one(x[1], x[0])), todo))
        if tp is not None:
            # 時系列の照合前の統合：同じラウンドの前後 window 秒で確かに見つかった検出を prior にして照合し直す
            # （ラウンドは跨がない。prior が無いフレームは 1 周目のまま）
            pri = [None] * len(todo)
            for n in {n for n, _ in todo}:
                ks = [k for k, (n2, _) in enumerate(todo) if n2 == n]
                times = [res[k][1][0] for k in ks]
                found = [res[k][1][1] for k in ks]
                for li, k in enumerate(ks):
                    pri[k] = AG.priors_for(times, found, li, window=tp["window"], strong=tp["strong"],
                                           overlap_margin=tp.get("overlap_margin")) or None
            redo = [k for k in range(len(todo)) if pri[k] and _is_valid(todo[k][1][1])]
            for k, r2 in zip(redo, ex.map(lambda k: one(todo[k][1], todo[k][0], prior=pri[k]), redo)):
                res[k] = (todo[k][0], r2)
    found_by_n: dict[int, list] = {}
    for n, tf in res:
        found_by_n.setdefault(n, []).append(tf)
    for n, found in sorted(found_by_n.items()):
        rt = round_tac.get(n)
        if rt is None:
            continue
        n_det += sum(len(f_) for _, f_ in found)
        start = float(rt["start"])
        ults_r = {k: [start + x for x in xs] for k, xs in ((ults_by_n or {}).get(n) or {}).items()} or None
        rules = TR.jump_rules((cfg.get("tactics") or {}).get("jump"))
        fixed: dict = {}
        jumps: dict = {}
        interp_kind_d: dict = {}
        unknown_reasons_d: dict = {}
        unid_d: list = []
        side1 = _canon(rt.get("side1"))
        atk_team = 1 if side1 == ATTACK else 2 if side1 == DEFENSE else None
        trk = TR.build(found, start, float(rt["end"]), scale, every=every, aspect=aspect,
                       deaths=(deaths_by_n or {}).get(n), fixed=fixed, ults=ults_r, jumps=jumps,
                       icon_frac=icon_frac, rules=rules, walls=walls,
                       lone_gap=tk["lone_gap"], lone_score=tk["lone_score"], lone_hold=tk["lone_hold"],
                       lone_span=tk["lone_span"], early_enemy_sec=tk["early_enemy_sec"],
                       spawns=spawns, attack_team=atk_team,
                       rescue_missing=tk["rescue_missing"], anchor_teams=tk["anchor_teams"],
                       backfill_start=tk["backfill_start"], spawn_window=spawn_window,
                       interp_kind=interp_kind_d,
                       interp_max_gap=tk["interp_max_gap"],
                       interp_max_dist=tk["interp_max_dist"],
                       interp_max_detour=tk["interp_max_detour"],
                       interp_max_turn_deg=tk["interp_max_turn_deg"],
                       drop_unfixable_interp=tk["drop_unfixable_interp"],
                       max_hold=tk["max_hold"],
                       pre_hold=tk["pre_hold"],
                       unknown_reasons=unknown_reasons_d,
                       lone_spatial_gap=tk["lone_spatial_gap"],
                       lone_spatial_dist=tk["lone_spatial_dist"],
                       ability_jump_run_pad=tk["ability_jump_run_pad"],
                       roster=agent_teams,
                       color_team=ct_fn(n),
                       unidentified=unid_d,
                       roster_snap=tk["roster_snap"],
                       snap_w_face=tk["snap_w_face"],
                       snap_w_dist=tk["snap_w_dist"],
                       snap_w_color=tk["snap_w_color"],
                       snap_max_cost=tk["snap_max_cost"],
                       snap_min_face=tk["snap_min_face"],
                       snap_min_margin=tk["snap_min_margin"],
                       snap_min_yolo_conf=tk["snap_min_yolo_conf"],
                       snap_soft_rim=tk["snap_soft_rim"],
                       snap_max_gap=tk["snap_max_gap"],
                       snap_bidirectional=tk["snap_bidirectional"],
                       snap_rechain=tk["snap_rechain"])
        def _zone_callout(x: float, y: float) -> tuple[str, str]:
            c = MM.region_of(reg, placed, x, y) if reg else None
            if c is None:
                c, dist = MM.nearest(placed, x, y, aspect)
                if dist > 0.18:
                    c = None
            zone = zone_of(c)
            callout = f"{zone} {c['name']}" if c and zone in SITE_SUPERS else (c["name"] if c else "?")
            return zone, callout

        out: dict = {}
        for (team, agent), pts in trk.items():
            lst = []
            for e, x, y, conf, src in pts:
                zone, callout = _zone_callout(x, y)
                lst.append([e, x, y, conf, src, zone, callout])
            out.setdefault(str(team), {})[agent] = lst
            n_pts += len(lst)
        rt["tracks"] = out
        if unid_d:
            for u in unid_d:
                uz, uc = _zone_callout(float(u["x"]), float(u["y"]))
                u["zone"] = uz
                u["callout"] = uc
            rt["tracks_unidentified"] = unid_d
        if fixed:                                   # 孤立した外れ値として前後の中点に置き換えた点（開始からの秒）
            rt["tracks_fixed"] = {f"{tm}:{ag}": es for (tm, ag), es in sorted(fixed.items())}
        if jumps:                                   # 採用した跳躍（開始からの秒）
            rt["tracks_jumps"] = {f"{tm}:{ag}": js for (tm, ag), js in sorted(jumps.items())}
        if interp_kind_d:                           # 補間点（src == "interp"）の種別
            rt["tracks_interp_kind"] = {f"{tm}:{ag}": ks for (tm, ag), ks in sorted(interp_kind_d.items()) if ks}
        if unknown_reasons_d:                       # 不明にした時刻（欠測・補間除外）の理由
            rt["tracks_unknown_reasons"] = {f"{tm}:{ag}": ks for (tm, ag), ks in sorted(unknown_reasons_d.items()) if ks}
    if out_dir and int((cfg.get("tactics") or {}).get("match_dump") or 0) >= 1:
        _match_dump(out_dir, res, {n: float(rt["start"]) for n, rt in round_tac.items()}, log)
    if log:
        n_r = sum(1 for rt in round_tac.values() if rt.get("tracks"))
        log(f"    エージェントの追跡：{n_r} ラウンド・軌跡の点 {n_pts}（照合で見つかった {n_det} 個から、"
            f"走って届く距離でつないだもの・{every:.0f} 秒ごと）")


def _snaps(round_tac: dict, by_sample: dict, by_sample_area: dict, start_by_n: dict, every: float = 10.0) -> None:
    """開始（1:40）から every 秒ごとの、チーム別のゾーン・エリアの人数。
    エージェントの軌跡が 3 人以上あるチームはそれを使い（src=agents）、無ければミニマップの点（src=dots）。"""
    for n, rt in round_tac.items():
        st = start_by_n.get(n)
        if st is None:
            continue
        dur = float(rt["end"]) - st
        mine = sorted((t, cnts) for (nn, t), cnts in by_sample.items() if nn == n)
        mine_a = {t: cnts for (nn, t), cnts in by_sample_area.items() if nn == n}
        snaps = {}
        e = 0.0
        while e <= dur + 0.5:
            snap = {}
            for team in (1, 2):
                tr = (rt.get("tracks") or {}).get(str(team)) or {}
                pts = []
                for agent, lst in tr.items():
                    p = min(lst, key=lambda q: abs(q[0] - e)) if lst else None
                    if p is not None and abs(p[0] - e) <= 2.6:
                        pts.append((agent, p))
                if len(pts) >= 3:
                    zs, ar = Counter(), Counter()
                    for agent, p in pts:
                        zs[p[5]] += 1
                        ar[area_name(p[5], p[6]) or p[5]] += 1
                    unid_pts = []
                    for u in (rt.get("tracks_unidentified") or []):
                        if u.get("team") != team or u.get("reason") in ("dup_confirmed", "low_yolo_conf"):
                            continue
                        if abs(float(u["t"]) - e) > 0.55:
                            continue
                        ux, uy = float(u["x"]), float(u["y"])
                        if any(math.hypot(ux - float(p[1]), uy - float(p[2])) <= 0.02 for _, p in pts):
                            continue
                        if any(math.hypot(ux - float(q["x"]), uy - float(q["y"])) <= 0.02 for q in unid_pts):
                            continue
                        unid_pts.append(u)
                    for u in unid_pts[:max(0, 5 - len(pts))]:
                        uz = u.get("zone") or "?"
                        uc = u.get("callout") or "?"
                        zs[uz] += 1
                        ar[area_name(uz, uc) or uz] += 1
                    snap[str(team)] = {"zones": dict(zs), "areas": dict(ar), "src": "agents",
                                       "who": {agent: area_name(p[5], p[6]) or p[5] for agent, p in pts}}
                    continue
                near = [(abs(t - st - e), t, cnts) for t, cnts in mine if abs(t - st - e) <= 3.0]
                if near:
                    _, t, cnts = min(near, key=lambda x: x[0])
                    if cnts[team]:
                        snap[str(team)] = {"zones": dict(cnts[team]),
                                           "areas": dict((mine_a.get(t) or {1: {}, 2: {}})[team]), "src": "dots"}
            if snap:
                snaps[str(int(e))] = snap
            e += every
        rt["snaps"] = snaps


def _fit_overlay(bg: np.ndarray, placed: list[dict], dots: list[dict], path: Path) -> Path:
    """確認用：ミニマップの背景に、合わせたコールアウトと点を重ねた画像。"""
    img = cv2.resize(bg, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
    h, w = img.shape[:2]
    for d in dots[::7]:
        col = (60, 60, 255) if d["color"] == "warm" else (255, 200, 60)
        cv2.circle(img, (int(d["x"] * w), int(d["y"] * h)), 2, col, -1)
    for c in placed:
        x, y = int(c["x"] * w), int(c["y"] * h)
        col = {"A": (0, 220, 255), "B": (255, 120, 255), "C": (120, 255, 120)}.get(c["super"], (255, 255, 255))
        cv2.drawMarker(img, (x, y), col, cv2.MARKER_CROSS, 10, 2)
        label = (c["super"] + " " if c["super"] in SITE_SUPERS else "") + c["name"]
        cv2.putText(img, label[:18], (x + 4, y - 3), cv2.FONT_HERSHEY_SIMPLEX, 0.38, (0, 0, 0), 3, cv2.LINE_AA)
        cv2.putText(img, label[:18], (x + 4, y - 3), cv2.FONT_HERSHEY_SIMPLEX, 0.38, col, 1, cv2.LINE_AA)
    path.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(path), img, [cv2.IMWRITE_JPEG_QUALITY, 88])
    return path


def _centroid(dots: list[dict]) -> tuple[float, float] | None:
    if not dots:
        return None
    return (sum(d["x"] for d in dots) / len(dots), sum(d["y"] for d in dots) / len(dots))


# ---------------------------------------------------------------- 表示
def heatmap_png(tac: dict, path: Path, size: int = 512) -> Path | None:
    """grid を半透明の赤で重ねた PNG を作る（背景は保存済みのミニマップ）。"""
    bg = None
    if tac.get("background"):
        bg = cv2.imread(str(tac["background"]))
    if bg is None:
        return None
    h, w = bg.shape[:2]
    scale = size / max(h, w)
    bg = cv2.resize(bg, (max(1, int(w * scale)), max(1, int(h * scale))))
    g = np.array(tac.get("grid") or [], np.float32)
    if g.shape != (GRID, GRID):
        return None
    g = cv2.resize(g, (bg.shape[1], bg.shape[0]), interpolation=cv2.INTER_LINEAR)
    g = g / max(1.0, float(g.max()))
    overlay = np.zeros_like(bg)
    overlay[:, :, 2] = np.clip(g * 255, 0, 255).astype(np.uint8)
    out = cv2.addWeighted(bg, 0.65, overlay, 0.55, 0)
    path.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(path), out, [cv2.IMWRITE_PNG_COMPRESSION, 6])
    return path
