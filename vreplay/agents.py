"""ミニマップのアイコンから、どのエージェントがどこにいるかを読む（Valotactics のような配置図を作るため）。

チームの色の点だけでは「4-1 なのか 3-2 なのか」「誰がどこにいるか」が分からない。試合に出ている 10 人の
エージェントは VLR で分かっているので、そのエージェントのアイコン（valorant-api の displayIconSmall）を
ミニマップの上でテンプレート照合し、いちばん似ている場所を探す。

- 同じエージェントが両チームにいることがあるので、見つけた場所のアイコンの縁の色（暖色／寒色）でチームを決める
- 1 枚につき 1 エージェント 1 か所（両チームにいれば 2 か所）。似ている度合いがしきい値より低ければ「見えていない」
- アイコンは試合ごとにキャッシュ（output.dir/_cache/agent_icons）
"""
from __future__ import annotations

import json
import math
import re
import time
import warnings
from functools import lru_cache
from pathlib import Path
from urllib.request import urlopen

import cv2
import numpy as np

from . import icon_cls_onnx as _IC

API = "https://valorant-api.com/v1/agents?isPlayableCharacter=true"
# アイコンの縁の色。放送や圧縮で彩度が落ちるので広め（青緑は H≈85、背景の青 H≈115 は含めない）
WARM = [((0, 50, 80), (12, 255, 255)), ((165, 50, 80), (179, 255, 255))]
COOL = [((75, 40, 80), (100, 255, 255))]
# 観戦中（画面に映っている）の選手のアイコンは、チーム色ではなく黄色の縁になる
YELLOW = [((20, 90, 150), (34, 255, 255))]
RANGES = {"warm": WARM, "cool": COOL, "yellow": YELLOW}
# keep_unidentified 用の重複・アビリティ除外距離係数（D = icon_frac * H）
_UNID_SAME_DET_D = 0.25       # 既出力アイコン中心と同一検出とみなす半径
_UNID_CONFIRMED_DUP_D = 0.45  # 確定済み顔・事前座標アイコンの近傍除外半径
_UNID_ABILITY_GUARD_D = 0.50  # YOLO アビリティ誤認除外半径


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


def load_icons(cfg: dict, names: list[str], log=None) -> dict[str, np.ndarray]:
    """エージェント名 → アイコン（BGR、64×64）。取れなかったエージェントは入らない。"""
    d = Path(cfg["output"]["dir"]) / "_cache" / "agent_icons"
    d.mkdir(parents=True, exist_ok=True)
    meta_p = d / "agents.json"
    meta = None
    if meta_p.exists() and time.time() - meta_p.stat().st_mtime < 30 * 86400:
        try:
            meta = json.loads(meta_p.read_text("utf-8"))
        except Exception:
            meta = None
    if meta is None:
        try:
            with urlopen(API, timeout=30) as r:
                meta = [{"name": a["displayName"], "icon": a.get("displayIconSmall") or a.get("displayIcon")}
                        for a in json.load(r)["data"]]
            meta_p.write_text(json.dumps(meta, ensure_ascii=False), "utf-8")
        except Exception as e:
            if log:
                log(f"    エージェントのアイコンを取れませんでした（{e}）")
            meta = []
    by = {_norm(a["name"]): a for a in meta}
    out = {}
    for n in dict.fromkeys(names):
        a = by.get(_norm(n))
        if not a or not a.get("icon"):
            continue
        p = d / f"{_norm(n)}.png"
        if not p.exists():
            try:
                with urlopen(a["icon"], timeout=30) as r:
                    p.write_bytes(r.read())
            except Exception:
                continue
        img = cv2.imread(str(p), cv2.IMREAD_UNCHANGED)
        if img is None:
            continue
        if img.ndim == 3 and img.shape[2] == 4:
            al = img[:, :, 3:4].astype(np.float32) / 255.0
            img = (img[:, :, :3].astype(np.float32) * al + 90 * (1 - al)).astype(np.uint8)
        out[n] = cv2.resize(img, (64, 64), interpolation=cv2.INTER_AREA)
    return out


@lru_cache(maxsize=256)
def _circle_mask(size: int, r: float) -> np.ndarray:
    """円形マスク（大きさと半径だけで決まるので作り置きする。呼び出し側は読むだけ。書き換え不可にしてある）。"""
    yy, xx = np.mgrid[:size, :size]
    c = (size - 1) / 2
    m = (((xx - c) ** 2 + (yy - c) ** 2) <= (r * size) ** 2).astype(np.uint8) * 255
    m.flags.writeable = False
    return m


def _rim_color(img: np.ndarray, x: int, y: int, D: float) -> tuple[float, float]:
    """(x, y) を中心とするアイコンの縁（半径 0.42〜0.62 D の輪）の暖色・寒色の割合。"""
    H, W = img.shape[:2]
    r1, r0 = int(0.62 * D), 0.42 * D
    x0, x1, y0, y1 = max(0, x - r1), min(W, x + r1 + 1), max(0, y - r1), min(H, y + r1 + 1)
    crop = img[y0:y1, x0:x1]
    if crop.size == 0:
        return 0.0, 0.0
    hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
    yy, xx = np.mgrid[y0:y1, x0:x1]
    rr = np.hypot(xx - x, yy - y)
    ring = (rr >= r0) & (rr <= r1)
    if not ring.any():
        return 0.0, 0.0

    def frac(ranges):
        m = np.zeros(hsv.shape[:2], bool)
        for lo, hi in ranges:
            m |= cv2.inRange(hsv, np.array(lo, np.uint8), np.array(hi, np.uint8)).astype(bool)
        return float((m & ring).sum() / ring.sum())
    return frac(WARM), frac(COOL)


# 顔から探した場所（face_search）の縁の確かめに使う、彩度の下限を緩めた色の範囲
# （放送や圧縮でくすんだチーム色の輪も拾うため。顔のテンプレートがすでに強いので緩められる）
FACE_RING = {"warm": [((0, 25, 80), (12, 255, 255)), ((165, 25, 80), (179, 255, 255))],
             "cool": [((75, 25, 80), (100, 255, 255))]}


def _ring_frac(img: np.ndarray, x: int, y: int, D: float, ranges) -> float:
    """(x, y) を中心とするアイコンの縁（半径 0.42〜0.62 D の輪）で、色の範囲に入る画素の割合。"""
    H, W = img.shape[:2]
    r1, r0 = int(0.62 * D), 0.42 * D
    x0, x1, y0, y1 = max(0, x - r1), min(W, x + r1 + 1), max(0, y - r1), min(H, y + r1 + 1)
    crop = img[y0:y1, x0:x1]
    if crop.size == 0:
        return 0.0
    hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
    yy, xx = np.mgrid[y0:y1, x0:x1]
    ring = (np.hypot(xx - x, yy - y) >= r0) & (np.hypot(xx - x, yy - y) <= r1)
    if not ring.any():
        return 0.0
    m = np.zeros(hsv.shape[:2], bool)
    for lo, hi in ranges:
        m |= cv2.inRange(hsv, np.array(lo, np.uint8), np.array(hi, np.uint8)).astype(bool)
    return float((m & ring).sum() / ring.sum())


def _ring_kernel(D: float) -> np.ndarray:
    """アイコンの縁（チーム色の輪）に反応し、一様な色面には 0 になる核：輪の平均 − 内側（顔）の平均。"""
    s = int(np.ceil(D * 0.85)) * 2 + 1
    c = s // 2
    yy, xx = np.mgrid[:s, :s]
    r = np.hypot(xx - c, yy - c)
    ann = ((r >= 0.36 * D) & (r <= 0.56 * D)).astype(np.float32)
    inn = (r <= 0.28 * D).astype(np.float32)
    out = ((r >= 0.68 * D) & (r <= 0.85 * D)).astype(np.float32)     # 輪の外（大きすぎる D を弾く）
    return ann / max(1.0, ann.sum()) - 0.5 * inn / max(1.0, inn.sum()) - 0.3 * out / max(1.0, out.sum())


def _color_mask(img: np.ndarray, ranges) -> np.ndarray:
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    m = np.zeros(img.shape[:2], np.float32)
    for lo, hi in ranges:
        m = np.maximum(m, cv2.inRange(hsv, np.array(lo, np.uint8), np.array(hi, np.uint8)).astype(np.float32) / 255)
    return m


def _ring_response(img: np.ndarray, ranges, D: float) -> np.ndarray:
    return cv2.filter2D(_color_mask(img, ranges), -1, _ring_kernel(D), borderType=cv2.BORDER_CONSTANT)


def _on_floor(mask, x, y, W, H, tol: int = 2) -> bool:
    if mask is None:
        return True
    my = min(mask.shape[0] - 1, max(0, int(y * mask.shape[0] / H)))
    mx = min(mask.shape[1] - 1, max(0, int(x * mask.shape[1] / W)))
    return bool(mask[max(0, my - tol):my + tol + 1, max(0, mx - tol):mx + tol + 1].any())


def _peaks(R: np.ndarray, D: float, thr: float, k: int, mask=None, nms: float = 1.1) -> list[tuple[int, int, float]]:
    H, W = R.shape
    R = R.copy()
    out = []
    for _ in range(k * 4):
        _, mv, _, (x, y) = cv2.minMaxLoc(R)
        if mv < thr or len(out) >= k:
            break
        cv2.circle(R, (x, y), max(2, int(D * nms)), -1.0, -1)       # 同じアイコンの縁・向きの三角で 2 回拾わない
        edge = 0.5 * D
        if edge <= x < W - edge and edge <= y < H - edge and _on_floor(mask, x, y, W, H):
            out.append((x, y, float(mv)))
    return out


