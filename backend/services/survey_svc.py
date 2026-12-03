# -*- coding: utf-8 -*-
"""冷链跨段 · 交班贯验服务。"""
from __future__ import annotations

from typing import Any

from db import audit, connect, now_iso


def _row(r: Any) -> dict[str, Any]:
    return dict(r)


def list_items(limit: int = 200) -> list[dict[str, Any]]:
    with connect() as conn:
        cur = conn.execute("SELECT * FROM handoff_survey ORDER BY id DESC LIMIT ?", (limit,))
        return [_row(x) for x in cur.fetchall()]


def get_item(item_id: int) -> dict[str, Any] | None:
    with connect() as conn:
        r = conn.execute("SELECT * FROM handoff_survey WHERE id=?", (item_id,)).fetchone()
        return _row(r) if r else None


def create_item(payload: dict[str, Any], actor: str) -> dict[str, Any]:
    data = dict(payload or {})
    data.setdefault("kit_light", '未齐')
    data.setdefault("status", '待贯验')
    if data.get("survey_no") in (None, ""):
        raise ValueError("survey_no不能为空")
    if data.get("box_code") in (None, ""):
        raise ValueError("box_code不能为空")
    if data.get("kit_light") in (None, ""):
        raise ValueError("kit_light不能为空")
    if data.get("status") in (None, ""):
        raise ValueError("status不能为空")
    from services.policy import validate_kit_light, validate_status

    validate_kit_light(str(data["kit_light"]))
    validate_status("handoff_survey", str(data["status"]))
    data["actor"] = actor
    data["created_at"] = now_iso()
    data["updated_at"] = now_iso()
    cols = ['survey_no', 'box_code', 'kit_light', 'status', 'actor', 'created_at', 'updated_at']
    values = [data.get(c) for c in cols]
    with connect() as conn:
        cur = conn.execute("INSERT INTO handoff_survey (survey_no, box_code, kit_light, status, actor, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?)", values)
        conn.commit()
        item_id = int(cur.lastrowid)
    audit("handoff_survey", item_id, "create", "交班贯验写入", actor)
    item = get_item(item_id)
    if not item:
        raise ValueError("写入后读取失败")
    return item


def update_status(item_id: int, status: str, actor: str) -> dict[str, Any]:
    if not status:
        raise ValueError("状态不能为空")
    from services.policy import transition_note, validate_status
    validate_status("handoff_survey", status)
    old = get_item(item_id)
    if not old:
        raise ValueError("记录不存在")
    with connect() as conn:
        conn.execute("UPDATE handoff_survey SET status=?, updated_at=? WHERE id=?", (status, now_iso(), item_id))
        conn.commit()
    audit("handoff_survey", item_id, "status", transition_note("handoff_survey", str(old.get("status")), status), actor)
    item = get_item(item_id)
    if not item:
        raise ValueError("记录不存在")
    return item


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
    return {"title": "交班贯验", "total": len(rows), "by_status": by_status}


def assert_business_note() -> str:
    return "交班贯验写口归属本服务；跨表联检须显式调用邻服务，禁止单点冒充齐套。"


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
        "service": "survey_svc.py",
        "title": "交班贯验",
        "table": "handoff_survey",
        "summary": summarize(),
        "risks": list_open_risks(),
        "note": assert_business_note(),
    }


def checklist_item_01() -> str:
    """值班检查项 1：交班贯验台账与邻表对照。"""
    s = summarize()
    return f"交班贯验检查1: total={s['total']} status={s['by_status']}"

def checklist_item_02() -> str:
    """值班检查项 2：交班贯验台账与邻表对照。"""
    s = summarize()
    return f"交班贯验检查2: total={s['total']} status={s['by_status']}"

def checklist_item_03() -> str:
    """值班检查项 3：交班贯验台账与邻表对照。"""
    s = summarize()
    return f"交班贯验检查3: total={s['total']} status={s['by_status']}"

def checklist_item_04() -> str:
    """值班检查项 4：交班贯验台账与邻表对照。"""
    s = summarize()
    return f"交班贯验检查4: total={s['total']} status={s['by_status']}"

def checklist_item_05() -> str:
    """值班检查项 5：交班贯验台账与邻表对照。"""
    s = summarize()
    return f"交班贯验检查5: total={s['total']} status={s['by_status']}"

