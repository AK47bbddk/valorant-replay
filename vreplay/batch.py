"""DB に溜めた試合メタデータから、動画解析をまとめて実行する。

`vreplay backfill` で試合と VOD 秒を入れてから、
`vreplay batch --limit 20` のように少しずつ回す。status='done' のマップは
自動で飛ばすので、途中で止めても再実行で続きから進む。

出力は通常の日別レポートと同じ `output.dir/<日付>/<試合>_<マップ>/report.json`。
最後に日付ごとの HTML も作る。
"""
from __future__ import annotations

import hashlib
import json
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path

from . import db, notify, perf, report, vlr
from .pipeline import LowResolution, _slug, _work_root, analyze_video, base_report, download
from .video import ensure_pot_server, remove_video


def _status_sql(retry_failed: bool, force: bool = False) -> str:
    if force:                       # --force：解析済みのマップも新しいコードでやり直す
        return "('meta','failed','done')"
    return "('meta','failed')" if retry_failed else "('meta')"


def _shard_ok(match_id: str, order: int, shard: str | None) -> bool:
    if not shard:
        return True
    try:
        i, n = (int(x) for x in shard.split("/"))
    except Exception:
        raise SystemExit("--shard は 1/4 のように書いてください")
    if n <= 0 or not (1 <= i <= n):
        raise SystemExit("--shard は 1/4 のように書いてください")
    h = int(hashlib.sha1(f"{match_id}:{order}".encode()).hexdigest()[:8], 16)
    return h % n == i - 1


def _rows(conn, start: str | None, end: str | None, retry_failed: bool,
          shard: str | None, limit: int | None, force: bool = False, redo_before: str | None = None,
          maps: list[str] | None = None, match_ids: list[str] | None = None):
    statuses = _status_sql(retry_failed, force or bool(redo_before))
    sql = ("SELECT mp.match_id, mp.map_order, mp.map_name, mp.vod_id, mp.vod_t, "
           "       m.url, m.dt_jst, m.team1, m.team2, m.event, m.stage "
           "FROM maps mp JOIN matches m ON m.id = mp.match_id "
           f"WHERE mp.status IN {statuses} AND mp.vod_id IS NOT NULL AND mp.vod_t IS NOT NULL ")
    args: list = []
    if redo_before and not force:
        # 解析済みでも、この時刻より前に解析したマップだけやり直す（途中で止まっても、やり直した分は飛ばして再開できる）
        sql += "AND (mp.status != 'done' OR mp.updated_at IS NULL OR mp.updated_at < ?) "
        args.append(redo_before)
    if start:
        sql += "AND substr(m.dt_jst,1,10) >= ? "
        args.append(start)
    if end:
        sql += "AND substr(m.dt_jst,1,10) <= ? "
        args.append(end)
    if maps:
        sql += "AND lower(mp.map_name) IN (" + ",".join("?" * len(maps)) + ") "
        args += [x.lower() for x in maps]
    if match_ids:
        sql += "AND mp.match_id IN (" + ",".join("?" * len(match_ids)) + ") "
        args += [str(x) for x in match_ids]
    sql += "ORDER BY m.dt_jst, mp.match_id, mp.map_order"
    out = []
    for r in conn.execute(sql, args):
        if _shard_ok(r["match_id"], r["map_order"], shard):
            out.append(r)
            if limit and len(out) >= limit:
                break
    return out