def estimate_icon_frac(imgs: list[np.ndarray], mask=None, fracs=None, icons: dict | None = None,
                       teams: dict | None = None, background: np.ndarray | None = None) -> float | None:
    """アイコンの直径（切り抜きの高さに対する比）を見積もる。
    放送のレイアウト（Riot・中国・韓国…）や解像度でミニマップの拡大率が違い、決め打ちの大きさだと
    照合も重なりの人数の見積もりも外れるため。エージェントの顔（icons・teams）があれば、顔の照合が
    いちばん合う大きさ（チーム色の対応は両方試す）、無ければ縁の輪の反応がいちばん強い大きさ。"""
    imgs = [m for m in imgs if m is not None and m.size][:12]
    if not imgs:
        return None
    if icons and teams and fracs is None:
        # まず縁の輪でおおよその大きさを決め、その前後だけ顔の照合で詰める（小さすぎる D は何にでも似てしまう）
        f0 = estimate_icon_frac(imgs, mask=mask, background=background)
        if f0 is None:
            return None
        return estimate_icon_frac(imgs, mask=mask, fracs=list(np.geomspace(max(0.028, f0 * 0.85), f0 * 1.2, 5)),
                                  icons=icons, teams=teams, background=background) or f0
    # 放送のミニマップのアイコンは高さの 3〜6.5% 程度（Riot 1080p で約 0.04、中国の放送で約 0.04、拡大表示で約 0.058）。
    # それより小さい大きさは何にでも反応してしまうので探さない
    fracs = list(fracs if fracs is not None else np.geomspace(0.03, 0.065, 10))
    WARM_RANGES, COOL_RANGES = WARM, COOL
    best = None
    for f in fracs:
        if f * min(m.shape[0] for m in imgs) < 6:
            continue
        if icons and teams:
            vals = []
            for img in imgs:
                per = []
                for ct in ({"warm": 1, "cool": 2}, {"warm": 2, "cool": 1}):
                    r = match(img, icons, teams, ct, icon_frac=f, mask=mask, thr=0.0, background=background,
                              strict=False)
                    per.append([e["score"] for e in r])
                vals += max(per, key=lambda v: sum(v))
            if len(vals) < 3:
                continue
            sc = float(np.mean(sorted(vals, reverse=True)[: max(3, len(vals) * 2 // 3)]))
        else:
            vals = []
            for img in imgs:
                D = f * img.shape[0]
                for ranges in (WARM_RANGES, COOL_RANGES):
                    vals += [p[2] for p in _peaks(_ring_response(img, ranges, D), D, 0.15, 3, mask)]
            if len(vals) < 3:
                continue
            sc = float(np.mean(sorted(vals, reverse=True)[: max(3, len(vals) // 2)]))
        if best is None or sc > best[0]:
            best = (sc, f)
    return best[1] if best else None


def find_icons(img: np.ndarray, icon_frac: float, mask=None, per_color: int = 5, thr: float = 0.22,
               background: np.ndarray | None = None, colors=("warm", "cool"), nms: float = 1.1,
               bg_mode: str = "subtract") -> list[dict]:
    """チーム色の輪からアイコンの中心を探す。返り値 [{"color", "x", "y"（正規化）, "ring"}]
    background（何枚かの中央値＝動かないものだけの画像）を渡すと、そこでも反応する場所（設置位置の赤い円・
    UI の色など、動かない色の模様）を差し引く。アイコンは動くので中央値には残らない。
    bg_mode="flag" では背景を差し引かずに山を拾い、各候補に "bg"（その場所の、膨らませた背景の輪の反応）を付ける。"""
    H, W = img.shape[:2]
    D = icon_frac * H
    out = []
    for color in colors:
        ranges = RANGES[color]
        R = _ring_response(img, ranges, D)
        Rb = None
        if background is not None and background.shape[:2] == img.shape[:2]:
            Rb = cv2.dilate(_ring_response(background, ranges, D), np.ones((3, 3), np.uint8))
            if bg_mode != "flag":
                R = R - np.clip(Rb, 0, None)
        for x, y, v in _peaks(R, D, thr, per_color, mask, nms=nms):
            e = {"color": color, "x": x / W, "y": y / H, "ring": round(v, 2), "px": (x, y)}
            if bg_mode == "flag":
                e["bg"] = round(float(Rb[y, x]), 2) if Rb is not None else 0.0
            out.append(e)
    return out


def _yolo_rim_scores(img: np.ndarray, cx: int, cy: int, D: float) -> dict[str, float]:
    """YOLO 検出中心のアイコン縁（0.42〜0.62 D）の暖色・寒色・黄色の生割合を返す。"""
    y_r = _ring_frac(img, cx, cy, D, YELLOW)
    w_r = _ring_frac(img, cx, cy, D, WARM)
    c_r = _ring_frac(img, cx, cy, D, COOL)
    if max(w_r, c_r) < 0.05:
        wf = _ring_frac(img, cx, cy, D, FACE_RING["warm"])
        cf = _ring_frac(img, cx, cy, D, FACE_RING["cool"])
    else:
        wf = cf = 0.0
    return {
        "warm": round(max(w_r, 0.6 * wf), 4),
        "cool": round(max(c_r, 0.6 * cf), 4),
        "yellow": round(y_r, 4),
        "raw_warm": round(w_r, 4),
        "raw_cool": round(c_r, 4),
        "face_warm": round(wf, 4),
        "face_cool": round(cf, 4),
    }


def _yolo_rim_color(
    img: np.ndarray,
    cx: int,
    cy: int,
    D: float,
    fallback_color: str = "warm",
) -> tuple[str, float]:
    """YOLO 検出中心のアイコン縁（0.42〜0.62 D）から warm / cool / yellow を判定する。"""
    rs = _yolo_rim_scores(img, cx, cy, D)
    y_r, w_r, c_r = rs["yellow"], rs["raw_warm"], rs["raw_cool"]
    if y_r >= 0.12 and y_r >= max(w_r, c_r):
        return "yellow", y_r
    if max(w_r, c_r) >= 0.05:
        return ("warm", w_r) if w_r >= c_r else ("cool", c_r)
    wf, cf = rs["face_warm"], rs["face_cool"]
    if max(wf, cf) >= 0.05:
        return ("warm", wf) if wf >= cf else ("cool", cf)
    fb = fallback_color if fallback_color in ("warm", "cool") else "warm"
    return fb, 0.0


def _find_icons_yolo_objects(
    img: np.ndarray,
    icon_frac: float,
    mask=None,
    *,
    yolo_session=None,
    yolo_model_path: str | Path | None = None,
    yolo_conf: float = 0.25,
    yolo_iou: float = 0.45,
    ability_conf: float | None = None,
    bg_mode: str = "subtract",
) -> tuple[list[dict], list[dict]] | None:
    """ONNX YOLO から agent 候補と ability_other 候補を生成する。セッション不可時は None。"""
    from . import yolo_onnx as YO

    sess = yolo_session if yolo_session is not None else YO.load_session(yolo_model_path)
    if sess is None:
        return None
    eff_ab = float(ability_conf) if ability_conf is not None else 0.30
    res = YO.detect_minimap_objects(
        img,
        session=sess,
        agent_conf=float(yolo_conf),
        ability_conf=eff_ab,
        iou_thres=float(yolo_iou),
        mask=mask,
    )
    if res is None:
        return None
    H, W = img.shape[:2]
    D = float(icon_frac) * H
    agents_out: list[dict] = []
    for d in res.get("agents") or []:
        cx = min(W - 1, max(0, int(round(float(d["x"]) * W))))
        cy = min(H - 1, max(0, int(round(float(d["y"]) * H))))
        rs = _yolo_rim_scores(img, cx, cy, D)
        if rs["yellow"] >= 0.12 and rs["yellow"] >= max(rs["raw_warm"], rs["raw_cool"]):
            color = "yellow"
            rim_team_ok = False
        elif max(rs["raw_warm"], rs["raw_cool"]) >= 0.05:
            color = "warm" if rs["raw_warm"] >= rs["raw_cool"] else "cool"
            rim_team_ok = True
        elif max(rs["face_warm"], rs["face_cool"]) >= 0.05:
            color = "warm" if rs["face_warm"] >= rs["face_cool"] else "cool"
            rim_team_ok = True
        else:
            fb = str(d.get("color") or "warm")
            color = fb if fb in ("warm", "cool") else "warm"
            rim_team_ok = False
        e: dict = {
            "color": color,
            "x": cx / W,
            "y": cy / H,
            "ring": round(float(d["conf"]), 2),
            "px": (cx, cy),
            "cand_source": "yolo",
            "yolo_conf": float(d["conf"]),
            "rim_scores": {"warm": rs["warm"], "cool": rs["cool"], "yellow": rs["yellow"]},
            "rim_team_ok": rim_team_ok,
        }
        if bg_mode == "flag":
            e["bg"] = 0.0
        agents_out.append(e)
    ab_out: list[dict] = []
    if ability_conf is not None:
        for d in res.get("abilities") or []:
            ax = min(W - 1, max(0, int(round(float(d["x"]) * W))))
            ay = min(H - 1, max(0, int(round(float(d["y"]) * H))))
            ab_out.append({
                "x": ax / W,
                "y": ay / H,
                "px": (ax, ay),
                "conf": float(d["conf"]),
            })
    return agents_out, ab_out


def _find_icons_yolo(
    img: np.ndarray,
    icon_frac: float,
    mask=None,
    *,
    yolo_session=None,
    yolo_model_path: str | Path | None = None,
    yolo_conf: float = 0.25,
    yolo_iou: float = 0.45,
    bg_mode: str = "subtract",
) -> list[dict] | None:
    """ONNX YOLO (agent クラス) からアイコン中心候補を生成する。セッション不可時は None。"""
    res = _find_icons_yolo_objects(
        img, icon_frac, mask,
        yolo_session=yolo_session, yolo_model_path=yolo_model_path,
        yolo_conf=yolo_conf, yolo_iou=yolo_iou, bg_mode=bg_mode,
    )
    return None if res is None else res[0]


def _is_spike_icon(img: np.ndarray, x: int, y: int, D: float, gold_min: float = 0.20) -> bool:
    """中心円内の金/琥珀色（スパイク）占有率が高く、チーム色・観戦黄リングを持たない構造かを判定する。"""
    got = _disc(img.shape, x, y, 0.45 * D)
    if got is None:
        return False
    x0, y0, x1, y1, disc = got
    if not disc.any():
        return False
    hsv = cv2.cvtColor(img[y0:y1, x0:x1], cv2.COLOR_BGR2HSV)
    gold = ((hsv[:, :, 0] >= 15) & (hsv[:, :, 0] <= 35)
            & (hsv[:, :, 1] >= 100) & (hsv[:, :, 2] >= 150))
    if float(gold[disc].mean()) < float(gold_min):
        return False
    w_r = _ring_frac(img, x, y, D, WARM)
    c_r = _ring_frac(img, x, y, D, COOL)
    y_r = _ring_frac(img, x, y, D, YELLOW)
    return max(w_r, c_r) < 0.05 and y_r < 0.05


def _merge_candidates(
    tmpl_cands: list[dict],
    yolo_cands: list[dict],
    D: float,
    merge_dist: float = 0.45,
) -> list[dict]:
    """YOLO 候補を優先して保持し、merge_dist*D 超離れたテンプレート候補だけを和集合に追加する。"""
    out = list(yolo_cands)
    min_px = max(0.0, float(merge_dist) * float(D))
    for tc in tmpl_cands:
        tx, ty = tc["px"]
        if all(math.hypot(yc["px"][0] - tx, yc["px"][1] - ty) > min_px for yc in yolo_cands):
            out.append(tc)
    return out


def _face_score(img: np.ndarray, px: tuple[int, int], tpl: np.ndarray, D: float, inner: float = 0.42,
                gray_w: float = 0.0, tcache: dict | None = None) -> float:
    """(px) の近く（±0.25D）で、顔のテンプレートとの似ている度合い（CCOEFF、円の内側だけ）。
    inner は照合に使う円形マスクの半径（D に対する比）。0.42 で今までと同じ。
    gray_w > 0 なら、グレースケール同士の CCOEFF をその重みで混ぜる（gray_w·灰 + (1−gray_w)·BGR。0 で今までと同じ）。
    tcache を渡すと、同じ tpl を大きさ d に縮めたもの（とその灰色版）を使い回す（値は渡さないときと同じ。
    1 つの dict は 1 つの tpl 専用に使うこと）。"""
    x, y = px
    best = -1.0
    for s in (0.9, 1.0, 1.1):
        d = max(6, int(round(D * s)))
        rad = max(2, int(round(0.25 * D))) + d // 2
        win = img[max(0, y - rad):y + rad + 1, max(0, x - rad):x + rad + 1]
        if win.shape[0] <= d or win.shape[1] <= d:
            continue
        if tcache is None:
            T = cv2.resize(tpl, (d, d), interpolation=cv2.INTER_AREA)
        else:
            T = tcache.get(d)
            if T is None:
                T = tcache[d] = cv2.resize(tpl, (d, d), interpolation=cv2.INTER_AREA)
        mk = _circle_mask(d, inner)
        r = cv2.matchTemplate(win, T, cv2.TM_CCOEFF_NORMED, mask=mk)
        r = np.nan_to_num(r, nan=-1.0, posinf=-1.0, neginf=-1.0)
        if gray_w:
            if tcache is None:
                Tg = cv2.cvtColor(T, cv2.COLOR_BGR2GRAY)
            else:
                Tg = tcache.get(("g", d))
                if Tg is None:
                    Tg = tcache[("g", d)] = cv2.cvtColor(T, cv2.COLOR_BGR2GRAY)
            rg = cv2.matchTemplate(cv2.cvtColor(win, cv2.COLOR_BGR2GRAY), Tg,
                                   cv2.TM_CCOEFF_NORMED, mask=mk)
            rg = np.nan_to_num(rg, nan=-1.0, posinf=-1.0, neginf=-1.0)
            r = gray_w * rg + (1.0 - gray_w) * r
        best = max(best, float(r.max()))
    return best


def _self_score(tpl: np.ndarray, D: float, inner: float = 0.42, gray_w: float = 0.0) -> float:
    """テンプレートの縮小への強さ c_a：大きさ D に縮めたものと、それを少しぼかした劣化版との似ている度合い。
    縮小で細部が多く消えるエージェント（Astra・Sova など）ほど小さく、本物に当たっても照合の点が出にくい。"""
    d = max(6, int(round(D)))
    T = cv2.resize(tpl, (d, d), interpolation=cv2.INTER_AREA)
    pad = cv2.copyMakeBorder(cv2.GaussianBlur(T, (0, 0), 0.8), 2, 2, 2, 2, cv2.BORDER_REPLICATE)
    mk = _circle_mask(d, inner)
    r = float(np.nan_to_num(cv2.matchTemplate(pad, T, cv2.TM_CCOEFF_NORMED, mask=mk), nan=-1.0).max())
    if gray_w:
        rg = float(np.nan_to_num(cv2.matchTemplate(cv2.cvtColor(pad, cv2.COLOR_BGR2GRAY),
                                                   cv2.cvtColor(T, cv2.COLOR_BGR2GRAY),
                                                   cv2.TM_CCOEFF_NORMED, mask=mk), nan=-1.0).max())
        r = gray_w * rg + (1.0 - gray_w) * r
    return r


def _disc(shape, x: float, y: float, r: float):
    """(x, y) を中心とする半径 r の円の内側を切り出す：(x0, y0, x1, y1, 真偽マスク)。"""
    H, W = shape[:2]
    x0, x1 = max(0, int(math.floor(x - r))), min(W, int(math.ceil(x + r)) + 1)
    y0, y1 = max(0, int(math.floor(y - r))), min(H, int(math.ceil(y + r)) + 1)
    if x1 <= x0 or y1 <= y0:
        return None
    yy, xx = np.mgrid[y0:y1, x0:x1]
    return x0, y0, x1, y1, ((xx - x) ** 2 + (yy - y) ** 2 <= r * r)


def _filled_ratio(img: np.ndarray, x: float, y: float, color: str, D: float) -> float:
    """中心から半径 0.28D の内側で、候補の色（warm / cool）が占める割合。塗りつぶしの丸は 1 に近い。"""
    got = _disc(img.shape, x, y, 0.28 * D)
    if got is None:
        return 0.0
    x0, y0, x1, y1, disc = got
    if not disc.any():
        return 0.0
    m = _color_mask(img[y0:y1, x0:x1], RANGES[color])
    return float(m[disc].mean())


def _face_std(img: np.ndarray, x: float, y: float, D: float) -> float:
    """中心から半径 0.30D の内側のグレースケールの標準偏差。床だけ・一様な面は小さい。"""
    got = _disc(img.shape, x, y, 0.30 * D)
    if got is None:
        return 0.0
    x0, y0, x1, y1, disc = got
    if not disc.any():
        return 0.0
    g = cv2.cvtColor(img[y0:y1, x0:x1], cv2.COLOR_BGR2GRAY)
    return float(g[disc].std())


def _guard_score(e: dict) -> float:
    """背景・負テンプレート等の既存ガードが参照する元の CCOEFF テンプレートスコアを返す。"""
    ts = e.get("tmpl_score")
    return float(e.get("score") or 0.0) if ts is None else float(ts)


def _assign(scores: np.ndarray) -> list[tuple[int, int]]:
    """行（アイコンの候補）と列（エージェント）の、合計が最大になる 1 対 1 の組。"""
    n, m = scores.shape
    if n == 0 or m == 0:
        return []
    try:
        from scipy.optimize import linear_sum_assignment
        r, c = linear_sum_assignment(-scores)
        return list(zip(r.tolist(), c.tolist()))
    except Exception:
        pass
    # scipy が無いとき：貪欲に（大きい順に、行・列が重ならないものから）
    order = sorted(((scores[i, j], i, j) for i in range(n) for j in range(m)), reverse=True)
    used_r, used_c, out = set(), set(), []
    for _, i, j in order:
        if i in used_r or j in used_c:
            continue
        used_r.add(i)
        used_c.add(j)
        out.append((i, j))
    return out


def match(img: np.ndarray, icons: dict[str, np.ndarray], teams: dict[int, list[str]], color_team: dict[str, int],
          icon_frac: float = 0.058, thr: float = 0.58, mask: np.ndarray | None = None,
          alive: dict[int, int] | None = None, background: np.ndarray | None = None,
          margin: float = 0.06, min_face_std: float = 12.0, crowded_margin: float = 0.10,
          strict: bool = True, debug: list | None = None, filled_rescue: float | None = None,
          tpl_fill_min: float = 0.35, margin_exclusive: bool = False, margin_pair: bool = False,
          gray_floor: float | None = None, gray_margin: float = 0.12, gray_face_std: float = 18.0,
          gray_ring: float = 0.30, face_inner: float = 0.42, bg_mode: str = "subtract",
          cand_nms: float = 0.8, cand_per_color: int = 12, face_search: bool = False,
          cap_over: float | None = None, gray_crowded: bool = False,
          fs_point: float = 0.06, fs_margin: float = 0.0, gray_w: float = 0.0,
          self_norm: float | None = None, prior: list[dict] | None = None, prior_bonus: float = 0.08,
          prior_move: float = 0.08, prior_relax: float = 0.06, prior_search: bool = True,
          exclusive_dist: float | None = None,
          neg_icons: dict[str, np.ndarray] | None = None, neg_diff: float | None = None,
          team_masks: dict[int, np.ndarray] | None = None,
          neg_roster_gate: bool = False,
          static_diff: float | None = 0.04, static_max_score: float = 0.66,
          elapsed: float | None = None, spawn_window: float = 8.0,
          spawns: dict | None = None, spawn_radius: float = 0.12,
          mpass2_min_score: float | None = None, mpass2_reject_worse: bool = False,
          prior_speed_scale: bool = False, prior_min_sep: float = 0.6,
          prior_fs_margin: float | None = None,
          yolo_enabled: bool = False, yolo_mode: str = "yolo_only",
          yolo_conf: float = 0.25, yolo_iou: float = 0.45,
          yolo_merge_dist: float = 0.45, yolo_model_path: str | Path | None = None,
          yolo_face_search: bool = True, yolo_trust_cand: bool = False,
          yolo_session=None,
          yolo_ability_conf: float | None = None, yolo_ability_dist: float = 0.85,
          yolo_ability_max_score: float = 0.75, spike_guard: bool = False,
          yolo_crowded_only: bool = False,
          yolo_rescue_conf: float | None = None, yolo_rescue_thr: float = 0.50,
          yolo_rescue_margin: float = 0.08, yolo_rescue_std: float = 12.0,
          yolo_hi_margin_conf: float | None = None, yolo_hi_margin: float = 0.03,
          yolo_hi_score: float = 0.68,
          keep_unidentified: bool = False, yolo_unid_conf: float = 0.25,
          soft_rim_color: bool = False, soft_rim_penalty: float = 0.25,
          icon_cls_enabled: bool = False, icon_cls_mode: str = "fusion",
          icon_cls_model_path: str | Path | None = None, icon_cls_session=None,
          icon_cls_weight: float = 0.50, icon_cls_temperature: float | None = None,
          icon_cls_yolo_only: bool = True, icon_cls_min_yolo_conf: float = 0.25,
          icon_cls_min_tmpl: float | None = 0.15, icon_cls_min_prob: float | None = None) -> list[dict]:
    """ミニマップ 1 枚で、誰がどこにいるか。
    ① 縁の輪（暖色・寒色・観戦中の黄色）から、アイコンらしい場所の候補を多めに拾う（重なったアイコンも
       拾えるよう、近い候補も残す）
    ② 各候補を 10 人の顔と比べ、「候補 ↔（チーム, エージェント）」を 1 対 1 で、合計がいちばん似る組に割り当てる。
       縁がチーム色の候補はそのチームにしか割り当てない（両チームに同じエージェントがいても分けられる）。
       黄色の縁（観戦中の選手）は顔だけで決める
    ③ 顔が似ていない候補（スキルの円・線・設置位置の印）は捨てる。誰か分からない丸は出さない
    strict=True（既定）では、さらに「出さない」ための確かめを行う：
       a. 塗りつぶしの丸（中心の同じ色の割合が 0.5 以上）は捨てる（理由 filled。黄色の縁には使わない）
       b. 顔の中身が無い（中心の標準偏差が min_face_std 未満）場所は捨てる（理由 flat）
       c. ほかの候補が 1.0D 以内にあれば crowded（重なりの印）
       d. 割り当てた組の点が、同じチーム（黄色なら全員）の 2 番目の顔より margin（crowded なら
          crowded_margin）以上強くなければ捨てる（理由 margin。そのチームの照合先が 1 人だけなら飛ばす）
    strict=False なら a〜d を行わない（今までと同じ動き。アイコンの大きさの見積もりで使う）。
    teams: {1: [5 人のエージェント], 2: [...]}、color_team: {"warm": 1 or 2, "cool": ...}、alive: {1: 生存人数, 2: ...}
    返り値 [{"agent", "team", "x", "y"（正規化）, "score", "ring", "guess", "color", "rim", "overlap", "margin"}]。
    color はチームの色、rim は候補の元の縁の色（warm / cool / yellow。黄色＝観戦中の選手。face・prior 由来は
    探したチームの色）。
    debug にリストを渡すと、捨てた候補を {"x", "y", "color", "agent", "score", "second", "second_agent",
    "faces", "ring", "reason"} で足す（faces はその候補を照合してよいエージェント全員の点の dict）。
    2 本目（agents-recall）のスイッチ（既定はすべて切。全部切なら 1 本目と 1 つも変わらない）：
      filled_rescue: 塗りつぶしの丸でも、顔そのものが縁の色を含むエージェントなら捨てずに残す（"rescued": "filled"）
      margin_exclusive: 2 番目の相手から、同じフレームですでに残した（チーム, エージェント）を外して 2 周目をやり直す
      margin_pair: 似た 2 人ほど必要な差を小さくする（"margin_pass": 2 が付いた検出は 2 周目）
      gray_floor: thr 未満でも条件付きで残す下限（"tier": "gray"）
      face_inner: _face_score の円形マスクの半径（0.42 で今までと同じ）
      bg_mode: "subtract"（背景を差し引く。今までと同じ）か "flag"（差し引かず、候補に背景の反応 "bg" を付ける）
      cand_nms / cand_per_color: 候補を拾うときの NMS の距離（D の比）と、色ごとの上限（既定は今までと同じ）
      face_search: 輪の候補が出ない枠を、顔のテンプレートでフレーム全体から探して足す（"source": "face"）
    3 本目（agents-recall3）のスイッチ（既定は切）：
      cap_over: 生存人数（HUD の読み）を超えても、顔の点がこれ以上で差の確かめも通る候補は残す（"over_cap": True）。
        HUD の読みが 0 のチームも照合先に入れる（読み違いで 0/0・2/0 になる場面で、本物を全部落とさないため）
      gray_crowded: 灰色帯（gray_floor）を crowded の候補にも使う（候補を多めに拾うとほとんどが crowded になるため）
    4 本目（agents-recall4）のスイッチ（既定は 3 本目と同じ動き）：
      fs_point / fs_margin: face_search で要る点と差（点 >= thr + fs_point、差 >= margin + fs_margin。既定 0.06 / 0）
      gray_w: 顔の点にグレースケールの CCOEFF をこの重みで混ぜる（0 で切）
      self_norm: エージェントごとの縮小への強さ c_a（_self_score）の差を点に足す係数
        （点 + self_norm·(照合先の c の平均 − c_a)。縮小に弱いテンプレートほど底上げ。None で切）
      prior: 前後のフレーム（同じラウンド）で確かに見つかった検出 [{"team", "agent", "x", "y"}]。
        その (チーム, エージェント) の prior_move 以内の候補の点に prior_bonus を足してから割り当て・しきい値を見る
        （"prior": True。出す "score" は足す前の点）。prior_search なら、それでも見つからない prior の
        エージェントを、前の位置の周り（prior_move）だけ thr − prior_relax で顔から探す（"source": "prior"）
    track_fix4 のスイッチ（既定は切）：
      exclusive_dist: 両チームに同じエージェントがいるとき、同じエージェント・別チームの 2 件が中心の距離
        exclusive_dist 以内なら、1 つのアイコンを両チームに割り当てたとみて点の高い方だけ残す（exclusive）。
        捨てた方は debug に理由 "exclusive" で足す
    track_fix5 のスイッチ（既定は切）：
      neg_icons / neg_diff: Yoru のテザーや Chamber のアンカー等の設置物負テンプレートとの照合スコアが
        エージェントの顔の score + neg_diff 以上なら設置物とみなして捨てる（理由 "neg"）。
      neg_roster_gate: 既定 False。True のとき、試合ロスター（teams）に Yoru がいなければ yoru_* の
        負テンプレートを適用しない（r2 全マップ検証で ascent の any が悪化したため既定は False）"""
    if img is None or img.size == 0:
        return []
    yolo_mode_norm = str(yolo_mode).lower()
    if yolo_enabled and yolo_mode_norm not in ("yolo_only", "union"):
        raise ValueError(f"Unsupported yolo_mode: {yolo_mode!r} (expected 'yolo_only' or 'union')")
    icon_cls_mode_norm = str(icon_cls_mode).lower()
    if icon_cls_enabled and icon_cls_mode_norm not in ("fusion", "rescue_only", "replace"):
        raise ValueError(f"Unsupported icon_cls_mode: {icon_cls_mode!r} (expected 'fusion', 'rescue_only', or 'replace')")
    H, W = img.shape[:2]
    D = icon_frac * H
    team_color = {t: c for c, t in color_team.items()}
    caps = {t: min(5, int((alive or {}).get(t, 5))) for t in (1, 2)}
    slots = [(t, a) for t in (1, 2) if caps[t] > 0 or cap_over is not None
             for a in dict.fromkeys(teams.get(t) or []) if a in icons]
    if not slots:          # 顔が無いときは輪の強い順に（エージェントは不明）
        out = []
        for color in ("warm", "cool"):
            team = color_team.get(color)
            if not caps.get(team):
                continue
            for f in find_icons(img, icon_frac, mask, per_color=caps[team], thr=0.3, background=background,
                                colors=(color,)):
                out.append({"agent": None, "team": team, "x": f["x"], "y": f["y"], "score": 0.0,
                            "ring": f["ring"], "guess": None, "color": color, "rim": f["color"],
                            "overlap": False, "margin": 0.0})
        return out
    def _tmpl_cands() -> list[dict]:
        return find_icons(
            img, icon_frac, mask,
            per_color=(max(cand_per_color, 16) if bg_mode == "flag" else cand_per_color),
            thr=0.15, background=background, colors=("warm", "cool", "yellow"),
            nms=cand_nms, bg_mode=bg_mode,
        )

    use_face_search = bool(face_search)
    yolo_cands_ref: list[dict] = []
    yolo_abilities: list[dict] = []
    if yolo_enabled:
        yolo_objs = _find_icons_yolo_objects(
            img, icon_frac, mask,
            yolo_session=yolo_session, yolo_model_path=yolo_model_path,
            yolo_conf=yolo_conf, yolo_iou=yolo_iou,
            ability_conf=yolo_ability_conf, bg_mode=bg_mode,
        )
        if yolo_objs is None:
            warnings.warn(
                "yolo_enabled=True ですが ONNX セッションが利用できないためテンプレート検出にフォールバックします",
                RuntimeWarning,
                stacklevel=2,
            )
            cands = _tmpl_cands()
        else:
            yolo_cands, yolo_abilities = yolo_objs
            yolo_cands_ref = yolo_cands
            if yolo_mode_norm == "union":
                cands = _merge_candidates(_tmpl_cands(), yolo_cands, D, merge_dist=yolo_merge_dist)
                if yolo_abilities:
                    ab_px = float(yolo_ability_dist) * D
                    ag_px = 0.70 * D
                    for c in cands:
                        if c.get("cand_source") == "yolo":
                            continue
                        cx, cy = c["px"]
                        has_ag = any(math.hypot(yc["px"][0] - cx, yc["px"][1] - cy) <= ag_px for yc in yolo_cands)
                        has_ab = any(math.hypot(ab["px"][0] - cx, ab["px"][1] - cy) <= ab_px for ab in yolo_abilities)
                        if has_ab and not has_ag:
                            c["near_ability"] = True
            else:
                cands = yolo_cands
                if not yolo_face_search:
                    use_face_search = False
    else:
        cands = _tmpl_cands()
    if not cands and not use_face_search:
        return []
    ags = list(dict.fromkeys(a for _, a in slots))
    off = {a: 0.0 for a in ags}
    if self_norm:
        cs = {a: _self_score(icons[a], D, inner=face_inner, gray_w=gray_w) for a in ags}
        mc = float(np.mean(list(cs.values())))
        off = {a: float(self_norm) * (mc - cs[a]) for a in ags}

    tcaches: dict[str, dict] = {}     # エージェントごとの縮小テンプレートの作り置き（この照合の中だけ）

    def fscore(px, a) -> float:
        return _face_score(img, px, icons[a], D, inner=face_inner, gray_w=gray_w,
                           tcache=tcaches.setdefault(a, {})) + off[a]

    if cands:
        face = np.array([[fscore(f["px"], a) for a in ags] for f in cands])
        S = np.array([[face[i, ags.index(a)] for t, a in slots] for i in range(len(cands))])
    else:
        face = np.zeros((0, len(ags)))
        S = np.zeros((0, len(slots)))
    face_tmpl = face.copy()
    S_tmpl = S.copy()

    def team_agents(f) -> list[str]:
        """その候補を照合してよいエージェント（縁がチーム色なら同じチーム、黄色なら 10 人全員）。"""
        if f["color"] == "yellow":
            return ags
        t = color_team.get(f["color"])
        if t is None:
            return ags
        return [a for a in dict.fromkeys(teams.get(t) or []) if a in icons]

    cls_used = [False] * len(cands)
    cls_prob_slot = np.full(S.shape, np.nan, dtype=np.float64)
    cls_prob_match = np.full(S.shape, np.nan, dtype=np.float64)
    S_unid = S_tmpl.copy()
    S_fused_rescue = S_tmpl.copy()

    if icon_cls_enabled and cands:
        if icon_cls_yolo_only:
            cls_idx = [
                i for i, f in enumerate(cands)
                if f.get("cand_source") == "yolo"
                and float(f.get("yolo_conf") or 0.0) >= float(icon_cls_min_yolo_conf)
            ]
        else:
            cls_idx = list(range(len(cands)))

        if cls_idx:
            cls_res = _IC.predict_logits(
                img,
                [cands[i]["px"] for i in cls_idx],
                D,
                session=icon_cls_session,
                model_path=icon_cls_model_path,
            )
            if cls_res is None:
                warnings.warn(
                    "icon_cls_enabled=True ですが ONNX セッションが利用できないためテンプレート照合にフォールバックします",
                    RuntimeWarning,
                    stacklevel=2,
                )
            else:
                logits_batch, ic_meta = cls_res
                class_to_idx = ic_meta["class_to_idx"]
                eff_temp = (
                    float(icon_cls_temperature)
                    if icon_cls_temperature is not None
                    else float(ic_meta.get("temperature", 1.0))
                )
                w = 1.0 if icon_cls_mode_norm == "replace" else float(np.clip(icon_cls_weight, 0.0, 1.0))

                def _fuse_cell(s_tmpl_val: float, s_clip_val: float, p_val: float) -> float:
                    if icon_cls_mode_norm == "replace":
                        return float(p_val)
                    raw_f = (1.0 - w) * s_clip_val + w * p_val
                    if icon_cls_min_tmpl is not None and s_tmpl_val < float(icon_cls_min_tmpl):
                        return min(s_tmpl_val, raw_f)
                    if icon_cls_min_prob is not None and p_val < float(icon_cls_min_prob):
                        return min(s_tmpl_val, raw_f)
                    return raw_f

                for bi, i in enumerate(cls_idx):
                    row = logits_batch[bi]
                    p_match_map = _IC.masked_softmax(row, class_to_idx, ags, temperature=eff_temp)
                    if p_match_map is None:
                        continue
                    f = cands[i]
                    if f["color"] in ("warm", "cool") and not soft_rim_color:
                        p_team_map = _IC.masked_softmax(row, class_to_idx, team_agents(f), temperature=eff_temp)
                        if p_team_map is None:
                            continue
                    else:
                        p_team_map = p_match_map

                    for j, (t, a) in enumerate(slots):
                        s_t = float(S_tmpl[i, j])
                        s_t_clip = float(np.clip(s_t, 0.0, 1.0))
                        pm = float(p_match_map[a])
                        pt = float(p_team_map.get(a, pm))
                        cls_prob_match[i, j] = pm
                        cls_prob_slot[i, j] = pt
                        S_unid[i, j] = _fuse_cell(s_t, s_t_clip, pm)
                        fused_t = _fuse_cell(s_t, s_t_clip, pt)
                        S_fused_rescue[i, j] = fused_t
                        if icon_cls_mode_norm in ("fusion", "replace"):
                            S[i, j] = fused_t
                    cls_used[i] = True

    S_raw = S.copy()
    slot_index = {(t, a): j for j, (t, a) in enumerate(slots)}
    ag_to_idx = {a: k for k, a in enumerate(ags)}
    boosted = np.zeros(S.shape, bool)
    prior = [e for e in (prior or []) if e.get("agent") and e.get("team") in (1, 2)]
    run_mult: dict[str, float] = {}
    if prior_speed_scale:
        from .track import RUN as _TRACK_RUN
        run_mult = _TRACK_RUN
    if prior and len(cands):
        # 前後のフレームで近くに確かに見つかった (チーム, エージェント) の点を底上げする
        for j, (t, a) in enumerate(slots):
            ps = [e for e in prior if e["team"] == t and e["agent"] == a]
            if not ps:
                continue
            mv_lim = prior_move * run_mult.get(a, 1.0) if prior_speed_scale else prior_move
            for i, f in enumerate(cands):
                if any(math.hypot(f["x"] - e["x"], f["y"] - e["y"]) <= mv_lim for e in ps):
                    S[i, j] += prior_bonus
                    boosted[i, j] = True

    def _score_for(i: int, a: str, t: int | None = None, *, rescue: bool = False) -> float:
        if icon_cls_enabled and cls_used[i]:
            if rescue and icon_cls_mode_norm == "rescue_only":
                src = S_fused_rescue
            elif icon_cls_mode_norm in ("fusion", "replace"):
                src = S_raw
            else:
                src = None
            if src is not None:
                if t is not None and (t, a) in slot_index:
                    return float(src[i, slot_index[(t, a)]])
                if cands[i]["color"] in ("warm", "cool") and not soft_rim_color:
                    t_c = color_team.get(cands[i]["color"])
                    if t_c is not None and (t_c, a) in slot_index:
                        return float(src[i, slot_index[(t_c, a)]])
                for (st, sa), j in slot_index.items():
                    if sa == a:
                        return float(S_unid[i, j] if not rescue else src[i, j])
        return float(face_tmpl[i, ag_to_idx[a]])

    def best(i):
        """候補 i でいちばん似ているエージェントと、その点・2 番目の点。"""
        pool = [a for a in team_agents(cands[i]) if a in ag_to_idx]
        if not pool:
            return None, -1.0, -1.0
        a_best = max(pool, key=lambda a: _score_for(i, a))
        best_sc = _score_for(i, a_best)
        others = [_score_for(i, a) for a in pool if a != a_best]
        return a_best, float(best_sc), float(max(others) if others else -1.0)

    def is_soft_yolo(i, t=None) -> bool:
        if not (soft_rim_color and cands[i].get("cand_source") == "yolo"):
            return False
        if t is None:
            return True
        return cands[i]["color"] != "yellow" and team_color.get(t) != cands[i]["color"]

    def second_for(i, a, t, exclude=None, *, rescue: bool = False) -> float:
        """候補 i で、a 以外の照合先の顔の点の最大。exclude の (チーム, エージェント) は数に入れない。"""
        excl = exclude or set()
        vals = []
        allow_all = is_soft_yolo(i, t)
        pool = ags if allow_all else team_agents(cands[i])
        for a2 in pool:
            if a2 == a or a2 not in ag_to_idx:
                continue
            if allow_all:
                if (t, a2) in excl or (color_team.get(cands[i]["color"]), a2) in excl:
                    continue
                t_lookup = t if (t, a2) in slot_index else color_team.get(cands[i]["color"])
            elif cands[i]["color"] == "yellow":
                if (t, a2) in excl:
                    continue
                t_lookup = t
            elif (color_team.get(cands[i]["color"]), a2) in excl:
                continue
            else:
                t_lookup = color_team.get(cands[i]["color"])
            vals.append(_score_for(i, a2, t_lookup, rescue=rescue))
        return float(max(vals, default=-1.0))

    def faces_of(i) -> dict:
        """候補 i を照合してよいエージェント全員の点（debug 用。チーム色の縁ならそのチーム、黄色なら全員）。"""
        return {a: _score_for(i, a) for a in team_agents(cands[i]) if a in ag_to_idx}

    def second_agent_of(i, allow_all: bool = False):
        """候補 i で 2 番目に似ているエージェント名（いなければ None。debug 用）。"""
        pool = ags if allow_all else team_agents(cands[i])
        pool = [a for a in pool if a in ag_to_idx]
        if len(pool) < 2:
            return None
        pool.sort(key=lambda a: _score_for(i, a), reverse=True)
        return pool[1]

    # c. 重なりの印：ほかの候補（色は問わない）の中心が 1.0D 以内
    crowded = [False] * len(cands)
    for i in range(len(cands)):
        xi, yi = cands[i]["px"]
        if yolo_crowded_only and cands[i].get("cand_source") == "yolo":
            crowded[i] = any(
                k != i
                and (cands[k].get("cand_source") == "yolo"
                     or (not cands[k].get("near_ability") and float(cands[k].get("ring") or 0.0) >= 0.45))
                and math.hypot(cands[k]["px"][0] - xi, cands[k]["px"][1] - yi) <= D
                for k in range(len(cands))
            )
        else:
            crowded[i] = any(k != i and not cands[k].get("near_ability")
                             and math.hypot(cands[k]["px"][0] - xi, cands[k]["px"][1] - yi) <= D
                             for k in range(len(cands)))

    # 段階 2：tpl_fill（アイコンそのものが縁の色をどれだけ含むか）。filled_rescue が切なら計算しない
    tpl_fill = None
    if filled_rescue is not None:
        tpl_fill = {a: {c: _filled_ratio(icons[a], 32, 32, c, 64.0) for c in ("warm", "cool")}
                    for a in ags}

    def filled_rescue_ok(i, f) -> bool:
        """塗りつぶしの丸でも、いちばん似るエージェントの顔そのものがその色を多く含むなら救う（元のテンプレートスコア参照）。"""
        if tpl_fill is None:
            return False
        cand_agents = [a for a in team_agents(f) if a in ag_to_idx]
        if not cand_agents:
            return False
        a_star = max(cand_agents, key=lambda a: face_tmpl[i, ag_to_idx[a]])
        return (tpl_fill[a_star].get(f["color"], 0.0) >= tpl_fill_min
                and float(face_tmpl[i, ag_to_idx[a_star]]) >= filled_rescue)

    # 段階 3B：似ている 2 人のアイコン同士の似ている度合い（大きさ D、円の内側 0.42。同じ大きさなので 1×1）
    sim: dict = {}
    if margin_pair:
        dd = max(6, int(round(D)))
        mk = _circle_mask(dd, 0.42)
        small = {a: cv2.resize(icons[a], (dd, dd), interpolation=cv2.INTER_AREA) for a in ags}
        for ii in range(len(ags)):
            for jj in range(ii + 1, len(ags)):
                a1, a2 = ags[ii], ags[jj]
                r = cv2.matchTemplate(small[a1], small[a2], cv2.TM_CCOEFF_NORMED, mask=mk)
                r = np.nan_to_num(r, nan=-1.0, posinf=-1.0, neginf=-1.0)
                sim[(a1, a2)] = sim[(a2, a1)] = float(r.max())

    def margin_limit(i, a, score: float | None = None, t: int | None = None) -> float:
        """その組に必要な差。crowded は今までどおり、margin_pair なら似ている 2 人ほど小さく。"""
        if crowded[i]:
            lim = crowded_margin
        elif not margin_pair:
            lim = margin
        else:
            sec_ag = second_agent_of(i, allow_all=is_soft_yolo(i, t))
            s = sim.get((a, sec_ag)) if sec_ag is not None else None
            if s is None:
                lim = margin
            else:
                lim = margin * float(np.clip((1.0 - s) / 0.6, 0.5, 1.0))
        if (yolo_hi_margin_conf is not None and not crowded[i]
                and cands[i].get("cand_source") == "yolo"
                and float(cands[i].get("yolo_conf") or 0.0) >= float(yolo_hi_margin_conf)
                and score is not None and float(score) >= float(yolo_hi_score)):
            lim = min(lim, float(yolo_hi_margin))
        return lim

    # a. 塗りつぶしの丸 / b. 顔の中身が無い場所 を、割り当ての前に捨てる
    reasons: dict[int, str] = {}
    rescued: dict[int, str] = {}
    ok_rows = list(range(len(cands)))
    if strict:
        ok_rows = []
        for i, f in enumerate(cands):
            if yolo_trust_cand and f.get("cand_source") == "yolo":
                ok_rows.append(i)
                continue
            x, y = f["px"]
            if f["color"] != "yellow" and _filled_ratio(img, x, y, f["color"], D) >= 0.5:
                if filled_rescue_ok(i, f):
                    ok_rows.append(i)
                    rescued[i] = "filled"
                else:
                    reasons[i] = "filled"
            elif _face_std(img, x, y, D) < min_face_std:
                reasons[i] = "flat"
            else:
                ok_rows.append(i)

    total = S + 0.2 * np.array([f["ring"] for f in cands])[:, None]
    for i, f in enumerate(cands):
        for j, (t, _) in enumerate(slots):
            tm_mask = team_masks.get(t) if team_masks else None
            if tm_mask is not None and tm_mask.shape[:2] == (H, W):
                if not _on_floor(tm_mask, f["px"][0], f["px"][1], W, H, tol=1):
                    total[i, j] = -99.0
                    continue
            tc = team_color.get(t)
            if f["color"] == "yellow" or tc is None:
                continue
            if f["color"] == tc:
                total[i, j] += 0.1
            elif soft_rim_color and f.get("cand_source") == "yolo":
                rs = f.get("rim_scores") or {}
                own_r = float(rs.get(tc, 0.0))
                opp_r = float(rs.get(f["color"], 0.0))
                rim_margin = max(0.0, opp_r - own_r)
                rim_strength = float(np.clip(rim_margin / 0.20, 0.2, 1.5))
                if crowded[i]:
                    rim_strength *= 0.5
                total[i, j] -= float(soft_rim_penalty) * rim_strength
            else:
                total[i, j] -= 9.0     # 縁の色が相手チーム → 割り当てない
    sub = total[ok_rows] if ok_rows else np.zeros((0, len(slots)))
    pairs = []
    for li, j in _assign(sub):
        i = ok_rows[li]
        if total[i, j] > -1.0 and S[i, j] >= thr:
            pairs.append((i, j))
    pairs.sort(key=lambda ij: -S[ij[0], ij[1]])

    def det(i, j, t, a, sec, **extra) -> dict:
        f = cands[i]
        raw_sc = float(
            S_fused_rescue[i, j]
            if (icon_cls_enabled and cls_used[i] and icon_cls_mode_norm == "rescue_only"
                and extra.get("tier") == "yolo_rescue")
            else S_raw[i, j]
        )
        cur_sc = float(
            S_fused_rescue[i, j]
            if (icon_cls_enabled and cls_used[i] and icon_cls_mode_norm == "rescue_only"
                and extra.get("tier") == "yolo_rescue")
            else S[i, j]
        )
        e = {"agent": a, "team": t, "x": f["x"], "y": f["y"], "score": round(raw_sc, 2),
             "ring": f["ring"], "guess": a, "color": team_color.get(t, f["color"]),
             "rim": f["color"],              # 元の縁の色（warm / cool / yellow）。color はチーム色で上書きされる
             "overlap": bool(crowded[i]), "margin": round(cur_sc - sec, 2)}
        if icon_cls_enabled and cls_used[i]:
            e["tmpl_score"] = round(float(S_tmpl[i, j]), 3)
            e["cls_prob"] = round(float(cls_prob_slot[i, j]), 3)
        if i in rescued:
            e["rescued"] = rescued[i]
        if boosted[i, j]:
            e["prior"] = True
        e.update(extra)
        return e

    out, used, decided = [], {1: 0, 2: 0}, set()
    kept: set = set()                 # 残した (チーム, エージェント)
    margin_hold: list = []            # 1 周目で margin により保留した組

    def _guard_cell(i: int, j: int) -> float:
        """bg_ok / over_cap 用の元テンプレートスコア（prior ボーナス加算分は維持し、融合差分のみ除く）。"""
        if not (icon_cls_enabled and cls_used[i]):
            return float(S[i, j])
        return float(S_tmpl[i, j]) + (float(S[i, j]) - float(S_raw[i, j]))

    def bg_ok(i, j) -> bool:
        """段階 5：bg_mode="flag" で、動かない模様と重なる（bg >= 0.15）候補の確かめ（元のテンプレートスコア参照）。"""
        if bg_mode != "flag" or cands[i].get("bg", 0.0) < 0.15:
            return True
        x, y = cands[i]["px"]
        return _guard_cell(i, j) >= thr + 0.04 and _face_std(img, x, y, D) >= gray_face_std

    def over_cap(i, j) -> bool:
        """生存人数の上限を超えたが、cap_over 以上の点なら残してよい（元のテンプレートスコア参照）。"""
        return cap_over is not None and _guard_cell(i, j) >= cap_over and used[slots[j][0]] < 5

    # 1 周目：点の高い順に確かめる
    for i, j in pairs:
        t, a = slots[j]
        extra = {}
        if used[t] >= caps[t]:              # 生存人数の上限で落ちる
            if not over_cap(i, j):
                reasons[i] = "cap"
                continue
            extra["over_cap"] = True
        if not bg_ok(i, j):
            reasons[i] = "bg"
            continue
        sec = second_for(i, a, t)
        # d. 差の確かめ（そのチームに照合できるエージェントが 1 人だけなら飛ばす）
        if strict and (len(team_agents(cands[i])) > 1 or is_soft_yolo(i, t)) and float(S[i, j]) - sec < margin_limit(i, a, float(S[i, j]), t=t):
            reasons[i] = "margin"
            if margin_exclusive:
                margin_hold.append((i, j))
            continue
        used[t] += 1
        out.append(det(i, j, t, a, sec, **extra))
        kept.add((t, a))
        decided.add(i)

    # 2 周目（margin_exclusive）：1 周目で残した（チーム, エージェント）を 2 番目の相手から外してやり直す
    for i, j in margin_hold:
        if i in decided:
            continue
        t, a = slots[j]
        extra = {"margin_pass": 2}
        if used[t] >= caps[t]:
            if not over_cap(i, j):
                reasons[i] = "cap"
                continue
            extra["over_cap"] = True
        if not bg_ok(i, j):
            reasons[i] = "bg"
            continue
        if mpass2_reject_worse and not boosted[i, j]:
            sec_all = second_for(i, a, t)
            if float(S[i, j]) < sec_all:
                reasons[i] = "margin"
                continue
        sec = second_for(i, a, t, exclude=kept)
        if sec <= -0.99 and mpass2_min_score is not None and not boosted[i, j] and float(S[i, j]) < float(mpass2_min_score):
            reasons[i] = "margin"
            continue
        if strict and (len(team_agents(cands[i])) > 1 or is_soft_yolo(i, t)) and float(S[i, j]) - sec < margin_limit(i, a, float(S[i, j]), t=t):
            reasons[i] = "margin"
            continue
        used[t] += 1
        out.append(det(i, j, t, a, sec, **extra))
        kept.add((t, a))
        decided.add(i)

    # 段階 4：灰色帯（thr 未満でも、crowded でなく縁がチーム色で、差・中身・輪の反応が十分なら残す）
    if gray_floor is not None:
        band = []
        for i in ok_rows:
            if i in decided:
                continue
            f = cands[i]
            if f["color"] == "yellow" or f.get("bg", 0.0) >= 0.15:
                continue
            for j, (t, a) in enumerate(slots):
                if f["color"] != team_color.get(t) or (t, a) in kept:
                    continue
                if gray_floor <= float(S[i, j]) < thr:
                    band.append((float(S[i, j]), i, j))
        band.sort(key=lambda x: -x[0])
        for _sc, i, j in band:
            if i in decided:
                continue
            t, a = slots[j]
            if (t, a) in kept or used[t] >= caps[t] or (crowded[i] and not gray_crowded):
                continue
            f = cands[i]
            x, y = f["px"]
            sec = second_for(i, a, t)
            if (float(S[i, j]) - sec < gray_margin or _face_std(img, x, y, D) < gray_face_std
                    or f["ring"] < gray_ring):
                continue
            used[t] += 1
            out.append(det(i, j, t, a, sec, tier="gray"))
            kept.add((t, a))
            decided.add(i)

    # 段階 4b：高信頼 YOLO 候補救済（yolo_rescue_conf 指定時）
    if yolo_rescue_conf is not None:
        use_rescue_cls = bool(icon_cls_enabled and icon_cls_mode_norm == "rescue_only")
        S_rescue_src = S_fused_rescue if use_rescue_cls else S
        y_band = []
        for i in ok_rows:
            if i in decided:
                continue
            f = cands[i]
            if f.get("cand_source") != "yolo" or float(f.get("yolo_conf") or 0.0) < float(yolo_rescue_conf):
                continue
            if f.get("bg", 0.0) >= 0.15:
                continue
            for j, (t, a) in enumerate(slots):
                if (t, a) in kept or total[i, j] <= -1.0:
                    continue
                if f["color"] != "yellow" and f["color"] != team_color.get(t):
                    continue
                if float(S_rescue_src[i, j]) >= float(yolo_rescue_thr):
                    y_band.append((float(S_rescue_src[i, j]), i, j))
        y_band.sort(key=lambda x: -x[0])
        for _sc, i, j in y_band:
            if i in decided:
                continue
            t, a = slots[j]
            if (t, a) in kept or used[t] >= caps[t]:
                continue
            f = cands[i]
            x, y = f["px"]
            if _face_std(img, x, y, D) < float(yolo_rescue_std):
                continue
            sec = second_for(i, a, t, exclude=kept, rescue=use_rescue_cls)
            if strict and len(team_agents(f)) > 1 and float(S_rescue_src[i, j]) - sec < float(yolo_rescue_margin):
                continue
            used[t] += 1
            out.append(det(i, j, t, a, sec, tier="yolo_rescue"))
            kept.add((t, a))
            decided.add(i)

    # 段階 5：輪の候補が出ない枠を、顔のテンプレートでフレーム全体から探して足す
    if use_face_search:
        d = max(6, int(round(D)))
        fmask = _circle_mask(d, 0.42)
        mr = (cv2.resize(mask.astype(np.uint8), (W, H), interpolation=cv2.INTER_NEAREST)
              if mask is not None and mask.shape[:2] == img.shape[:2] else None)
        resp_of: dict = {}            # エージェントごとに 1 回だけ（両チームに同じエージェントがいるとき使い回す）

        def face_resp(a):
            if a not in resp_of:
                tpl = cv2.resize(icons[a], (d, d), interpolation=cv2.INTER_AREA)
                r = cv2.matchTemplate(img, tpl, cv2.TM_CCOEFF_NORMED, mask=fmask)
                r = np.nan_to_num(r, nan=-1.0, posinf=-1.0, neginf=-1.0)
                if mr is not None:
                    half = d // 2
                    sub = mr[half:half + r.shape[0], half:half + r.shape[1]]
                    r = np.where(sub > 0, r, -1.0) if sub.shape == r.shape else None
                resp_of[a] = r
            return resp_of[a]

        for t, a in slots:
            if (t, a) in kept or used[t] >= caps[t]:
                continue
            color = team_color.get(t)
            if color not in FACE_RING:
                continue
            resp = face_resp(a)
            if resp is None:
                continue
            _, mv, _, (bx, by) = cv2.minMaxLoc(resp)
            if mv <= -1.0:
                continue
            cx, cy = bx + d // 2, by + d // 2
            px = (cx, cy)
            point = fscore(px, a)
            if point < thr + fs_point or _face_std(img, cx, cy, D) < gray_face_std:
                continue
            if _ring_frac(img, cx, cy, D, FACE_RING[color]) < 0.15:
                continue
            if any(math.hypot(e["x"] * W - cx, e["y"] * H - cy) < 0.6 * D for e in out):
                continue
            others = [a2 for a2 in dict.fromkeys(teams.get(t) or []) if a2 in icons and a2 != a]
            sec = max((fscore(px, a2) for a2 in others), default=-1.0)
            if others and point - sec < margin + fs_margin:
                continue
            used[t] += 1
            out.append({"agent": a, "team": t, "x": px[0] / W, "y": px[1] / H, "score": round(point, 2),
                        "ring": 0.0, "guess": a, "color": color, "rim": color, "overlap": False,
                        "margin": round(point - sec, 2), "source": "face"})
            kept.add((t, a))

    # 段階 6（prior_search）：前後のフレームにいたのに見つからないエージェントを、前の位置の周りだけ探す
    if prior and prior_search:
        d = max(6, int(round(D)))
        fmask = _circle_mask(d, 0.42)
        for t, a in slots:
            if (t, a) in kept or used[t] >= caps[t]:
                continue
            color = team_color.get(t)
            ps = [e for e in prior if e["team"] == t and e["agent"] == a]
            if color not in FACE_RING or not ps:
                continue
            tpl = cv2.resize(icons[a], (d, d), interpolation=cv2.INTER_AREA)
            others = [a2 for a2 in dict.fromkeys(teams.get(t) or []) if a2 in icons and a2 != a]
            mv_lim = prior_move * run_mult.get(a, 1.0) if prior_speed_scale else prior_move
            best_hit = None
            for e in ps:
                ex, ey = e["x"] * W, e["y"] * H
                x0, x1 = max(0, int(ex - mv_lim * W) - d // 2), min(W, int(ex + mv_lim * W) + d // 2 + 1)
                y0, y1 = max(0, int(ey - mv_lim * H) - d // 2), min(H, int(ey + mv_lim * H) + d // 2 + 1)
                if x1 - x0 <= d or y1 - y0 <= d:
                    continue
                r = cv2.matchTemplate(img[y0:y1, x0:x1], tpl, cv2.TM_CCOEFF_NORMED, mask=fmask)
                r = np.nan_to_num(r, nan=-1.0, posinf=-1.0, neginf=-1.0)
                _, mv, _, (bx, by) = cv2.minMaxLoc(r)
                cx, cy = x0 + bx + d // 2, y0 + by + d // 2
                if math.hypot(cx / W - e["x"], cy / H - e["y"]) > mv_lim:
                    continue
                if best_hit is None or mv > best_hit[0]:
                    best_hit = (mv, cx, cy)
            if best_hit is None:
                continue
            _, cx, cy = best_hit
            if not _on_floor(mask, cx, cy, W, H):
                continue
            point = fscore((cx, cy), a)
            if point < thr - prior_relax or _face_std(img, cx, cy, D) < gray_face_std:
                continue
            if _ring_frac(img, cx, cy, D, FACE_RING[color]) < 0.15:
                continue
            if any(math.hypot(o["x"] * W - cx, o["y"] * H - cy) < float(prior_min_sep) * D for o in out):
                continue
            sec = max((fscore((cx, cy), a2) for a2 in others), default=-1.0)
            req_m = (margin + fs_margin) if prior_fs_margin is None else float(prior_fs_margin)
            if others and point - sec < req_m:
                continue
            used[t] += 1
            out.append({"agent": a, "team": t, "x": cx / W, "y": cy / H, "score": round(point, 2),
                        "ring": 0.0, "guess": a, "color": color, "rim": color, "overlap": False,
                        "margin": round(point - sec, 2), "source": "prior"})
            kept.add((t, a))

    if background is not None and static_diff is not None and out:
        out, static_lost = filter_static(
            img, background, out, icons, D,
            face_inner=face_inner, gray_w=gray_w, off=off,
            static_diff=static_diff, static_max_score=static_max_score,
            elapsed=elapsed, spawn_window=spawn_window, spawns=spawns, spawn_radius=spawn_radius,
        )
        if debug is not None:
            for e in static_lost:
                debug.append({"x": round(e["x"], 4), "y": round(e["y"], 4), "color": e.get("rim"),
                              "agent": e["agent"], "score": e["score"], "second": None, "second_agent": None,
                              "faces": {}, "ring": e.get("ring", 0.0), "reason": "static"})

    if neg_icons and neg_diff is not None and out:
        use_neg = neg_icons
        if neg_roster_gate:
            roster = {str(a).lower() for t in (1, 2) for a in (teams.get(t) or [])}
            if "yoru" not in roster:
                use_neg = {k: v for k, v in neg_icons.items() if not k.lower().startswith("yoru_")}
        if use_neg:
            out, neg_lost = filter_neg(img, out, use_neg, D, face_inner=face_inner, gray_w=gray_w, neg_diff=neg_diff)
            if debug is not None:
                for e in neg_lost:
                    debug.append({"x": round(e["x"], 4), "y": round(e["y"], 4), "color": e.get("rim"),
                                  "agent": e["agent"], "score": e["score"], "second": None, "second_agent": None,
                                  "faces": {}, "ring": e.get("ring", 0.0), "reason": "neg"})

    if yolo_abilities and out:
        ab_px = float(yolo_ability_dist) * D
        ag_px = 0.70 * D
        kept_ab, lost_ab = [], []
        for e in out:
            ex, ey = float(e["x"]) * W, float(e["y"]) * H
            has_ag = any(math.hypot(yc["px"][0] - ex, yc["px"][1] - ey) <= ag_px for yc in yolo_cands_ref)
            has_ab = any(math.hypot(ab["px"][0] - ex, ab["px"][1] - ey) <= ab_px for ab in yolo_abilities)
            if has_ab and not has_ag and _guard_score(e) < float(yolo_ability_max_score):
                lost_ab.append(e)
            else:
                kept_ab.append(e)
        out = kept_ab
        if debug is not None:
            for e in lost_ab:
                debug.append({"x": round(e["x"], 4), "y": round(e["y"], 4), "color": e.get("rim"),
                              "agent": e["agent"], "score": e["score"], "second": None, "second_agent": None,
                              "faces": {}, "ring": e.get("ring", 0.0), "reason": "yolo_ability"})

    if spike_guard and out:
        kept_sp, lost_sp = [], []
        for e in out:
            px_x = min(W - 1, max(0, int(round(float(e["x"]) * W))))
            px_y = min(H - 1, max(0, int(round(float(e["y"]) * H))))
            if _is_spike_icon(img, px_x, px_y, D):
                lost_sp.append(e)
            else:
                kept_sp.append(e)
        out = kept_sp
        if debug is not None:
            for e in lost_sp:
                debug.append({"x": round(e["x"], 4), "y": round(e["y"], 4), "color": e.get("rim"),
                              "agent": e["agent"], "score": e["score"], "second": None, "second_agent": None,
                              "faces": {}, "ring": e.get("ring", 0.0), "reason": "spike"})

    if exclusive_dist is not None:
        out, lost = exclusive(out, exclusive_dist)
        if debug is not None:
            for e in lost:
                debug.append({"x": round(e["x"], 4), "y": round(e["y"], 4), "color": e.get("rim"),
                              "agent": e["agent"], "score": e["score"], "second": None, "second_agent": None,
                              "faces": {}, "ring": e.get("ring", 0.0), "reason": "exclusive"})

    if keep_unidentified and yolo_enabled and cands:
        non_yolo_kept_px = [
            cands[k]["px"] for k in decided if cands[k].get("cand_source") != "yolo"
        ]
        for i, f in enumerate(cands):
            if i in decided:
                continue
            if f.get("cand_source") != "yolo" or float(f.get("yolo_conf") or 0.0) < float(yolo_unid_conf):
                continue
            fx, fy = f["px"]
            y_conf = float(f.get("yolo_conf") or 0.0)
            if any(math.hypot(float(e["x"]) * W - fx, float(e["y"]) * H - fy) <= _UNID_SAME_DET_D * D for e in out):
                continue
            if any(math.hypot(float(e["x"]) * W - fx, float(e["y"]) * H - fy) <= _UNID_CONFIRMED_DUP_D * D
                   for e in out if e.get("source") in ("face", "prior")):
                continue
            if any(math.hypot(nx - fx, ny - fy) <= _UNID_CONFIRMED_DUP_D * D for nx, ny in non_yolo_kept_px):
                continue
            if spike_guard and _is_spike_icon(img, fx, fy, D):
                continue
            if yolo_abilities and any(
                math.hypot(ab["px"][0] - fx, ab["px"][1] - fy) <= _UNID_ABILITY_GUARD_D * D and float(ab.get("conf") or 0.0) > y_conf
                for ab in yolo_abilities
            ):
                continue
            if team_masks:
                valid_tm = [tm_m for tm_m in team_masks.values() if tm_m is not None and tm_m.shape[:2] == (H, W)]
                if valid_tm and not any(_on_floor(tm_m, fx, fy, W, H, tol=1) for tm_m in valid_tm):
                    continue
            face_candidates = []
            for j, (t, a) in enumerate(slots):
                fc_entry = {"team": int(t), "agent": a, "score": round(float(S_unid[i, j]), 3)}
                if icon_cls_enabled and cls_used[i]:
                    fc_entry["tmpl_score"] = round(float(S_tmpl[i, j]), 3)
                    fc_entry["cls_prob"] = round(float(cls_prob_match[i, j]), 3)
                face_candidates.append(fc_entry)
            face_candidates.sort(key=lambda item: -item["score"])
            best_ag, best_sc, sec_sc = best(i)
            inferred_team = (
                color_team.get(f["color"])
                if f["color"] in ("warm", "cool") and f.get("rim_team_ok", True)
                else None
            )
            out.append({
                "agent": None,
                "id": None,
                "team": inferred_team,
                "x": f["x"],
                "y": f["y"],
                "score": round(float(best_sc), 2) if best_sc > -1.0 else 0.0,
                "ring": f["ring"],
                "guess": best_ag,
                "color": f["color"],
                "rim": f["color"],
                "rim_scores": dict(f.get("rim_scores") or {}),
                "overlap": bool(crowded[i]),
                "margin": round(float(best_sc - sec_sc), 2) if best_sc > -1.0 and sec_sc > -1.0 else 0.0,
                "cand_source": "yolo",
                "yolo_conf": round(y_conf, 3),
                "tier": "unidentified",
                "reason": reasons.get(i, "thr"),
                "face_candidates": face_candidates,
            })

    if debug is not None:
        for i, f in enumerate(cands):
            if i in decided:
                continue
            ag, sc, sec = best(i)
            debug.append({"x": round(f["x"], 4), "y": round(f["y"], 4), "color": f["color"],
                          "agent": ag, "score": round(sc, 2), "second": round(sec, 2),
                          "second_agent": second_agent_of(i), "faces": faces_of(i),
                          "ring": f["ring"], "reason": reasons.get(i, "thr")})
    return out


def load_neg_icons(dir_path: Path | str | None = None) -> dict[str, np.ndarray]:
    """設置物・アビリティ等の負テンプレート（vreplay/neg_icons/*.png）を読み込む。"""
    d = Path(dir_path) if dir_path is not None else Path(__file__).resolve().parent / "neg_icons"
    if not d.is_dir():
        return {}
    out: dict[str, np.ndarray] = {}
    for p in sorted(d.glob("*.png")):
        im = cv2.imdecode(np.fromfile(str(p), np.uint8), cv2.IMREAD_COLOR)
        if im is not None and im.size:
            out[p.stem] = im
    return out


def filter_neg(img: np.ndarray, found: list[dict], neg_icons: dict[str, np.ndarray], D: float,
               face_inner: float = 0.38, gray_w: float = 0.0, neg_diff: float = 0.15) -> tuple[list[dict], list[dict]]:
    """負テンプレート（設置物アイコン等）に顔の score + neg_diff 以上似ている検出を設置物として落とす。"""
    if not neg_icons or not found:
        return found, []
    H, W = img.shape[:2]
    kept, lost = [], []
    for e in found:
        px = (int(round(float(e["x"]) * W)), int(round(float(e["y"]) * H)))
        best_neg = max(_face_score(img, px, tpl, D, inner=face_inner, gray_w=gray_w) for tpl in neg_icons.values())
        if best_neg >= _guard_score(e) + neg_diff:
            lost.append(e)
        else:
            kept.append(e)
    return kept, lost


def filter_static(
    img: np.ndarray,
    background: np.ndarray | None,
    found: list[dict],
    icons: dict[str, np.ndarray],
    D: float,
    *,
    face_inner: float = 0.38,
    gray_w: float = 0.0,
    off: dict[str, float] | None = None,
    static_diff: float | None = 0.04,
    static_max_score: float = 0.66,
    elapsed: float | None = None,
    spawn_window: float = 8.0,
    spawns: dict[str, tuple[float, float]] | None = None,
    spawn_radius: float = 0.12,
) -> tuple[list[dict], list[dict]]:
    """背景画像と同一位置で同程度の顔スコアを示す静止模様（マップ構造の誤検出）を除外する。"""
    if background is None or static_diff is None or not found or background.shape[:2] != img.shape[:2]:
        return found, []
    H, W = img.shape[:2]
    in_window = elapsed is not None and float(elapsed) <= float(spawn_window)
    kept, lost = [], []
    for e in found:
        score = _guard_score(e)
        if not (score < static_max_score or e.get("source") in ("face", "prior")):
            kept.append(e)
            continue
        if spawns:
            if in_window and any(
                math.hypot(float(e["x"]) - sx, float(e["y"]) - sy) <= spawn_radius
                for sx, sy in spawns.values()
            ):
                kept.append(e)
                continue
        elif not spawns and in_window:
            kept.append(e)
            continue
        a = e.get("agent")
        if a in icons:
            px = (int(round(float(e["x"]) * W)), int(round(float(e["y"]) * H)))
            bs = _face_score(background, px, icons[a], D, inner=face_inner, gray_w=gray_w) + float((off or {}).get(a, 0.0))
            if bs >= score - float(static_diff):
                lost.append({**e, "bg_score": round(bs, 3)})
                continue
        kept.append(e)
    return kept, lost


def exclusive(found: list[dict], dist: float = 0.06) -> tuple[list[dict], list[dict]]:
    """1 つのアイコンを両チームに割り当てた検出（同じエージェント・別チーム・中心の距離 ≤ dist）を 1 つにする。
    点の高い方を残し、同点なら先に確定した方（found の前の方）を残す。別エージェント同士の近接は対象にしない
    （アイコンの重なりは実在するため）。距離は正規化座標の差のユークリッド距離。
    返り値 (残した検出（元の並び）, 捨てた検出)。found は変えない。"""
    order = sorted(range(len(found)), key=lambda k: (-float(found[k].get("score") or 0.0), k))
    keep: list[int] = []
    lost: list[int] = []
    for k in order:
        e = found[k]
        clash = e.get("agent") and any(
            found[m].get("agent") == e["agent"] and found[m].get("team") != e.get("team")
            and math.hypot(float(found[m]["x"]) - float(e["x"]), float(found[m]["y"]) - float(e["y"])) <= dist
            for m in keep)
        (lost if clash else keep).append(k)
    kept = set(keep)
    return [e for k, e in enumerate(found) if k in kept], [found[k] for k in sorted(lost)]


def drop_dead(found: list[dict], t: float, deaths: dict | None, grace: float | None = 1.0) -> list[dict]:
    """死んだ選手の検出を落とす。deaths: {(team, agent): 死んだ時刻}（t と同じ時刻の軸）。
    t ≥ 死んだ時刻 + grace の検出は、cap_over で残したものも含めて一切残さない。
    deaths が無いか grace が None（切）ならそのまま（死亡の情報が無い経路は今までどおり）。"""
    if not deaths or grace is None:
        return found
    out = []
    for e in found or []:
        dt = deaths.get((e.get("team"), e.get("agent")))
        if dt is not None and float(t) >= float(dt) + grace:
            continue
        out.append(e)
    return out


def priors_for(times: list[float], results: list[list[dict]], k: int, window: float = 2.5,
               strong: float = 0.66, overlap_margin: float | None = None) -> list[dict]:
    """k 番目のフレームの prior：同じラウンドの前後 window 秒のほかのフレームで、点が strong 以上の検出
    （灰色帯・prior で残したものは使わない。overlap は overlap_margin 指定時のみ
    overlap_margin <= margin <= 1.0 を満たす高信頼重なりに限り許可する）。
    times・results はラウンドを跨がないこと。"""
    out = []
    for k2, (t2, found) in enumerate(zip(times, results)):
        if k2 == k or abs(t2 - times[k]) > window:
            continue
        for e in found or []:
            if not (e.get("agent") and e.get("score", 0.0) >= strong
                    and e.get("tier") != "gray" and not e.get("prior") and e.get("source") != "prior"):
                continue
            if e.get("overlap"):
                mg = e.get("margin")
                if overlap_margin is None or mg is None or not (float(overlap_margin) <= float(mg) <= 1.0):
                    continue
            out.append({"team": e["team"], "agent": e["agent"], "x": e["x"], "y": e["y"],
                        "score": e["score"]})
    return out


def rematch_with_priors(times: list[float], results: list[list[dict]], rematch, window: float = 2.5,
                        strong: float = 0.66, overlap_margin: float | None = None) -> list[list[dict]]:
    """1 周目の結果（results、times と同じ並び・同じラウンド）から各フレームの prior を作り、prior があるフレームだけ
    rematch(k, prior) で照合し直す（match に prior を渡す関数）。prior が無いフレームは 1 周目のまま。"""
    out = []
    for k in range(len(results)):
        pr = priors_for(times, results, k, window=window, strong=strong, overlap_margin=overlap_margin)
        out.append(rematch(k, pr) if pr else results[k])
    return out


def consensus(frames: list[tuple[float, list[dict]]], max_move: float = 0.08, strong: float = 0.6,
              alive: dict[int, int] | None = None, cap_over: float | None = None) -> list[dict]:
    """節目の前後の何枚か（[(節目からの秒数の差, match の結果)]）から、エージェントごとの位置を 1 つに決める。
    1 枚だけだと、アイコンの重なり・スモーク・観戦画面の切り替えで見落としたり、スキルの印を誤って拾ったりする。
    ほかのフレームでも近く（max_move 以内）に見つかった検出か、顔がよく似た（strong 以上の）検出だけを残し、
    その中で節目にいちばん近い時刻のものを使う。重なり（overlap）の検出は顔がよく似ていても、ほかのフレームの
    近くの検出があるときだけ残す（1 枚だけの高得点は重なりの誤りであることが多い）。灰色帯（tier == "gray"）も
    同じ扱いにする（1 枚だけでは残さない）。
    cap_over を渡すと、生存人数を超えた分でも点が cap_over 以上なら残す（match の cap_over と同じ。HUD の読み違い対策）。"""
    by: dict = {}
    for k, (dt, found) in enumerate(sorted(frames, key=lambda x: abs(x[0]))):
        for e in found:
            if e.get("agent"):
                by.setdefault((e["team"], e["agent"]), []).append((k, abs(dt), e))
    out = []
    for key, dets in by.items():
        ok = []
        for k, dt, e in dets:
            sup = sum(1 for k2, _, e2 in dets if k2 != k and math.hypot(e["x"] - e2["x"], e["y"] - e2["y"]) <= max_move)
            if sup >= 1 or (e["score"] >= strong and not (e.get("overlap") or e.get("tier") == "gray")):
                ok.append((dt, -e["score"], e))
        if ok:
            ok.sort(key=lambda x: (x[0], x[1]))
            e = dict(ok[0][2])
            e["frames"] = len(dets)
            out.append(e)
    # 生存人数より多ければ、似ている度合いの低いものから外す
    res = []
    for t in (1, 2):
        mine = sorted((e for e in out if e["team"] == t), key=lambda e: -e["score"])
        cap = (alive or {}).get(t)
        if cap is None:
            res += mine
        else:
            res += mine[:cap] + [e for e in mine[cap:] if cap_over is not None and e["score"] >= cap_over][:5 - cap]
    return res


def contact_sheet(img: np.ndarray, found: list[dict], icons: dict[str, np.ndarray], path: Path,
                  icon_frac: float = 0.058) -> Path:
    """確認用：見つけた場所を切り抜いて、照合したアイコンと並べた画像。"""
    H, W = img.shape[:2]
    D = int(icon_frac * H * 1.3)
    tiles = []
    for f in found[:12]:
        x, y = int(f["x"] * W), int(f["y"] * H)
        c = img[max(0, y - D):y + D, max(0, x - D):x + D]
        if c.size == 0:
            continue
        c = cv2.resize(c, (64, 64))
        t = icons.get(f.get("agent") or f.get("guess"))
        t = t if t is not None else np.zeros((64, 64, 3), np.uint8)
        tile = np.hstack([c, t])
        tm_lbl = f.get("team") if f.get("team") is not None else "?"
        cv2.putText(tile, f"{(f.get('agent') or '?' + str(f.get('guess') or ''))[:7]} {f['score']:.2f} T{tm_lbl}", (2, 10), cv2.FONT_HERSHEY_SIMPLEX,
                    0.3, (255, 255, 255), 1, cv2.LINE_AA)
        tiles.append(tile)
    if not tiles:
        return path
    rows = [np.hstack(tiles[i:i + 4] + [np.zeros_like(tiles[0])] * (4 - len(tiles[i:i + 4])))
            for i in range(0, len(tiles), 4)]
    path.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(path), np.vstack(rows))
    return path

# ---- スモーク検出（ノートPC KD9D72P の opening-playbook / blind_test 用。2026-11-18 統合で追加）----
SMOKE_EXTRA = [((34, 35, 70), (74, 255, 255)), ((125, 35, 65), (162, 255, 255))]
RANGES["smoke_extra"] = SMOKE_EXTRA


def _quadrant_ring_ok(mask_bin: np.ndarray, x: int, y: int, r0: float, r1: float, min_quads: int = 3) -> bool:
    """(x, y) の周囲 [r0, r1] の円環を上下左右4象限に分け、min_quads 以上の象限に画素があるか。"""
    H, W = mask_bin.shape[:2]
    ir1 = int(math.ceil(r1))
    x0, x1 = max(0, x - ir1), min(W, x + ir1 + 1)
    y0, y1 = max(0, y - ir1), min(H, y + ir1 + 1)
    if x1 <= x0 or y1 <= y0:
        return False
    yy, xx = np.mgrid[y0:y1, x0:x1]
    dx, dy = xx - x, yy - y
    rr = np.hypot(dx, dy)
    ring = (rr >= r0) & (rr <= r1) & (mask_bin[y0:y1, x0:x1] > 0)
    if not ring.any():
        return False
    q1 = (dx >= 0) & (dy < 0) & ring
    q2 = (dx < 0) & (dy <= 0) & ring
    q3 = (dx <= 0) & (dy > 0) & ring
    q4 = (dx > 0) & (dy >= 0) & ring
    cnt = int(q1.sum() >= 2) + int(q2.sum() >= 2) + int(q3.sum() >= 2) + int(q4.sum() >= 2)
    return cnt >= min_quads


def detect_smokes(
    img: np.ndarray,
    icon_frac: float = 0.058,
    mask: np.ndarray | None = None,
    background: np.ndarray | None = None,
    found_agents: list[dict] | None = None,
    color_team: dict[str, int] | None = None,
) -> list[dict]:
    """ミニマップ 1 枚からスモーク・ドーム型アビリティ・壁型カーテンを検出する。

    検出対象:
      1. ドーム型スモーク (kind="smoke", subkind="dome"):
         Omen ダークカヴァー / Brimstone スカイスモーク / Clove ルーズ / Astra ネビュラ / Jett クラウドバースト 等。
         背景床（background または床中央値）より一定以上暗く、内部が一様で円形に近いドーム領域。
      2. リング型スモーク・オーブ (kind="smoke", subkind="ring"):
         Viper ポイズンオーブ / Harbor コーヴ / Cypher サイバーケージ / Sage スローオーブ 等。
         4象限連続の円環を持ち、内部にエージェントの顔テクスチャが無い円形スキル領域。
      3. 壁型スモーク・カーテン (kind="wall", subkind="curtain"):
         Viper トキシックカーテン / Harbor ハイタイド / Astra コズミックディバイド / Neon ファストレーン 等。
         床領域の内部を横切る細長いチーム色（warm/cool）の直線状セグメント。

    返り値:
      [{"kind": "smoke"|"wall", "subkind": str, "x": float, "y": float, "r": float,
        "color": str|None, "team": int|None, "conf": float, ...}]
    """
    if img is None or img.size == 0:
        return []
    H, W = img.shape[:2]
    D = max(8.0, float(icon_frac) * H)
    ct = color_team or {}
    agents_px = [(float(a["x"]) * W, float(a["y"]) * H) for a in (found_agents or []) if "x" in a and "y" in a]

    floor_bool = None
    if mask is not None and mask.shape[:2] == (H, W):
        floor_bool = mask.astype(bool)
        floor_inner = cv2.erode(floor_bool.astype(np.uint8), np.ones((5, 5), np.uint8)).astype(bool)
    else:
        floor_bool = np.ones((H, W), bool)
        floor_inner = np.ones((H, W), bool)
        floor_inner[:4, :] = floor_inner[-4:, :] = floor_inner[:, :4] = floor_inner[:, -4:] = False

    if not floor_bool.any():
        return []

    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    bg_gray = (
        cv2.cvtColor(background, cv2.COLOR_BGR2GRAY)
        if (background is not None and background.shape[:2] == (H, W))
        else None
    )
    floor_med = float(np.median(gray[floor_bool])) if floor_bool.any() else 120.0

    results: list[dict] = []

    def _near_agent(px: float, py: float, min_d: float = 0.52) -> bool:
        return any(math.hypot(px - ax, py - ay) < min_d * D for ax, ay in agents_px)

    def _near_existing(px: float, py: float, min_d: float = 0.65) -> bool:
        return any(math.hypot(px - e["x"] * W, py - e["y"] * H) < min_d * D for e in results)

    # 1) 暗い円形ドーム型スモーク (Omen / Brimstone / Clove / Astra 等)
    if bg_gray is not None:
        drop = bg_gray.astype(np.float32) - gray.astype(np.float32)
    else:
        drop = floor_med - gray.astype(np.float32)

    dark_dome = (
        floor_inner
        & (drop >= 14.0)
        & (gray >= 42)
        & (gray <= min(108, int(floor_med - 12)))
        & (hsv[..., 1] <= 95)
    ).astype(np.uint8) * 255
    k_open = max(3, int(round(0.18 * D))) | 1
    dark_dome = cv2.morphologyEx(dark_dome, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k_open, k_open)))
    dark_dome = cv2.morphologyEx(dark_dome, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k_open, k_open)))

    n_cc, labels, stats, cents = cv2.connectedComponentsWithStats(dark_dome, 8)
    for idx in range(1, n_cc):
        x0, y0, ww, hh, area = (int(v) for v in stats[idx])
        cx, cy = float(cents[idx][0]), float(cents[idx][1])
        side = max(ww, hh)
        if side < 0.78 * D or side > 2.75 * D:
            continue
        if area < 0.36 * D * D or area > 4.6 * D * D:
            continue
        aspect = ww / max(1.0, float(hh))
        if not (0.58 <= aspect <= 1.72):
            continue
        fill_rect = area / max(1.0, float(ww * hh))
        if fill_rect < 0.44:
            continue
        if _near_agent(cx, cy, 0.52) or _near_existing(cx, cy, 0.65):
            continue
        std_in = _face_std(img, cx, cy, side * 0.85)
        if std_in > 22.0:
            continue
        comp_mask = labels[y0:y0 + hh, x0:x0 + ww] == idx
        mean_drop = float(drop[y0:y0 + hh, x0:x0 + ww][comp_mask].mean()) if comp_mask.any() else 16.0
        w_r, c_r = _rim_color(img, int(round(cx)), int(round(cy)), side)
        col = "warm" if (w_r >= 0.10 and w_r > c_r + 0.02) else ("cool" if (c_r >= 0.10 and c_r > w_r + 0.02) else None)
        conf = round(min(0.98, max(0.50, mean_drop / 34.0)), 2)
        results.append({
            "kind": "smoke",
            "subkind": "dome",
            "x": round(cx / W, 4),
            "y": round(cy / H, 4),
            "r": round(side / (2.0 * H), 4),
            "color": col,
            "team": ct.get(col) if col else None,
            "conf": conf,
        })

    # 2) リング型スモーク・オーブ（Harbor / Viper / Cyber Cage / 描画スモーク円）
    for scale in (1.0, 1.35, 1.75):
        Ds = D * scale
        for col_key in ("warm", "cool", "smoke_extra"):
            ranges = RANGES[col_key]
            cmask = (_color_mask(img, ranges) > 0.5).astype(np.uint8)
            R = _ring_response(img, ranges, Ds)
            if background is not None and background.shape[:2] == (H, W):
                Rb = cv2.dilate(_ring_response(background, ranges, Ds), np.ones((3, 3), np.uint8))
                R = R - np.clip(Rb, 0, None)
            thr_r = 0.28 if scale >= 1.3 else 0.34
            for px, py, val in _peaks(R, Ds, thr_r, 5, floor_inner, nms=1.25):
                if _near_agent(px, py, 0.65) or _near_existing(px, py, 0.95):
                    continue
                if not _quadrant_ring_ok(cmask, px, py, 0.34 * Ds, 0.62 * Ds, min_quads=4):
                    continue
                fstd = _face_std(img, px, py, Ds)
                # エージェント顔（高コントラスト）ではなく、内部が一様または大径ドームであるもの
                if scale < 1.25 and fstd >= 14.5:
                    continue
                if fstd >= 21.0:
                    continue
                norm_col = col_key if col_key in ("warm", "cool") else None
                results.append({
                    "kind": "smoke",
                    "subkind": "ring",
                    "x": round(px / W, 4),
                    "y": round(py / H, 4),
                    "r": round(Ds / (2.0 * H), 4),
                    "color": norm_col,
                    "team": ct.get(norm_col) if norm_col else None,
                    "conf": round(min(0.95, max(0.55, float(val) * 1.4)), 2),
                })

    # 3) 壁型スモーク・カーテン（Viper トキシックカーテン / Harbor ハイタイド 等）
    wall_ranges = {
        "warm": [((0, 95, 110), (10, 255, 255)), ((168, 95, 110), (179, 255, 255))],
        "cool": [((76, 65, 110), (100, 255, 255))],
    }
    for col_key, wr in wall_ranges.items():
        wmask = (_color_mask(img, wr) > 0.5).astype(np.uint8) & floor_inner.astype(np.uint8)
        # エージェントアイコンの縁を除外するため、検出済みエージェント周囲をマスク
        for ax, ay in agents_px:
            cv2.circle(wmask, (int(round(ax)), int(round(ay))), int(round(0.65 * D)), 0, -1)
        n_w, wlabels, wstats, wcents = cv2.connectedComponentsWithStats(wmask, 8)
        for idx in range(1, n_w):
            x0, y0, ww, hh, area = (int(v) for v in wstats[idx])
            span = math.hypot(ww, hh)
            if span < 2.2 * D or area < int(1.2 * D):
                continue
            pts_yx = np.argwhere(wlabels == idx)
            if len(pts_yx) < 12:
                continue
            pts_xy = pts_yx[:, ::-1].astype(np.float32)
            (_, (rw, rh), _) = cv2.minAreaRect(pts_xy)
            major, minor = max(rw, rh), max(1.0, min(rw, rh))
            if major < 2.1 * D or minor > 0.65 * D or (major / minor) < 3.2:
                continue
            cx, cy = float(wcents[idx][0]), float(wcents[idx][1])
            # 両端の座標
            d_axis = pts_xy - pts_xy.mean(axis=0)
            _, _, vt = np.linalg.svd(d_axis, full_matrices=False)
            proj = d_axis @ vt[0]
            p_min = pts_xy[int(np.argmin(proj))]
            p_max = pts_xy[int(np.argmax(proj))]
            results.append({
                "kind": "wall",
                "subkind": "curtain",
                "x": round(cx / W, 4),
                "y": round(cy / H, 4),
                "x1": round(float(p_min[0]) / W, 4),
                "y1": round(float(p_min[1]) / H, 4),
                "x2": round(float(p_max[0]) / W, 4),
                "y2": round(float(p_max[1]) / H, 4),
                "r": round(major / (2.0 * H), 4),
                "color": col_key,
                "team": ct.get(col_key),
                "conf": round(min(0.98, max(0.55, major / (4.0 * D))), 2),
            })

    return results