def checklist_item_06() -> str:
    """值班检查项 6：交班贯验台账与邻表对照。"""
    s = summarize()
    return f"交班贯验检查6: total={s['total']} status={s['by_status']}"

def checklist_item_07() -> str:
    """值班检查项 7：交班贯验台账与邻表对照。"""
    s = summarize()
    return f"交班贯验检查7: total={s['total']} status={s['by_status']}"

def checklist_item_08() -> str:
    """值班检查项 8：交班贯验台账与邻表对照。"""
    s = summarize()
    return f"交班贯验检查8: total={s['total']} status={s['by_status']}"

def checklist_item_09() -> str:
    """值班检查项 9：交班贯验台账与邻表对照。"""
    s = summarize()
    return f"交班贯验检查9: total={s['total']} status={s['by_status']}"

def checklist_item_10() -> str:
    """值班检查项 10：交班贯验台账与邻表对照。"""
    s = summarize()
    return f"交班贯验检查10: total={s['total']} status={s['by_status']}"

def checklist_item_11() -> str:
    """值班检查项 11：交班贯验台账与邻表对照。"""
    s = summarize()
    return f"交班贯验检查11: total={s['total']} status={s['by_status']}"

# -*- coding: utf-8 -*-
# ===========================================================================
# f15 · 贯验通过后证号回写（修复后的工程形态：快照封键 + 拦废拒因回刷 +
# 中转旁路账册双轨 + 旁路指纹集活证对账 + seal_svc 证号锁）。
#
# 不变量：本回写口永远不把 release_cert 的有效正式证改成「作废」。
# 对准的 cert_no 键先经 release_svc 正式集合活证读口认键，再封进
# cs_f15_cold_snapshot；同事务双写正式轨/旁路轨账册与指纹集；
# 若被点中的是仍有效的正式证，废证动作被拦，中文拒因写回 handoff_survey
# 详情（writeback_reject_reason）。同箱其余证只作「串废影子」入旁路账册。
# ===========================================================================
import hashlib
import uuid

from services import release_svc, seal_svc


F15_GUARD_REASON_LIVE_FORMAL = (
    "贯验已通过，但回写证号 {cert_no} 对准的是箱 {box_code} 仍有效的正式放行证"
    "（证 id={cert_id}，状态=正式）；回写席只封键落账、登记证号，不得作废有效正式证，"
    "本次废证动作已拦回。"
)
F15_REASON_MISALIGNED = (
    "证号外键串号：证号 {cert_no} 未对准箱 {box_code} 的证册活证"
    "（证号不存在或属于其他箱）；已拒回刷并封冷链快照，禁止按箱模糊作废。"
)
F15_REASON_ALREADY_VOID = (
    "证号 {cert_no} 对应放行证（id={cert_id}）已是作废状态，回写不对废证落印。"
)
F15_REASON_NON_FORMAL = (
    "证号 {cert_no} 对应证（id={cert_id}）当前状态为「{status}」，"
    "非有效正式放行证，回写不落地废证。"
)


def _cert_fingerprint(cert: dict[str, Any]) -> str:
    """证面指纹：证号 + 箱号 + 主键 + 当前状态的规范哈希（取前 32 位）。"""
    canon = "|".join(
        str(cert.get(k) if cert.get(k) is not None else "")
        for k in ("cert_no", "box_code", "id", "status")
    )
    return hashlib.sha256(canon.encode("utf-8")).hexdigest()[:32]


def _latest_survey(box_code: str) -> dict[str, Any] | None:
    with connect() as conn:
        r = conn.execute(
            "SELECT * FROM handoff_survey WHERE box_code=? ORDER BY id DESC LIMIT 1",
            (box_code,),
        ).fetchone()
    return _row(r) if r else None


def _insert_snapshot(
    conn: Any,
    *,
    box_code: str,
    survey_id: int | None,
    survey_no: str | None,
    cert_no: str,
    cert_row_id: int | None,
    fingerprint: str | None,
    seat: str,
    actor: str,
    request_id: str,
    outcome: str,
    reject_reason: str | None,
    now: str,
) -> int:
    cur = conn.execute(
        """
        INSERT INTO cs_f15_cold_snapshot
            (box_code, survey_id, survey_no, cert_no, cert_row_id, cert_fingerprint,
             seat, actor, request_id, outcome, reject_reason, created_at, updated_at)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)
        """,
        (
            box_code, survey_id, survey_no, cert_no, cert_row_id, fingerprint,
            seat, actor, request_id, outcome, reject_reason, now, now,
        ),
    )
    return int(cur.lastrowid)