def run(cfg: dict, start: str | None = None, end: str | None = None, limit: int | None = None,
        retry_failed: bool = True, shard: str | None = None, force: bool = False,
        out_root: Path | None = None, log=print, redo_before: str | None = None,
        maps: list[str] | None = None, notify_enabled: bool = True,
        match_ids: list[str] | None = None, dry_run: bool = False,
        map_workers: int | None = None, cv2_threads: int | None = None) -> dict:
    """map_workers：同時に解析するマップ数（None なら config の batch.map_workers、無ければ 1 ＝今までどおり 1 マップずつ）。
    2 以上なら試合をまたいで並べて解析し、動画も試合をまたいで先回りで取る（各マップの解析の中身は同じ）。
    cv2_threads：OpenCV のスレッド数（None なら config の batch.cv2_threads、無ければ変えない）。"""
    perf.start()
    t0 = time.time()
    conn = db.open_warehouse(cfg)
    rows = _rows(conn, start, end, retry_failed, shard, limit, force, redo_before, maps, match_ids)
    if match_ids is not None and not match_ids:
        rows = []                   # --ids-file が空なら何もしない（全件を回さない）
    if not rows:
        log("処理待ちのマップがありません。先に `vreplay backfill`（--ids-file のときは `python tools/tier1.py seed`）"
            "を実行してください。")
        perf.stop()
        st = db.stats(conn)
        st["batch"] = {"total": 0, "done": 0, "failed": 0, "skipped": 0,
                       "seconds": time.time() - t0}
        return st
    log(f"動画解析の対象: {len(rows)} マップ（DB {db.warehouse_path(cfg)}）")
    if dry_run:
        # --dry-run：対象を並べるだけ。試合ページも動画も読まず、DB も書かない
        for r in rows:
            log(f"  [dry-run] {(r['dt_jst'] or '')[:10]} {r['team1']} vs {r['team2']} "
                f"[{r['event']}] {r['map_order']}. {r['map_name']} vod={r['vod_id']}@{r['vod_t']}")
        perf.stop()
        st = db.stats(conn)
        st["batch"] = {"total": len(rows), "done": 0, "failed": 0, "skipped": 0,
                       "seconds": time.time() - t0, "dry_run": True}
        log(f"batch 完了（dry-run）: 対象 {len(rows)} マップ・{len({r['match_id'] for r in rows})} 試合")
        return st

    by_match: dict[str, list] = {}
    for r in rows:
        by_match.setdefault(r["match_id"], []).append(r)
    root = Path(out_root or cfg["output"]["dir"])
    done = failed = skipped = 0
    reports_by_day: dict[str, list[dict]] = {}
    sent: set[str] = set()
    last_fail_map: str | None = None
    same_map_failures = 0
    low_res_streak = 0

    def alert(reason: str, title: str, body: str):
        if not notify_enabled or reason in sent:
            return
        sent.add(reason)
        notify.send(cfg, title, body, level="error")

    if cfg.get("notion", {}).get("enabled"):
        # 過去分まで Notion に書くと重いので、batch では既定で書かない
        log("  batch では Notion へは書きません（必要なときは日別の vreplay run を使ってください）")

    bcfg = cfg.get("batch") or {}
    workers = max(1, int(map_workers if map_workers is not None else (bcfg.get("map_workers") or 1)))
    n_cv2 = cv2_threads if cv2_threads is not None else bcfg.get("cv2_threads")
    if n_cv2:
        import cv2
        cv2.setNumThreads(int(n_cv2))
        log(f"  OpenCV のスレッド数: {cv2.getNumThreads()}")
    if workers > 1:
        done, failed, skipped = _run_parallel(cfg, conn, by_match, root, workers, force, redo_before,
                                              alert, reports_by_day, log)
        by_match = {}                 # 下の 1 マップずつの処理は通らない

    for mid, group in by_match.items():
        day = (group[0]["dt_jst"] or "")[:10]
        out_dir_day = root / day if day else root / "unknown"
        try:
            m = vlr.parse_match(group[0]["url"])
        except Exception as e:
            failed += len(group)
            last_fail_map = None
            same_map_failures = 0
            low_res_streak = 0
            log(f"× 試合ページを読めません {mid}: {e}")
            for r in group:
                db.mark_failed(conn, mid, r["map_order"], str(e))
            conn.commit()
            continue
        md_by_order = {md.order: md for md in m.maps}
        target = [r for r in group if r["map_order"] in md_by_order]
        if not target:
            continue
        log(f"● {m.title} [{m.event} / {m.stage}] {len(target)} マップ")

        # 同じ試合のマップは、解析しながら次の動画を裏で落とす
        workers = max(1, int(cfg["video"].get("download_workers") or 3))
        dl = ThreadPoolExecutor(max_workers=workers)
        futs = {r["map_order"]: dl.submit(download, cfg, m, md_by_order[r["map_order"]], log)
                for r in target if md_by_order[r["map_order"]].vod_id
                and md_by_order[r["map_order"]].vod_t is not None}
        try:
            for r in target:
                md = md_by_order[r["map_order"]]
                ensure_pot_server(log)
                map_dir = out_dir_day / f"{m.id}_{md.order}_{_slug(md.name)}"
                if not (force or redo_before) and (map_dir / "report.json").exists():
                    try:
                        prev = json.loads((map_dir / "report.json").read_text("utf-8"))
                        if prev.get("video_ok"):
                            db.ingest_report(conn, prev)
                            conn.commit()
                            skipped += 1
                            continue
                    except Exception:
                        pass
                tag = f"{m.id}:{md.order}"
                rep = base_report(m, md, cfg)
                fut = futs.get(md.order)
                if fut is None:
                    rep["analysis_note"] = "マップ開始秒つきの VOD が無いためスキップ"
                    db.mark_failed(conn, m.id, md.order, rep["analysis_note"])
                    conn.commit()
                    failed += 1
                    last_fail_map = None
                    same_map_failures = 0
                    low_res_streak = 0
                    continue
                path = None
                try:
                    path = fut.result()
                    analyze_video(cfg, m, md, rep, map_dir, path, log)
                    rep["timings"] = perf.for_tag(tag)
                    rep["perf_note"] = perf.note(rep["timings"])
                    map_dir.mkdir(parents=True, exist_ok=True)
                    (map_dir / "report.json").write_text(
                        json.dumps(rep, ensure_ascii=False, indent=1), encoding="utf-8")
                    db.ingest_report(conn, rep)
                    conn.commit()
                    done += 1
                    last_fail_map = None
                    same_map_failures = 0
                    low_res_streak = 0
                    day_key = rep.get("date") or day or "unknown"
                    reports_by_day.setdefault(day_key, []).append(rep)
                    log(f"  {md.order}. {md.name}: 完了（全体 {done}／失敗 {failed}／スキップ {skipped}）")
                except Exception as e:
                    failed += 1
                    traceback.print_exc()
                    rep["analysis_note"] = f"動画解析に失敗：{e}"
                    db.mark_failed(conn, m.id, md.order, str(e))
                    conn.commit()
                    log(f"  {md.order}. {md.name}: 失敗 {e}")
                    same_map_failures = same_map_failures + 1 if md.name == last_fail_map else 1
                    last_fail_map = md.name
                    if same_map_failures >= 3:
                        alert(f"same-map:{md.name}", "vreplay batch で同じマップの失敗が続いています",
                              f"{md.name} の解析が {same_map_failures} 回続けて失敗しました"
                              f"（成功 {done}／失敗 {failed}）。cookies や PO トークンのサーバーを確認してください。")
                    low_res_streak = low_res_streak + 1 if isinstance(e, LowResolution) else 0
                    if low_res_streak >= 3:
                        alert("low-resolution", "vreplay batch で低画質の失敗が続いています",
                              f"{md.name} で {low_res_streak} マップ続けて低解像度の動画しか取れませんでした。"
                              "cookies を更新するか、PO トークンのサーバーを起動し直してください。")
                finally:
                    # 分割取得なら parts.json だけでなく各部分の動画も消す（1 マップ約 2GB。消し忘れると
                    # 100 マップ前後で Colab のディスク 235GB が埋まってランタイムが落ちる）。失敗したマップも消す
                    if path is not None and not cfg["video"].get("keep_video") and path.parent == _work_root(cfg):
                        remove_video(path)
        finally:
            dl.shutdown(wait=False, cancel_futures=True)

    # 日付ごとに HTML を作る
    for day_key, reps in reports_by_day.items():
        day_dir = root / day_key
        try:
            p = report.write(day_dir, reps, datetime.fromisoformat(day_key).date()
                             if "-" in day_key else datetime.now().date())
            log(f"HTML: {p}")
        except Exception:
            traceback.print_exc()

    summary = perf.build_summary(total_sec=time.time() - t0)
    perf.write_json(summary, root / "batch_perf.json")
    perf.print_summary(summary, log)
    perf.stop()
    st = db.stats(conn)
    st["batch"] = {"total": len(rows), "done": done, "failed": failed, "skipped": skipped,
                   "seconds": time.time() - t0}
    log(f"batch 完了: 成功 {done}／失敗 {failed}／スキップ {skipped}（{time.time() - t0:.0f} 秒）")
    log(f"DB: 試合 {st['matches']}・マップ {st['maps']}（解析済み {st['maps_done']}）・ラウンド {st['rounds']}")
    return st


