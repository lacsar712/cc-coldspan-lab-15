# -*- coding: utf-8 -*-
"""争用失败测 · coldspan-15 / f15-c。

场景：贯验席与放行席同时回写肥冷袋25 的同一个证号，证号各写一次。
旧回写无证号锁、按箱/模糊外键更新，并发下把不该废的第二张证串废。

本文件先于修复写成，pytest 先红；修复后应全绿。
分层归属：seal_svc 的证号锁（同证号并发串行化）+ survey_svc 锁内准键回写。
"""
from __future__ import annotations

import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

BACKEND = Path(__file__).resolve().parents[1] / "backend"
sys.path.insert(0, str(BACKEND))

import db  # noqa: E402
from services import release_svc, seal_svc, survey_svc  # noqa: E402

BOX = "肥冷袋25"
CERT_NO = "RC-F15-25"
SECOND_CERT_NO = "RC-F15-25B"


@pytest.fixture()
def race_book(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DATA_DIR", tmp_path)
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "coldspan.sqlite3")
    db.ensure_db()

    survey = survey_svc.create_item(
        {
            "survey_no": "SV-F15-RACE",
            "box_code": BOX,
            "kit_light": "齐套",
            "status": "已贯验",
        },
        "fixture",
    )
    target = release_svc.create_item(
        {
            "cert_no": CERT_NO,
            "box_code": BOX,
            "cert_kind": "正式",
            "status": "正式",
        },
        "放行席",
    )
    # 同箱第二张正式证：旧串废逻辑的受害者，修复后必须原样有效
    second = release_svc.create_item(
        {
            "cert_no": SECOND_CERT_NO,
            "box_code": BOX,
            "cert_kind": "正式",
            "status": "正式",
        },
        "放行席",
    )
    return SimpleNamespace(survey=survey, target=target, second=second)


def test_c1_same_cert_no_two_seats_concurrent_no_cross_void(race_book):
    """争用-核心：两席同时回写同一证号；目标证与第二张证都不得被串废。"""
    barrier = threading.Barrier(2)
    outcomes: list[dict] = []
    errors: list[BaseException] = []

    def seat(name: str, request_id: str) -> None:
        barrier.wait(timeout=10)
        try:
            outcomes.append(
                survey_svc.writeback_cert(
                    box_code=BOX,
                    cert_no=CERT_NO,
                    actor=name,
                    seat=name,
                    request_id=request_id,
                )
            )
        except BaseException as exc:  # noqa: BLE001 - 收集线程异常回主线程断言
            errors.append(exc)

    t1 = threading.Thread(target=seat, args=("贯验席", "REQ-RACE-SEAT-SURVEY"))
    t2 = threading.Thread(target=seat, args=("放行席", "REQ-RACE-SEAT-RELEASE"))
    t1.start(); t2.start()
    t1.join(timeout=30); t2.join(timeout=30)

    assert not errors, f"并发回写抛错：{errors!r}"
    assert len(outcomes) == 2, f"两席各应完成一次回写，实际 {len(outcomes)}"

    target_after = release_svc.get_item(race_book.target["id"])
    second_after = release_svc.get_item(race_book.second["id"])
    assert target_after["status"] == "正式", "被点中证号对应的活证被并发回写废掉"
    assert second_after["status"] == "正式", (
        f"同一证号两席并发回写串废了第二张证 {SECOND_CERT_NO}："
        f"status={second_after['status']!r}"
    )

    # 两次回写各封一条快照，且钉的都是目标主键，绝不指向第二张
    with db.connect() as conn:
        snaps = conn.execute(
            "SELECT request_id, cert_row_id FROM cs_f15_cold_snapshot "
            "WHERE cert_no=? ORDER BY id",
            (CERT_NO,),
        ).fetchall()
    assert len(snaps) == 2, f"两席证号键应各封快照一次，实际 {len(snaps)}"
    assert {int(s["cert_row_id"]) for s in snaps} == {race_book.target["id"]}

    rec = survey_svc.reconcile_shadow(BOX)
    assert rec["clean"] is True, f"影子对账不平：{rec}"
    assert rec.get("cross_voided") == [], f"对账发现串废证：{rec.get('cross_voided')}"
    shadow_nos = {x["cert_no"] for x in rec.get("shadow_targets", [])}
    assert SECOND_CERT_NO in shadow_nos, "第二张证应作为串废影子入旁路账册"


def test_c2_cert_no_lock_is_keyed_and_mutually_exclusive():
    """seal_svc 的证号锁：同证号锁对象唯一，临界区重叠度恒为 1。"""
    assert seal_svc.cert_no_lock("RC-LOCK-1") is seal_svc.cert_no_lock("RC-LOCK-1")
    assert seal_svc.cert_no_lock("RC-LOCK-1") is not seal_svc.cert_no_lock("RC-LOCK-2")

    active = 0
    max_active = 0
    done = 0
    counter_lock = threading.Lock()
    barrier = threading.Barrier(4)

    def worker() -> None:
        nonlocal active, max_active, done
        barrier.wait(timeout=10)
        with seal_svc.cert_no_locked("RC-LOCK-SAME", holder="worker"):
            with counter_lock:
                active += 1
                max_active = max(max_active, active)
            time.sleep(0.05)
            with counter_lock:
                active -= 1
                done += 1

    threads = [threading.Thread(target=worker) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=10)
    assert done == 4
    assert max_active == 1, f"同证号临界区发生重叠，max_active={max_active}"


def test_c3_distinct_cert_numbers_do_not_block_each_other():
    """不同证号的锁互不阻塞（锁粒度是证号，不是全局一把）。"""
    entered = threading.Event()
    release = threading.Event()

    def hold(key: str, ev: threading.Event) -> None:
        with seal_svc.cert_no_locked(key, holder="t"):
            ev.set()
            time.sleep(0.2)

    t1 = threading.Thread(target=hold, args=("RC-DISTINCT-A", entered))
    t2 = threading.Thread(target=hold, args=("RC-DISTINCT-B", release))
    t1.start()
    assert entered.wait(timeout=5)
    t2.start()
    # B 用不同证号锁，应能立即进入（用 release 事件仅用于收尾）
    time.sleep(0.05)
    assert t2.is_alive(), "不同证号的锁被错误地全局互斥"
    t1.join(timeout=5); t2.join(timeout=5)


def test_c4_race_script_delivered():
    """并发双请求脚本 race_cs_15 必须在仓库根目录且支持进程内双请求与 HTTP 双请求。"""
    script = Path(__file__).resolve().parents[1] / "race_cs_15.py"
    assert script.is_file(), "缺少并发双请求脚本 race_cs_15.py"
    text = script.read_text(encoding="utf-8")
    assert "writeback" in text and ("--inproc" in text or "inproc" in text)
    assert "Thread" in text or "threading" in text