def _insert_ledger(
    conn: Any,
    *,
    track: str,
    op: str,
    outcome: str,
    snapshot_id: int | None,
    box_code: str,
    cert_no: str,
    cert_row_id: int | None,
    fingerprint: str | None,
    reason: str | None,
    actor: str,
    seat: str,
    request_id: str,
    now: str,
) -> int:
    cur = conn.execute(
        """
        INSERT INTO cs_f15_writeback_ledger
            (track, op, outcome, snapshot_id, box_code, cert_no, cert_row_id,
             fingerprint, reason, actor, seat, request_id, created_at)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)
        """,
        (
            track, op, outcome, snapshot_id, box_code, cert_no, cert_row_id,
            fingerprint, reason, actor, seat, request_id, now,
        ),
    )
    return int(cur.lastrowid)


def _upsert_fingerprint(
    conn: Any,
    *,
    fingerprint: str,
    box_code: str,
    cert_no: str,
    cert_row_id: int,
    cert_status: str,
    now: str,
) -> None:
    conn.execute(
        """
        INSERT INTO cs_f15_fingerprint_set
            (fingerprint, box_code, cert_no, cert_row_id, cert_status,
             hit_count, first_seen_at, last_seen_at)
        VALUES (?,?,?,?,?,1,?,?)
        ON CONFLICT(fingerprint) DO UPDATE SET
            hit_count = hit_count + 1,
            last_seen_at = excluded.last_seen_at,
            cert_status = excluded.cert_status,
            box_code = excluded.box_code,
            cert_no = excluded.cert_no,
            cert_row_id = excluded.cert_row_id
        """,
        (fingerprint, box_code, cert_no, cert_row_id, cert_status, now, now),
    )


def _write_survey_note(
    conn: Any, survey_id: int, cert_no: str, now: str, reject_reason: str | None
) -> None:
    conn.execute(
        """
        UPDATE handoff_survey
           SET writeback_cert_no=?, writeback_at=?, writeback_reject_reason=?,
               updated_at=?
         WHERE id=?
        """,
        (cert_no, now, reject_reason, now, survey_id),
    )


def get_snapshot(snapshot_id: int) -> dict[str, Any] | None:
    with connect() as conn:
        r = conn.execute(
            "SELECT * FROM cs_f15_cold_snapshot WHERE id=?", (snapshot_id,)
        ).fetchone()
    return _row(r) if r else None


def list_ledger_by_request(request_id: str) -> list[dict[str, Any]]:
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM cs_f15_writeback_ledger WHERE request_id=? ORDER BY id",
            (request_id,),
        ).fetchall()
    return [_row(r) for r in rows]