def _run_parallel(cfg: dict, conn, by_match: dict, root: Path, workers: int, force: bool,
                  redo_before: str | None, alert, reports_by_day: dict, log) -> tuple[int, int, int]:
    """batch の並列版：試合をまたいで最大 workers マップを同時に解析する。

    - 試合ページの読み込み・スキップの判定・DB への書き込み・通知はメインスレッドだけで行う（SQLite は 1 本で触る）。
      試合ページは最初にまとめて読む（--limit で区切る前提。数十試合なら数十秒）。
    - 動画の取得は download_workers 本で、解析中＋（max(取得本数, workers) + pipeline.prefetch_maps）マップ先まで。
    - 各マップの解析（analyze_video）と report.json の書き出し・動画の削除は、1 マップずつのときと同じ。
      1 マップの失敗（DB への取り込みの失敗も含む）は failed にして次へ進み、全体は止めない。
    - HUD スキャンの同時本数（pipeline.scan_slots）と OCR の数（pipeline.ocr_pool）は日別の run と同じ決め方。
    - 失敗の連続（通知用）は、終わった順に数える（試合の順ではない）。
    """
    from . import extract as _X
    from . import pipeline as _P
    pcfg = cfg.get("pipeline") or {}

    done = failed = skipped = 0
    st = {"last_fail_map": None, "same_map_failures": 0, "low_res_streak": 0}

    def reset_streaks():
        st["last_fail_map"] = None
        st["same_map_failures"] = 0
        st["low_res_streak"] = 0

    # 1) 対象を並べる（メインスレッド）。1 マップずつのときと同じ判定でスキップ・失敗を付ける
    jobs: list[dict] = []
    for mid, group in by_match.items():
        day = (group[0]["dt_jst"] or "")[:10]
        out_dir_day = root / day if day else root / "unknown"
        try:
            m = vlr.parse_match(group[0]["url"])
        except Exception as e:
            failed += len(group)
            reset_streaks()
            log(f"× 試合ページを読めません {mid}: {e}")
            for r in group:
                db.mark_failed(conn, mid, r["map_order"], str(e))
            conn.commit()
            continue
        md_by_order = {md.order: md for md in m.maps}
        target = [r for r in group if r["map_order"] in md_by_order]
        if not target:
            continue
        log(f"● {m.title} [{m.event} / {m.stage}] {len(target)} マップ")
        for r in target:
            md = md_by_order[r["map_order"]]
            map_dir = out_dir_day / f"{m.id}_{md.order}_{_slug(md.name)}"
            if not (force or redo_before) and (map_dir / "report.json").exists():
                try:
                    prev = json.loads((map_dir / "report.json").read_text("utf-8"))
                    if prev.get("video_ok"):
                        db.ingest_report(conn, prev)
                        conn.commit()
                        skipped += 1
                        continue
                except Exception:
                    pass
            if not (md.vod_id and md.vod_t is not None):
                note = "マップ開始秒つきの VOD が無いためスキップ"
                db.mark_failed(conn, m.id, md.order, note)
                conn.commit()
                failed += 1
                reset_streaks()
                continue
            jobs.append({"m": m, "md": md, "map_dir": map_dir, "day": day, "tag": f"{m.id}:{md.order}"})
    if not jobs:
        return done, failed, skipped
    log(f"  {len(jobs)} マップを同時に {workers} マップずつ解析します"
        f"（HUD スキャンは {int(pcfg.get('scan_slots') or 1)} 本まで）")

    prev_slot = _P._SCAN_SLOT
    _P._SCAN_SLOT = threading.BoundedSemaphore(max(1, int(pcfg.get("scan_slots") or 1)))
    _X.set_ocr_pool(int(pcfg.get("ocr_pool") or workers + 1))

    # 2) 動画の取得は裏で先回り（ディスクを埋めないよう、解析中＋数マップ先までに限る）
    dl_workers = max(1, int(cfg["video"].get("download_workers") or 3))
    ahead = max(dl_workers, workers) + int(pcfg.get("prefetch_maps") or 0)
    dl = ThreadPoolExecutor(max_workers=dl_workers)
    dl_lock = threading.Lock()
    pot_lock = threading.Lock()       # PO トークンのサーバーの起動し直しを同時にしない

    def ensure_downloads(upto: int):
        with dl_lock:
            for j in jobs[:upto]:
                if "fut" not in j:
                    j["fut"] = dl.submit(download, cfg, j["m"], j["md"], log)

    # 3) 解析（各マップは 1 マップずつのときと同じ処理。ログには [チーム-チーム マップ] を付ける）
    def work(i: int):
        j = jobs[i]
        m, md = j["m"], j["md"]
        rep = None
        path = None
        try:
            ensure_downloads(i + 1 + ahead)
            short = f"{m.team1[:10]}-{m.team2[:10]} {md.name}"
            mlog = (lambda msg, _s=short: log(f"[{_s}] {str(msg).lstrip()}"))
            with pot_lock:
                ensure_pot_server(mlog)
            rep = base_report(m, md, cfg)
            path = j["fut"].result()
            analyze_video(cfg, m, md, rep, j["map_dir"], path, mlog)
            rep["timings"] = perf.for_tag(j["tag"])
            rep["perf_note"] = perf.note(rep["timings"])
            j["map_dir"].mkdir(parents=True, exist_ok=True)
            (j["map_dir"] / "report.json").write_text(
                json.dumps(rep, ensure_ascii=False, indent=1), encoding="utf-8")
            return rep, None
        except Exception as e:
            traceback.print_exc()
            if rep is not None:
                rep["analysis_note"] = f"動画解析に失敗：{e}"
            return rep, e
        finally:
            # 分割取得なら各部分の動画も消す（失敗したマップも消す）。取得の途中で失敗したら、終わっていれば消す
            if path is None:
                fut = j.get("fut")
                if fut is not None and fut.done() and not fut.cancelled() and fut.exception() is None:
                    path = fut.result()
            if path is not None and not cfg["video"].get("keep_video") and path.parent == _work_root(cfg):
                try:
                    remove_video(path)
                except Exception:
                    traceback.print_exc()

    def on_failure(m, md, err):
        nonlocal failed
        failed += 1
        db.mark_failed(conn, m.id, md.order, str(err))
        conn.commit()
        log(f"  {m.title} {md.order}. {md.name}: 失敗 {err}")
        st["same_map_failures"] = st["same_map_failures"] + 1 if md.name == st["last_fail_map"] else 1
        st["last_fail_map"] = md.name
        if st["same_map_failures"] >= 3:
            alert(f"same-map:{md.name}", "vreplay batch で同じマップの失敗が続いています",
                  f"{md.name} の解析が {st['same_map_failures']} 回続けて失敗しました"
                  f"（成功 {done}／失敗 {failed}）。cookies や PO トークンのサーバーを確認してください。")
        st["low_res_streak"] = st["low_res_streak"] + 1 if isinstance(err, LowResolution) else 0
        if st["low_res_streak"] >= 3:
            alert("low-resolution", "vreplay batch で低画質の失敗が続いています",
                  f"{md.name} で {st['low_res_streak']} マップ続けて低解像度の動画しか取れませんでした。"
                  "cookies を更新するか、PO トークンのサーバーを起動し直してください。")

    t_an = time.time()
    ex = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="マップ")
    try:
        ensure_downloads(ahead)
        futs = {ex.submit(work, i): i for i in range(len(jobs))}
        for f in as_completed(futs):
            j = jobs[futs[f]]
            m, md = j["m"], j["md"]
            rep, err = f.result()
            if err is None:
                try:
                    db.ingest_report(conn, rep)
                    conn.commit()
                except Exception as e:
                    traceback.print_exc()
                    try:
                        conn.rollback()           # 途中まで書いた分を、失敗の記録と一緒にコミットしない
                    except Exception:
                        pass
                    on_failure(m, md, e)
                    continue
                done += 1
                reset_streaks()
                day_key = rep.get("date") or j["day"] or "unknown"
                reports_by_day.setdefault(day_key, []).append(rep)
                log(f"  {m.title} {md.order}. {md.name}: 完了（全体 {done}／失敗 {failed}／スキップ {skipped}）")
            else:
                on_failure(m, md, err)
    finally:
        # 止められたとき（Ctrl-C など）は、まだ始まっていないマップを取り消す（終わるのを何時間も待たない）
        ex.shutdown(wait=False, cancel_futures=True)
        dl.shutdown(wait=False, cancel_futures=True)
        _P._SCAN_SLOT = prev_slot
    wall = time.time() - t_an
    log(f"解析：{len(jobs)} マップを {wall / 60:.1f} 分（1 マップあたり {wall / 60 / len(jobs):.1f} 分・同時に {workers} マップ）")
    return done, failed, skipped
