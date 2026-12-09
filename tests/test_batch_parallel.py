"""batch の並列版（--map-workers 2 以上）と、顔照合の作り置き（結果が変わらないこと）のテスト。"""
import json
import threading
import time
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np
import pytest

from vreplay import agents as AG
from vreplay import batch, config, db, pipeline, vlr


def _setup(tmp_path, monkeypatch, n_matches=2, maps_per_match=2, fail_orders=()):
    cfg = config.load()
    cfg["output"]["dir"] = str(tmp_path / "out")
    cfg["warehouse"]["path"] = str(tmp_path / "w.sqlite3")
    cfg["notion"]["enabled"] = False
    cfg["video"]["keep_video"] = False
    cfg["video"]["work_dir"] = str(tmp_path / "work")
    matches = {}
    conn = db.connect(db.warehouse_path(cfg))
    for i in range(1, n_matches + 1):
        m = vlr.Match(id=str(i), url=f"https://www.vlr.gg/{i}/a-vs-b", team1=f"A{i}", team2=f"B{i}",
                      event="VCT 2026", stage="Group", dt_jst=datetime(2026, 1, 2, 10 + i))
        for k in range(1, maps_per_match + 1):
            m.maps.append(vlr.MapData(order=k, name=f"Map{k}", game_id=f"{i}-{k}", score1=13, score2=10,
                                      rounds=[vlr.Round(1, 1, "攻撃", "elim")], vod_id=f"v{i}{k}", vod_t=100,
                                      vod_url=f"https://youtu.be/v{i}{k}?t=100"))
        db.upsert_match(conn, m)
        matches[m.url] = m
    conn.commit()
    conn.close()
    work = pipeline._work_root(cfg)
    work.mkdir(parents=True, exist_ok=True)

    def fake_download(cfg_, m_, md, log=None):
        f = work / f"{md.vod_id}_100_200.mp4"
        f.write_bytes(b"x" * 10)
        return f

    state = {"now": 0, "max": 0, "calls": 0}
    lock = threading.Lock()

    def fake_analyze(cfg_, m_, md_, rep, out_dir, path, log):
        with lock:
            state["now"] += 1
            state["calls"] += 1
            state["max"] = max(state["max"], state["now"])
        try:
            time.sleep(0.15)
            if (m_.id, md_.order) in fail_orders:
                raise RuntimeError("解析に失敗")
            rep["video_ok"] = True
            rep["tactics"] = {"sites": [{"site": "A", "count": int(m_.id) * 10 + md_.order}], "confidence": 0.5}
            return rep
        finally:
            with lock:
                state["now"] -= 1

    monkeypatch.setattr(vlr, "parse_match", lambda url: matches[url])
    monkeypatch.setattr(batch, "download", fake_download)
    monkeypatch.setattr(batch, "analyze_video", fake_analyze)
    monkeypatch.setattr(batch, "ensure_pot_server", lambda log=None: "")
    return cfg, work, state


def _reports(root: Path) -> dict:
    out = {}
    for p in sorted(Path(root).glob("*/*/report.json")):
        rep = json.loads(p.read_text(encoding="utf-8"))
        rep.pop("timings", None)
        rep.pop("perf_note", None)
        rep.pop("generated_at", None)     # 作った時刻だけは違う
        out[p.parent.name] = rep
    return out


def test_parallel_runs_maps_at_once_and_writes_same_reports(tmp_path, monkeypatch):
    cfg, work, state = _setup(tmp_path / "par", monkeypatch)
    st = batch.run(cfg, log=lambda *a: None, map_workers=3)
    assert st["batch"]["done"] == 4 and st["batch"]["failed"] == 0
    assert st["maps_done"] == 4
    assert state["max"] >= 2                      # 試合をまたいで同時に解析している
    assert not list(work.glob("*.mp4"))           # 動画は消してある
    par = _reports(cfg["output"]["dir"])

    cfg1, _, state1 = _setup(tmp_path / "seq", monkeypatch)
    st1 = batch.run(cfg1, log=lambda *a: None)    # 既定（1 マップずつ）
    assert state1["max"] == 1
    assert st1["batch"]["done"] == 4
    assert _reports(cfg1["output"]["dir"]) == par  # 中身は 1 マップずつのときと同じ

    # 2 回目は report.json があるので全部飛ばす
    st = batch.run(cfg, log=lambda *a: None, map_workers=3)
    assert st["batch"]["total"] == 0               # 全部 done なので対象なし


def test_parallel_marks_failures_and_removes_videos(tmp_path, monkeypatch):
    cfg, work, state = _setup(tmp_path, monkeypatch, fail_orders={("1", 2), ("2", 1)})
    st = batch.run(cfg, log=lambda *a: None, map_workers=2)
    assert st["batch"]["done"] == 2 and st["batch"]["failed"] == 2
    conn = db.connect(db.warehouse_path(cfg))
    rows = {(r["match_id"], r["map_order"]): r["status"]
            for r in conn.execute("SELECT match_id, map_order, status FROM maps")}
    assert rows[("1", 2)] == "failed" and rows[("2", 1)] == "failed"
    assert rows[("1", 1)] == "done" and rows[("2", 2)] == "done"
    assert not list(work.glob("*.mp4"))
    # 失敗したマップは次の実行で拾い直す
    state["calls"] = 0
    batch.run(cfg, log=lambda *a: None, map_workers=2)
    assert state["calls"] == 2


def test_map_workers_from_config(tmp_path, monkeypatch):
    cfg, _, state = _setup(tmp_path, monkeypatch, n_matches=3, maps_per_match=1)
    cfg.setdefault("batch", {})["map_workers"] = 3
    st = batch.run(cfg, log=lambda *a: None)
    assert st["batch"]["done"] == 3
    assert state["max"] >= 2