def reconcile_shadow(box_code: str | None = None) -> dict[str, Any]:
    """同事务双写后的影子对账：旁路账册/指纹集 联查 正式证活证表。

    - shadow_targets：旁路轨登记的串废影子（同箱邻证）及其当前证面状态；
    - cross_voided：影子目标中当前已是「作废」的证（任何回写口都不该造成）；
    - mismatches：账册指向的证行缺失、证号/箱号身份漂移或指纹对不上。
    """
    with connect() as conn:
        if box_code:
            ledger_rows = conn.execute(
                "SELECT * FROM cs_f15_writeback_ledger WHERE track='shadow' AND box_code=? ORDER BY id",
                (box_code,),
            ).fetchall()
            snapshots = conn.execute(
                "SELECT * FROM cs_f15_cold_snapshot WHERE box_code=? ORDER BY id",
                (box_code,),
            ).fetchall()
            fingerprints = conn.execute(
                "SELECT * FROM cs_f15_fingerprint_set WHERE box_code=? ORDER BY last_seen_at",
                (box_code,),
            ).fetchall()
        else:
            ledger_rows = conn.execute(
                "SELECT * FROM cs_f15_writeback_ledger WHERE track='shadow' ORDER BY id"
            ).fetchall()
            snapshots = conn.execute(
                "SELECT * FROM cs_f15_cold_snapshot ORDER BY id"
            ).fetchall()
            fingerprints = conn.execute(
                "SELECT * FROM cs_f15_fingerprint_set ORDER BY last_seen_at"
            ).fetchall()

        shadow_targets: list[dict[str, Any]] = []
        cross_voided: list[str] = []
        mismatches: list[str] = []
        seen_rows: set[int] = set()
        for lr in ledger_rows:
            ld = _row(lr)
            rid = ld.get("cert_row_id")
            if rid is None:
                continue
            if rid in seen_rows:
                continue
            seen_rows.add(int(rid))
            cert = conn.execute(
                "SELECT * FROM release_cert WHERE id=?", (rid,)
            ).fetchone()
            if cert is None:
                mismatches.append(f"影子账册#{ld['id']} 指向的证 id={rid} 已不存在")
                continue
            cd = _row(cert)
            fp_now = _cert_fingerprint(cd)
            fp_match = bool(ld.get("fingerprint")) and ld["fingerprint"] == fp_now
            if cd.get("cert_no") != ld.get("cert_no") or cd.get("box_code") != ld.get("box_code"):
                mismatches.append(
                    f"影子账册#{ld['id']} 身份漂移：账册 {ld.get('cert_no')}/{ld.get('box_code')} "
                    f"≠ 证册 {cd.get('cert_no')}/{cd.get('box_code')}"
                )
            if not fp_match:
                mismatches.append(f"影子证 {ld.get('cert_no')} 指纹与当前证面不一致")
            target = {
                "ledger_id": ld["id"],
                "cert_no": cd.get("cert_no"),
                "cert_row_id": rid,
                "box_code": cd.get("box_code"),
                "current_status": cd.get("status"),
                "ledger_outcome": ld.get("outcome"),
                "fingerprint_match": fp_match,
            }
            shadow_targets.append(target)
            if cd.get("status") == "作废":
                cross_voided.append(str(cd.get("cert_no")))

        # 正轨快照钉住的主证也必须仍在正式集合（拦废生效的直接证据）
        pinned_live: list[str] = []
        for sp in snapshots:
            sd = _row(sp)
            rid = sd.get("cert_row_id")
            if rid is None or sd.get("outcome") == "rejected":
                continue
            cert = conn.execute("SELECT status, cert_no FROM release_cert WHERE id=?", (rid,)).fetchone()
            if cert is None:
                mismatches.append(f"快照#{sd['id']} 钉住的证 id={rid} 已不存在")
            elif cert["status"] == "正式":
                pinned_live.append(str(cert["cert_no"]))

    return {
        "box_code": box_code,
        "snapshots": len(snapshots),
        "fingerprints": len(fingerprints),
        "shadow_targets": shadow_targets,
        "pinned_live_formal": sorted(set(pinned_live)),
        "cross_voided": sorted(set(cross_voided)),
        "mismatches": mismatches,
        "clean": not mismatches and not cross_voided,
        "note": "同事务双写两轨；影子只对账不回写，有效证与串废证分栏不糊",
    }


def writeback_ledger_view(box_code: str | None = None) -> dict[str, Any]:
    """回写册页读口：账册两轨 + 旁路指纹集联到的活证条 + 影子对账。"""
    with connect() as conn:
        if box_code:
            ledger = [
                _row(r)
                for r in conn.execute(
                    "SELECT * FROM cs_f15_writeback_ledger WHERE box_code=? ORDER BY id DESC",
                    (box_code,),
                ).fetchall()
            ]
            fp_live = [
                _row(r)
                for r in conn.execute(
                    """
                    SELECT f.fingerprint, f.box_code, f.cert_no, f.cert_row_id,
                           f.cert_status AS sealed_status, f.hit_count,
                           f.first_seen_at, f.last_seen_at,
                           c.status AS live_status, c.void_reason
                      FROM cs_f15_fingerprint_set f
                      LEFT JOIN release_cert c ON c.id = f.cert_row_id
                     WHERE f.box_code=?
                     ORDER BY f.last_seen_at DESC
                    """,
                    (box_code,),
                ).fetchall()
            ]
        else:
            ledger = [
                _row(r)
                for r in conn.execute(
                    "SELECT * FROM cs_f15_writeback_ledger ORDER BY id DESC"
                ).fetchall()
            ]
            fp_live = [
                _row(r)
                for r in conn.execute(
                    """
                    SELECT f.fingerprint, f.box_code, f.cert_no, f.cert_row_id,
                           f.cert_status AS sealed_status, f.hit_count,
                           f.first_seen_at, f.last_seen_at,
                           c.status AS live_status, c.void_reason
                      FROM cs_f15_fingerprint_set f
                      LEFT JOIN release_cert c ON c.id = f.cert_row_id
                     ORDER BY f.last_seen_at DESC
                    """
                ).fetchall()
            ]
    return {
        "items": ledger,
        "fingerprint_live": fp_live,
        "reconcile": reconcile_shadow(box_code),
        "note": "回写册改读旁路指纹集活证条；证面只跟随快照钉住的那一挂",
    }


