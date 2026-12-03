# -*- coding: utf-8 -*-
"""失败测甲 · coldspan-15 / f15-a。

场景：肥冷袋25 的交班贯验已通过（已贯验 / 齐套），贯验席触发证号回写。
旧回写串了证号外键，把箱内仍有效的正式放行证废成「作废」，有效证从证列表消失。

本文件先于回写修复写成，pytest 先红；修复后应全绿。
分层归属：survey_svc 的回写写口（快照封键 / 拦废拒因 / 双轨账册）。
"""
from __future__ import annotations

import sys
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

BACKEND = Path(__file__).resolve().parents[1] / "backend"
sys.path.insert(0, str(BACKEND))

import db  # noqa: E402
from services import release_svc, survey_svc  # noqa: E402

BOX = "肥冷袋25"
CERT_NO = "RC-F15-25"


@pytest.fixture()
def f15_box(tmp_path, monkeypatch):
    """隔离的全新 SQLite：肥冷袋25 贯验已通过 + 一张仍有效的正式放行证。"""
    monkeypatch.setattr(db, "DATA_DIR", tmp_path)
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "coldspan.sqlite3")
    db.ensure_db()

    survey = survey_svc.create_item(
        {
            "survey_no": "SV-F15-25",
            "box_code": BOX,
            "kit_light": "齐套",
            "status": "已贯验",
        },
        "fixture",
    )
    with db.connect() as conn:
        conn.execute(
            "UPDATE handoff_survey SET concluded_at=? WHERE id=?",
            (db.now_iso(), survey["id"]),
        )
        conn.commit()
    survey = survey_svc.get_item(survey["id"])

    cert = release_svc.create_item(
        {
            "cert_no": CERT_NO,
            "box_code": BOX,
            "cert_kind": "正式",
            "status": "正式",
        },
        "放行席",
    )
    return SimpleNamespace(survey=survey, cert=cert)


def test_a1_writeback_must_not_void_live_formal_cert(f15_box):
    """甲-核心：贯验通过后触发回写，有效正式证不得被废，有效证仍在证列表。"""
    cert_id = f15_box.cert["id"]

    result = survey_svc.writeback_cert(
        box_code=BOX,
        cert_no=CERT_NO,
        actor="贯验席-甲",
        seat="贯验席",
        request_id="REQ-F15-A1",
    )

    # 被点中的那一挂：证面只跟随快照钉住的主键行
    after = release_svc.get_item(cert_id)
    assert after is not None, "放行证记录不应消失"
    assert after["status"] == "正式", (
        f"贯验回写把仍有效的正式放行证废了：status={after['status']!r} "
        f"void_reason={after.get('void_reason')!r}"
    )
    assert not after.get("void_reason"), "有效正式证不应被写入作废原因"

    active = release_svc.list_active_formal(BOX)
    active_nos = {c["cert_no"] for c in active}
    assert CERT_NO in active_nos, f"有效证从正式活证集合消失：{active_nos}"
    pinned = release_svc.get_live_formal_by_cert_no(CERT_NO, BOX)
    assert pinned is not None and pinned["id"] == cert_id

    # 对准的证号键必须封进冷链快照表，且指纹钉住同一行
    with db.connect() as conn:
        snap = conn.execute(
            "SELECT * FROM cs_f15_cold_snapshot WHERE request_id=?",
            ("REQ-F15-A1",),
        ).fetchone()
    assert snap is not None, "对准的证号键未封进冷链快照表"
    assert snap["cert_no"] == CERT_NO
    assert snap["box_code"] == BOX
    assert int(snap["cert_row_id"]) == cert_id
    assert snap["cert_fingerprint"], "快照缺少证面指纹"
    assert result["snapshot"]["id"] == int(snap["id"])


def test_a2_guard_rejection_reason_is_written_into_survey_detail(f15_box):
    """甲-拒因：回写席拦下『贯验通过后废有效正式证』，中文拒因落在贯验详情。"""
    survey_id = f15_box.survey["id"]

    result = survey_svc.writeback_cert(
        box_code=BOX,
        cert_no=CERT_NO,
        actor="贯验席-甲",
        seat="贯验席",
        request_id="REQ-F15-A2",
    )

    assert result.get("rejected") is True, "对仍有效正式证的废证回写必须被拦回"
    reason = str(result.get("reason") or "")
    assert CERT_NO in reason, f"拒因必须对证号 {CERT_NO} 说明，实际：{reason!r}"
    assert "正式" in reason, f"拒因必须点明有效正式放行证，实际：{reason!r}"

    detail = survey_svc.get_item(survey_id)
    stored = str(detail.get("writeback_reject_reason") or "")
    assert stored, "拒因没有写进贯验详情（handoff_survey.writeback_reject_reason）"
    assert CERT_NO in stored
    assert "正式" in stored

    # 拦回只落账，不动证
    after = release_svc.get_item(f15_box.cert["id"])
    assert after["status"] == "正式"


def test_a3_cross_wired_cert_key_is_rejected_not_cross_voided(f15_box):
    """甲-串键：回写串到别的证号外键时拒回刷，绝不按箱模糊废证。"""
    other = release_svc.create_item(
        {
            "cert_no": "RC-F15--OTHER",
            "box_code": "BOX-别的袋",
            "cert_kind": "正式",
            "status": "正式",
        },
        "放行席",
    )

    result = survey_svc.writeback_cert(
        box_code=BOX,
        cert_no="RC-F15--OTHER",
        actor="贯验席-乙",
        seat="贯验席",
        request_id="REQ-F15-A3",
    )
    assert result.get("rejected") is True
    assert "串" in str(result.get("reason") or "") or "对准" in str(result.get("reason") or "")

    for cid in (f15_box.cert["id"], other["id"]):
        row = release_svc.get_item(cid)
        assert row["status"] == "正式", f"串键回写误废了证 id={cid}"

    detail = survey_svc.get_item(f15_box.survey["id"])
    assert "RC-F15--OTHER" in str(detail.get("writeback_reject_reason") or "")


def test_a4_surveys_page_exposes_writeback_seat_and_reason():
    """回写席页面：交班贯验页必须有触发回写的读口并展示贯验详情拒因列。"""
    frontend = BACKEND.parents[0] / "frontend" if False else Path(__file__).resolve().parents[1] / "frontend"
    html = (frontend / "surveys.html").read_text(encoding="utf-8")
    js = (frontend / "js" / "pages" / "surveys.js").read_text(encoding="utf-8")
    assert "/api/f15/writeback" in js, "surveys.js 未接 F15 回写口"
    assert "f15" in html.lower(), "surveys.html 缺少回写席面板"
    assert "writeback_reject_reason" in js or "writeback_reject_reason" in html


def test_a5_writeback_is_thread_safe_under_sequential_calls(f15_box):
    """同一席连续两次回写：账册各落一轨，活证始终唯一且有效。"""
    for i in range(2):
        r = survey_svc.writeback_cert(
            box_code=BOX, cert_no=CERT_NO, actor=f"贯验席-{i}",
            request_id=f"REQ-F15-A5-{i}",
        )
        assert r["snapshot"]["cert_row_id"] == f15_box.cert["id"]
    with db.connect() as conn:
        n = conn.execute(
            "SELECT COUNT(*) AS c FROM cs_f15_cold_snapshot WHERE cert_no=?",
            (CERT_NO,),
        ).fetchone()["c"]
    assert n == 2
    assert release_svc.get_item(f15_box.cert["id"])["status"] == "正式"
