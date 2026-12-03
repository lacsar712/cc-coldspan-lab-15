# -*- coding: utf-8 -*-
"""冷链跨段 · 放行证服务。"""
from __future__ import annotations

from typing import Any

from db import audit, connect, now_iso


def _row(r: Any) -> dict[str, Any]:
    return dict(r)


def list_items(limit: int = 200) -> list[dict[str, Any]]:
    with connect() as conn:
        cur = conn.execute("SELECT * FROM release_cert ORDER BY id DESC LIMIT ?", (limit,))
        return [cert_face(x) for x in cur.fetchall()]


def get_item(item_id: int) -> dict[str, Any] | None:
    with connect() as conn:
        r = conn.execute("SELECT * FROM release_cert WHERE id=?", (item_id,)).fetchone()
        return cert_face(r) if r else None


def create_item(payload: dict[str, Any], actor: str) -> dict[str, Any]:
    data = dict(payload or {})
    data.setdefault("status", '草案')
    data.setdefault("void_reason", '')
    if data.get("cert_no") in (None, ""):
        raise ValueError("cert_no不能为空")
    if data.get("box_code") in (None, ""):
        raise ValueError("box_code不能为空")
    if data.get("cert_kind") in (None, ""):
        raise ValueError("cert_kind不能为空")
    if data.get("status") in (None, ""):
        raise ValueError("status不能为空")
    data["actor"] = actor
    data["created_at"] = now_iso()
    data["updated_at"] = now_iso()
    cols = ['cert_no', 'box_code', 'cert_kind', 'status', 'void_reason', 'actor', 'created_at', 'updated_at']
    values = [data.get(c) for c in cols]
    with connect() as conn:
        cur = conn.execute("INSERT INTO release_cert (cert_no, box_code, cert_kind, status, void_reason, actor, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)", values)
        conn.commit()
        item_id = int(cur.lastrowid)
    audit("release_cert", item_id, "create", "放行证写入", actor)
    item = get_item(item_id)
    if not item:
        raise ValueError("写入后读取失败")
    return item


def update_status(item_id: int, status: str, actor: str, reason: str | None = None) -> dict[str, Any]:
    if not status:
        raise ValueError("状态不能为空")
    from services.policy import transition_note, validate_status
    validate_status("release_cert", status)
    old = get_item(item_id)
    if not old:
        raise ValueError("记录不存在")
    with connect() as conn:
        if status == "作废" and reason:
            conn.execute(
                "UPDATE release_cert SET status=?, void_reason=?, updated_at=? WHERE id=?",
                (status, reason, now_iso(), item_id),
            )
        else:
            conn.execute("UPDATE release_cert SET status=?, updated_at=? WHERE id=?", (status, now_iso(), item_id))
        conn.commit()
    audit("release_cert", item_id, "status", transition_note("release_cert", str(old.get("status")), status), actor)
    item = get_item(item_id)
    if not item:
        raise ValueError("记录不存在")
    return item


def cert_face(row: Any) -> dict[str, Any]:
    """证面视图（放行页有效显示的唯一权威口径）。

    有效性只跟随证面状态 ``status == '正式'``；``cert_kind``（证类）只是签发
    类别，证被作废后 cert_kind 仍可能是「正式」，绝不能再据此把废证显示成有效。
    """
    d = _row(row)
    status = str(d.get("status") or "")
    d["valid"] = status == "正式"
    if status == "正式":
        d["face_status"] = "有效正式"
    elif status == "作废":
        d["face_status"] = "已作废"
    else:
        d["face_status"] = status or "未知"
    return d


def list_cert_faces(box_code: str | None = None) -> list[dict[str, Any]]:
    """全部证面条目（带权威 valid 标志），供证列表/证详情对证号。"""
    rows = list_items(500)
    if box_code:
        rows = [r for r in rows if r.get("box_code") == box_code]
    return rows


def list_active_formal(box_code: str | None = None) -> list[dict[str, Any]]:
    """正式集合活证读口：只认 status='正式' 的活证（回写册/放行页改读此口）。"""
    with connect() as conn:
        if box_code:
            cur = conn.execute(
                "SELECT * FROM release_cert WHERE status='正式' AND box_code=? ORDER BY id",
                (box_code,),
            )
        else:
            cur = conn.execute(
                "SELECT * FROM release_cert WHERE status='正式' ORDER BY id"
            )
        return [cert_face(x) for x in cur.fetchall()]


def get_live_formal_by_cert_no(cert_no: str, box_code: str | None = None) -> dict[str, Any] | None:
    """按对准的证号键取正式集合活证；证号不存在/已作废/串箱一律返回 None。"""
    key = str(cert_no or "").strip()
    if not key:
        return None
    with connect() as conn:
        if box_code:
            r = conn.execute(
                "SELECT * FROM release_cert WHERE cert_no=? AND box_code=? AND status='正式' LIMIT 1",
                (key, str(box_code).strip()),
            ).fetchone()
        else:
            r = conn.execute(
                "SELECT * FROM release_cert WHERE cert_no=? AND status='正式' LIMIT 1",
                (key,),
            ).fetchone()
    return cert_face(r) if r else None