def writeback_cert(
    *,
    box_code: str,
    cert_no: str,
    actor: str,
    seat: str | None = None,
    request_id: str | None = None,
    mode: str = "guard",
) -> dict[str, Any]:
    """贯验通过后的证号回写（f15 唯一回写写口，归属 survey_svc）。

    流程：确认贯验已通过 → seal_svc 证号锁按 cert_no 串行 → release_svc
    正式集合活证读口对准键 → 单事务内封冷链快照、双写正式/旁路账册与指纹集、
    把拒因回刷进贯验详情 → 提交后影子对账。永不作废有效正式证。
    """
    box = str(box_code or "").strip()
    key = str(cert_no or "").strip()
    actor = str(actor or "回写席").strip()
    seat = str(seat or actor).strip()
    if not box:
        raise ValueError("box_code不能为空")
    if not key:
        raise ValueError("cert_no不能为空")
    if mode not in ("guard", "register"):
        raise ValueError(f"未知回写模式：{mode}")
    rid = str(request_id or f"WB-{now_iso().replace('-', '').replace(':', '')}-{uuid.uuid4().hex[:8]}")

    survey = _latest_survey(box)
    if not survey:
        raise ValueError(f"箱 {box} 无交班贯验记录，禁止回写证号")
    if survey.get("status") != "已贯验":
        raise ValueError(
            f"交班贯验 {survey.get('survey_no')} 尚未通过（当前状态：{survey.get('status')}），"
            "回写席只处理贯验通过后的回写"
        )
    survey_id = int(survey["id"])
    survey_no = survey.get("survey_no")

    rejected = False
    reason: str | None = None
    pinned: dict[str, Any] | None = None
    fingerprint: str | None = None
    snapshot_id: int | None = None
    shadow: list[dict[str, Any]] = []

    # 证号锁：同一证号被贯验席/放行席同时回写时，临界区按证号串行
    with seal_svc.cert_no_locked(key, holder=f"{seat}:{actor}"):
        # 回写册改读正式集合活证外口：先经 release_svc 权威读口认键
        live_formal = release_svc.get_live_formal_by_cert_no(key, box)

        with connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                row = conn.execute(
                    "SELECT * FROM release_cert WHERE cert_no=?", (key,)
                ).fetchone()
                pinned = _row(row) if row else None
                now = now_iso()

                # —— 串键/证号不存在/串箱：拒回刷，留痕但不碰任何证 ——
                if pinned is None or str(pinned.get("box_code") or "") != box:
                    reason = F15_REASON_MISALIGNED.format(cert_no=key, box_code=box)
                    snapshot_id = _insert_snapshot(
                        conn, box_code=box, survey_id=survey_id, survey_no=survey_no,
                        cert_no=key, cert_row_id=None, fingerprint=None,
                        seat=seat, actor=actor, request_id=rid,
                        outcome="rejected", reject_reason=reason, now=now,
                    )
                    _insert_ledger(
                        conn, track="formal", op="reject_misalign", outcome="rejected",
                        snapshot_id=snapshot_id, box_code=box, cert_no=key,
                        cert_row_id=None, fingerprint=None, reason=reason,
                        actor=actor, seat=seat, request_id=rid, now=now,
                    )
                    _write_survey_note(conn, survey_id, key, now, reason)
                    conn.commit()
                    rejected = True
                else:
                    fingerprint = _cert_fingerprint(pinned)
                    cert_id = int(pinned["id"])
                    status = str(pinned.get("status") or "")

                    # —— 判定本次回写对被点中那一挂的动作 ——
                    if mode == "register":
                        rejected = False
                        reason = None
                        snap_outcome = "stamped"
                        op = "stamp_register"
                        led_outcome = "applied"
                    elif status == "正式":
                        # f15 主拦截：贯验通过后废掉仍有效的正式放行证
                        rejected = True
                        reason = F15_GUARD_REASON_LIVE_FORMAL.format(
                            cert_no=key, box_code=box, cert_id=cert_id
                        )
                        snap_outcome = "blocked"
                        op = "block_void"
                        led_outcome = "blocked"
                    elif status == "作废":
                        rejected = True
                        reason = F15_REASON_ALREADY_VOID.format(cert_no=key, cert_id=cert_id)
                        snap_outcome = "blocked"
                        op = "block_void"
                        led_outcome = "blocked"
                    else:
                        rejected = True
                        reason = F15_REASON_NON_FORMAL.format(
                            cert_no=key, cert_id=cert_id, status=status
                        )
                        snap_outcome = "rejected"
                        op = "reject_nonformal"
                        led_outcome = "rejected"

                    snapshot_id = _insert_snapshot(
                        conn, box_code=box, survey_id=survey_id, survey_no=survey_no,
                        cert_no=key, cert_row_id=cert_id, fingerprint=fingerprint,
                        seat=seat, actor=actor, request_id=rid,
                        outcome=snap_outcome, reject_reason=reason, now=now,
                    )
                    # 正式轨：被点中的那一挂（印戳/拦废都只落这条键）
                    _insert_ledger(
                        conn, track="formal", op=op, outcome=led_outcome,
                        snapshot_id=snapshot_id, box_code=box, cert_no=key,
                        cert_row_id=cert_id, fingerprint=fingerprint, reason=reason,
                        actor=actor, seat=seat, request_id=rid, now=now,
                    )
                    _upsert_fingerprint(
                        conn, fingerprint=fingerprint, box_code=box, cert_no=key,
                        cert_row_id=cert_id, cert_status=status, now=now,
                    )

                    # 旁路轨：同箱其余证 = 串废影子，另册登记 + 指纹集，绝不 UPDATE 证表
                    others = conn.execute(
                        "SELECT * FROM release_cert WHERE box_code=? AND id<>? ORDER BY id",
                        (box, cert_id),
                    ).fetchall()
                    for o in others:
                        od = _row(o)
                        ofp = _cert_fingerprint(od)
                        _insert_ledger(
                            conn, track="shadow", op="cross_void_guard",
                            outcome="shadowed", snapshot_id=snapshot_id,
                            box_code=box, cert_no=str(od.get("cert_no")),
                            cert_row_id=int(od["id"]), fingerprint=ofp,
                            reason="同箱邻证：旧按箱模糊回写的串废候选，移入中转旁路账册，证面不跟随",
                            actor=actor, seat=seat, request_id=rid, now=now,
                        )
                        _upsert_fingerprint(
                            conn, fingerprint=ofp, box_code=box,
                            cert_no=str(od.get("cert_no")), cert_row_id=int(od["id"]),
                            cert_status=str(od.get("status") or ""), now=now,
                        )
                        shadow.append({
                            "cert_no": od.get("cert_no"),
                            "cert_row_id": int(od["id"]),
                            "fingerprint": ofp,
                            "status": od.get("status"),
                        })

                    # 拒因回刷到贯验详情；登记模式则把旧拒因清空
                    if rejected:
                        _write_survey_note(conn, survey_id, key, now, reason)
                    else:
                        _write_survey_note(conn, survey_id, key, now, None)
                    conn.commit()
            except Exception:
                conn.rollback()
                raise

    audit(
        "handoff_survey", survey_id, "f15_writeback",
        f"贯验回写证号 {key}（席={seat}，人={actor}，请求={rid}）："
        f"{'拦回废证并写拒因' if rejected else '登记印戳'}；快照#{snapshot_id}；"
        f"旁路影子 {len(shadow)} 条",
        actor,
    )

    return {
        "ok": True,
        "rejected": rejected,
        "reason": reason,
        "box_code": box,
        "cert_no": key,
        "mode": mode,
        "request_id": rid,
        "seat": seat,
        "actor": actor,
        "survey": get_item(survey_id),
        "pinned_cert": pinned,
        "live_formal_read": live_formal,
        "snapshot": get_snapshot(int(snapshot_id)) if snapshot_id is not None else None,
        "fingerprint": fingerprint,
        "ledger": list_ledger_by_request(rid),
        "shadow": shadow,
        "reconcile": reconcile_shadow(box),
    }
