# -*- coding: utf-8 -*-
"""失败测乙 · coldspan-15 / f15-b。

场景：一张被废的放行证（status=作废，但 cert_kind 仍可能是「正式」）在放行页
仍被显示成有效，结果与设置不符。有效显示只许跟随证面 status=正式 的正式集合活证，
不许拿证类 cert_kind 糊栏；放行页必须改读权威活证读口。

本文件先于修复写成，pytest 先红；修复后应全绿。
分层归属：release_svc 的有效显示（证面视图 / 正式集合活证读口 / 页面接线）。
"""
from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

BACKEND = Path(__file__).resolve().parents[1] / "backend"
sys.path.insert(0, str(BACKEND))

import db  # noqa: E402
from services import release_svc  # noqa: E402

BOX = "肥冷袋25"


@pytest.fixture()
def release_book(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DATA_DIR", tmp_path)
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "coldspan.sqlite3")
    db.ensure_db()

    alive = release_svc.create_item(
        {
            "cert_no": "RC-F15-B-ALIVE",
            "box_code": BOX,
            "cert_kind": "正式",
            "status": "正式",
        },
        "放行席",
    )
    voided = release_svc.create_item(
        {
            "cert_no": "RC-F15-B-VOID",
            "box_code": BOX,
            "cert_kind": "正式",  # 证类仍是正式——旧显示据此误判有效
            "status": "正式",
        },
        "放行席",
    )
    # 经放行席正规状态改写废证，并写作废原因
    voided = release_svc.update_status(
        voided["id"], "作废", "放行席-核证", reason="贯验回写串键误废后核正"
    )
    return SimpleNamespace(alive=alive, voided=voided)


def test_b1_voided_cert_is_not_marked_valid_by_face_reader(release_book):
    """乙-核心：证面有效标记只看 status；废证 valid=False。"""
    faces = release_svc.list_cert_faces(BOX)
    by_no = {f["cert_no"]: f for f in faces}

    assert "RC-F15-B-VOID" in by_no
    v = by_no["RC-F15-B-VOID"]
    assert v["status"] == "作废"
    assert v["cert_kind"] == "正式"  # 证类没改，正是旧逻辑被骗的地方
    assert v["valid"] is False, "作废证不得被证面读口标成有效"

    a = by_no["RC-F15-B-ALIVE"]
    assert a["status"] == "正式" and a["valid"] is True


def test_b2_active_formal_set_excludes_voided_cert(release_book):
    """乙：正式集合活证读口只返回 status=正式；废证从有效证列表消失。"""
    active = release_svc.list_active_formal(BOX)
    nos = {c["cert_no"] for c in active}
    assert "RC-F15-B-ALIVE" in nos
    assert "RC-F15-B-VOID" not in nos, "放行页活证栏仍把被废证显示为有效"

    got = release_svc.get_live_formal_by_cert_no("RC-F15-B-VOID", BOX)
    assert got is None, "按证号取活证不得取回作废证"
    got_alive = release_svc.get_live_formal_by_cert_no("RC-F15-B-ALIVE", BOX)
    assert got_alive is not None and got_alive["valid"] is True


def test_b3_list_items_payload_carries_authoritative_valid_flag(release_book):
    """列表载荷（/api/releases 经 svc.list_items）每行带权威 valid 标志。"""
    rows = {r["cert_no"]: r for r in release_svc.list_items(500)}
    assert rows["RC-F15-B-VOID"]["valid"] is False
    assert rows["RC-F15-B-ALIVE"]["valid"] is True


def test_b4_release_page_reads_authoritative_active_endpoint():
    """乙-页面：放行页挂『有效正式证』面板并改读 /api/releases/active-formal，
    渲染以 status/valid 为准，不再把废证糊进有效栏。"""
    frontend = Path(__file__).resolve().parents[1] / "frontend"
    html = (frontend / "releases.html").read_text(encoding="utf-8")
    js = (frontend / "js" / "pages" / "releases.js").read_text(encoding="utf-8")

    assert "/api/releases/active-formal" in js
    assert "active-formal" in html
    assert "valid" in js
    # 关键：渲染有效标记必须依据权威 valid / status，而不是证类 cert_kind
    assert "cert_kind ===" not in js and "cert_kind===" not in js
    assert "status" in js


def test_b5_api_active_formal_endpoint_shape(release_book):
    """服务层读口返回可直接给页面的证面条目（字段齐全、中文状态可读）。"""
    items = release_svc.list_active_formal(BOX)
    assert items and all(c["status"] == "正式" for c in items)
    for c in items:
        assert c["valid"] is True
        assert c["cert_no"] and c["box_code"] == BOX