def test_default_config_keeps_one_map_at_a_time():
    cfg = config.load()
    assert int((cfg.get("batch") or {}).get("map_workers") or 1) == 1
    assert (cfg.get("batch") or {}).get("cv2_threads") is None


def test_face_score_cache_gives_same_value():
    rng = np.random.default_rng(1)
    img = rng.integers(0, 255, (200, 200, 3), np.uint8)
    tpl = rng.integers(0, 255, (64, 64, 3), np.uint8)
    for gray_w in (0.0, 0.3):
        cache: dict = {}
        for px in ((50, 50), (100, 120), (150, 60)):
            a = AG._face_score(img, px, tpl, 17.7, inner=0.42, gray_w=gray_w)
            b = AG._face_score(img, px, tpl, 17.7, inner=0.42, gray_w=gray_w, tcache=cache)
            c = AG._face_score(img, px, tpl, 17.7, inner=0.42, gray_w=gray_w, tcache=cache)
            assert a == b == c
        assert cache                                 # 作り置きが使われている


def test_circle_mask_is_cached_and_read_only():
    m1 = AG._circle_mask(18, 0.42)
    m2 = AG._circle_mask(18, 0.42)
    assert m1 is m2
    with pytest.raises(ValueError):
        m1[0, 0] = 1
    yy, xx = np.mgrid[:18, :18]
    c = (18 - 1) / 2
    ref = (((xx - c) ** 2 + (yy - c) ** 2) <= (0.42 * 18) ** 2).astype(np.uint8) * 255
    assert np.array_equal(m1, ref)
    r = cv2.matchTemplate(np.zeros((30, 30, 3), np.uint8), np.zeros((18, 18, 3), np.uint8),
                          cv2.TM_CCOEFF_NORMED, mask=m1)   # OpenCV に渡せる
    assert r.shape == (13, 13)


def test_parallel_prefetch_window_and_scan_slot_restored(tmp_path, monkeypatch):
    """取得 1 本・先回り 0・同時 2 で 6 マップ：取得の窓の途中を通っても最後まで終わる。_SCAN_SLOT は元に戻す。"""
    cfg, work, state = _setup(tmp_path, monkeypatch, n_matches=3, maps_per_match=2)
    cfg["video"]["download_workers"] = 1
    cfg["pipeline"]["prefetch_maps"] = 0
    before = pipeline._SCAN_SLOT
    st = batch.run(cfg, log=lambda *a: None, map_workers=2)
    assert st["batch"]["done"] == 6
    assert pipeline._SCAN_SLOT is before
    assert not list(work.glob("*.mp4"))


def test_parallel_skips_existing_report_json(tmp_path, monkeypatch):
    cfg, _, state = _setup(tmp_path, monkeypatch)
    batch.run(cfg, log=lambda *a: None, map_workers=2)
    conn = db.connect(db.warehouse_path(cfg))
    conn.execute("UPDATE maps SET status='meta'")        # DB だけ戻す（report.json は残っている）
    conn.commit()
    conn.close()
    state["calls"] = 0
    st = batch.run(cfg, log=lambda *a: None, map_workers=2)
    assert state["calls"] == 0
    assert st["batch"]["skipped"] == 4 and st["batch"]["done"] == 0
    assert st["maps_done"] == 4


def test_parallel_ingest_failure_marks_failed_and_continues(tmp_path, monkeypatch):
    cfg, _, _ = _setup(tmp_path, monkeypatch)
    real = db.ingest_report

    def flaky(conn, rep, status=None):
        if rep.get("match_id") == "1" and rep.get("order") == 1:
            raise RuntimeError("取り込みに失敗")
        return real(conn, rep, status)
    monkeypatch.setattr(db, "ingest_report", flaky)
    st = batch.run(cfg, log=lambda *a: None, map_workers=2)     # 全体は止まらない
    assert st["batch"]["failed"] == 1 and st["batch"]["done"] == 3
    conn = db.connect(db.warehouse_path(cfg))
    row = conn.execute("SELECT status FROM maps WHERE match_id='1' AND map_order=1").fetchone()
    assert row["status"] == "failed"


def test_parallel_pot_server_failure_does_not_stop_batch(tmp_path, monkeypatch):
    cfg, work, _ = _setup(tmp_path, monkeypatch)
    calls = {"n": 0}

    def boom(log=None):
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("PO トークンのサーバーが起動しない")
        return ""
    monkeypatch.setattr(batch, "ensure_pot_server", boom)
    st = batch.run(cfg, log=lambda *a: None, map_workers=2)
    assert st["batch"]["failed"] == 1 and st["batch"]["done"] == 3
    time.sleep(0.2)                                       # 取得の裏スレッドが書き終わるのを待つ
    batch.run(cfg, log=lambda *a: None, map_workers=2)    # 次の実行で拾い直す
    assert db.stats(db.connect(db.warehouse_path(cfg)))["maps_done"] == 4


def test_parallel_no_vod_and_bad_match_page(tmp_path, monkeypatch):
    cfg, _, _ = _setup(tmp_path, monkeypatch, n_matches=3, maps_per_match=1)
    conn = db.connect(db.warehouse_path(cfg))
    conn.commit()
    conn.close()
    real_parse = vlr.parse_match

    def parse(url):
        if "/3/" in url:
            raise RuntimeError("404")
        m = real_parse(url)
        if m.id == "2":
            m.maps[0].vod_t = None                         # 試合ページでは VOD の秒が取れなかった
        return m
    monkeypatch.setattr(vlr, "parse_match", parse)
    st = batch.run(cfg, log=lambda *a: None, map_workers=2)
    assert st["batch"]["done"] == 1 and st["batch"]["failed"] == 2