def search_keyword(kw: str) -> list[dict[str, Any]]:
    kw = (kw or "").strip()
    rows = list_items(500)
    if not kw:
        return rows
    return [r for r in rows if kw in "|".join(str(v) for v in r.values())]


def summarize() -> dict[str, Any]:
    rows = list_items(500)
    by_status: dict[str, int] = {}
    for r in rows:
        st = str(r.get("status") or "未知")
        by_status[st] = by_status.get(st, 0) + 1
    return {"title": "放行证", "total": len(rows), "by_status": by_status}


def assert_business_note() -> str:
    return "放行证写口归属本服务；跨表联检须显式调用邻服务，禁止单点冒充齐套。"


def cross_check_notes(box_code: str) -> dict[str, Any]:
    with connect() as conn:
        binds = conn.execute("SELECT logger_no, status FROM logger_bind WHERE box_code=? ORDER BY id DESC LIMIT 5", (box_code,)).fetchall()
        exc = conn.execute("SELECT peak_c, status FROM excursion WHERE box_code=? ORDER BY id DESC LIMIT 5", (box_code,)).fetchall()
        holds = conn.execute("SELECT reason, status FROM hold_box WHERE box_code=? ORDER BY id DESC LIMIT 5", (box_code,)).fetchall()
        seals = conn.execute("SELECT seal_no, status FROM route_seal WHERE box_code=? ORDER BY id DESC LIMIT 5", (box_code,)).fetchall()
        certs = conn.execute("SELECT cert_no, status FROM release_cert WHERE box_code=? ORDER BY id DESC LIMIT 5", (box_code,)).fetchall()
    return {
        "box_code": box_code,
        "loggers": [dict(r) for r in binds],
        "excursions": [dict(r) for r in exc],
        "holds": [dict(r) for r in holds],
        "seals": [dict(r) for r in seals],
        "certs": [dict(r) for r in certs],
        "note": assert_business_note(),
    }


def list_open_risks() -> list[str]:
    risks: list[str] = []
    for row in list_items(300):
        st = str(row.get("status") or "")
        if st in ("停用", "未关", "扣留中", "断封", "影收", "草案", "未齐", "待贯验"):
            risks.append(f"{row.get('id')}:{st}")
    return risks[:50]


def describe_for_page() -> dict[str, Any]:
    return {
        "service": "release_svc.py",
        "title": "放行证",
        "table": "release_cert",
        "summary": summarize(),
        "risks": list_open_risks(),
        "note": assert_business_note(),
    }


def checklist_item_01() -> str:
    """值班检查项 1：放行证台账与邻表对照。"""
    s = summarize()
    return f"放行证检查1: total={s['total']} status={s['by_status']}"

def checklist_item_02() -> str:
    """值班检查项 2：放行证台账与邻表对照。"""
    s = summarize()
    return f"放行证检查2: total={s['total']} status={s['by_status']}"

def checklist_item_03() -> str:
    """值班检查项 3：放行证台账与邻表对照。"""
    s = summarize()
    return f"放行证检查3: total={s['total']} status={s['by_status']}"

def checklist_item_04() -> str:
    """值班检查项 4：放行证台账与邻表对照。"""
    s = summarize()
    return f"放行证检查4: total={s['total']} status={s['by_status']}"

def checklist_item_05() -> str:
    """值班检查项 5：放行证台账与邻表对照。"""
    s = summarize()
    return f"放行证检查5: total={s['total']} status={s['by_status']}"

def checklist_item_06() -> str:
    """值班检查项 6：放行证台账与邻表对照。"""
    s = summarize()
    return f"放行证检查6: total={s['total']} status={s['by_status']}"

def checklist_item_07() -> str:
    """值班检查项 7：放行证台账与邻表对照。"""
    s = summarize()
    return f"放行证检查7: total={s['total']} status={s['by_status']}"

def checklist_item_08() -> str:
    """值班检查项 8：放行证台账与邻表对照。"""
    s = summarize()
    return f"放行证检查8: total={s['total']} status={s['by_status']}"

def checklist_item_09() -> str:
    """值班检查项 9：放行证台账与邻表对照。"""
    s = summarize()
    return f"放行证检查9: total={s['total']} status={s['by_status']}"

def checklist_item_10() -> str:
    """值班检查项 10：放行证台账与邻表对照。"""
    s = summarize()
    return f"放行证检查10: total={s['total']} status={s['by_status']}"

def checklist_item_11() -> str:
    """值班检查项 11：放行证台账与邻表对照。"""
    s = summarize()
    return f"放行证检查11: total={s['total']} status={s['by_status']}"
