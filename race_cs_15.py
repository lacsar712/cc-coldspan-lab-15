#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""race_cs_15 · coldspan-15 争用复现/验收脚本（并发双请求）。

场景：肥冷袋25 的交班贯验已通过，贯验席与放行席同时回写同一个证号
RC-F15-25（证号各写一次）。验收：
  1) 被点中的目标证 RC-F15-25 仍为「正式」；
  2) 同箱第二张证 RC-F15-25B 不被串废；
  3) 两次回写各封一条冷链快照，影子对账 clean；
  4) 放行页权威活证读口仍能读到两张正式证。

两种形态：
  python race_cs_15.py --mode inproc              # 进程内双线程直打 survey_svc
  python race_cs_15.py --mode http --base URL     # 双 HTTP 请求打正在运行的服务
                                                  # （默认 http://127.0.0.1:13100）

退出码 0 = 争用下无串废；1 = 复现串废或对账不平。
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import threading
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

BOX = "肥冷袋25"
CERT_NO = "RC-F15-25"
SECOND_CERT_NO = "RC-F15-25B"
SURVEY_NO = "SV-F15-RACE-25"
BACKEND = Path(__file__).resolve().parent / "backend"


def _report(title: str, ok: bool, lines: list[str]) -> int:
    print("=" * 72)
    print(f"race_cs_15 :: {title}")
    print("-" * 72)
    for line in lines:
        print(line)
    print("-" * 72)
    print("RESULT:", "PASS · 同一证号两席并发未串废" if ok else "FAIL · 发生串废/对账不平")
    print("=" * 72)
    return 0 if ok else 1


# ---------------------------------------------------------------------------
# 形态一：进程内并发双请求（直接调用 survey_svc 回写写口）
# ---------------------------------------------------------------------------
def run_inproc(data_dir: str | None) -> int:
    data_dir = data_dir or tempfile.mkdtemp(prefix="cs15-race-inproc-")
    os.environ["COLDSPAN_DATA"] = data_dir
    sys.path.insert(0, str(BACKEND))

    import db  # noqa: E402
    db.DATA_DIR = Path(data_dir)
    db.DB_PATH = Path(data_dir) / "coldspan.sqlite3"
    db.ensure_db()

    from services import release_svc, survey_svc  # noqa: E402

    existing_survey = survey_svc.list_items(500)
    if not any(s.get("survey_no") == SURVEY_NO for s in existing_survey):
        survey_svc.create_item(
            {"survey_no": SURVEY_NO, "box_code": BOX, "kit_light": "齐套", "status": "已贯验"},
            "race-setup",
        )
    existing_certs = {c["cert_no"]: c for c in release_svc.list_items(500)}
    if CERT_NO not in existing_certs:
        release_svc.create_item(
            {"cert_no": CERT_NO, "box_code": BOX, "cert_kind": "正式", "status": "正式"},
            "race-setup",
        )
    if SECOND_CERT_NO not in existing_certs:
        release_svc.create_item(
            {"cert_no": SECOND_CERT_NO, "box_code": BOX, "cert_kind": "正式", "status": "正式"},
            "race-setup",
        )

    barrier = threading.Barrier(2)
    outcomes: list[dict] = []
    errors: list[BaseException] = []

    def seat(name: str, request_id: str) -> None:
        barrier.wait(timeout=15)
        try:
            outcomes.append(
                survey_svc.writeback_cert(
                    box_code=BOX, cert_no=CERT_NO, actor=name, seat=name,
                    request_id=request_id,
                )
            )
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)

    t1 = threading.Thread(target=seat, args=("贯验席", "RACE-INPROC-SURVEY"))
    t2 = threading.Thread(target=seat, args=("放行席", "RACE-INPROC-RELEASE"))
    t1.start(); t2.start()
    t1.join(timeout=30); t2.join(timeout=30)

    target = release_svc.list_cert_faces(BOX)
    by_no = {c["cert_no"]: c for c in target}
    rec = survey_svc.reconcile_shadow(BOX)

    lines = [
        f"数据目录: {data_dir}",
        f"并发回写完成: {len(outcomes)}/2；异常: {[repr(e) for e in errors]}",
        f"目标证 {CERT_NO}: status={by_no.get(CERT_NO, {}).get('status')} valid={by_no.get(CERT_NO, {}).get('valid')}",
        f"第二张证 {SECOND_CERT_NO}: status={by_no.get(SECOND_CERT_NO, {}).get('status')} valid={by_no.get(SECOND_CERT_NO, {}).get('valid')}",
        f"快照数: {rec['snapshots']}；影子目标: {[t['cert_no'] for t in rec['shadow_targets']]}",
        f"cross_voided={rec['cross_voided']}；mismatches={rec['mismatches']}；clean={rec['clean']}",
    ]
    ok = (
        not errors and len(outcomes) == 2
        and by_no.get(CERT_NO, {}).get("status") == "正式"
        and by_no.get(SECOND_CERT_NO, {}).get("status") == "正式"
        and rec["clean"] and not rec["cross_voided"]
    )
    return _report("inproc 双线程同证号回写", ok, lines)


# ---------------------------------------------------------------------------
# 形态二：HTTP 并发双请求（打真实 Litestar 服务）
# ---------------------------------------------------------------------------
def _http(method: str, url: str, payload: dict | None = None, cookie: str | None = None):
    body = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(url, data=body, method=method)
    req.add_header("Content-Type", "application/json")
    if cookie:
        req.add_header("Cookie", cookie)
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            raw = resp.read().decode("utf-8")
            set_cookies = resp.headers.get_all("Set-Cookie") or []
            return resp.status, json.loads(raw) if raw else {}, set_cookies
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", "replace")
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            data = {"detail": raw}
        return e.code, data, e.headers.get_all("Set-Cookie") or []


def run_http(base: str) -> int:
    base = base.rstrip("/")
    status, login, cookies = _http("POST", f"{base}/api/login",
                                   {"username": "dispatcher", "password": "coldspan"})
    if not (200 <= status < 300) or not login.get("ok"):
        return _report("HTTP 登录", False, [f"登录失败 status={status} body={login}"])
    cookie = ""
    for c in cookies:
        if c.startswith("coldspan_session="):
            cookie = c.split(";", 1)[0]
            break
    if not cookie:
        return _report("HTTP 会话", False, ["未取得 coldspan_session cookie"])

    # 夹具（幂等：已存在则忽略 400）
    _http("POST", f"{base}/api/surveys",
          {"survey_no": SURVEY_NO, "box_code": BOX, "kit_light": "齐套", "status": "已贯验"}, cookie)
    for no in (CERT_NO, SECOND_CERT_NO):
        _http("POST", f"{base}/api/releases",
              {"cert_no": no, "box_code": BOX, "cert_kind": "正式", "status": "正式"}, cookie)

    barrier = threading.Barrier(2)
    responses: list[tuple[int, dict]] = []
    errors: list[BaseException] = []

    def seat(name: str, request_id: str) -> None:
        barrier.wait(timeout=15)
        try:
            st, data, _sc = _http(
                "POST", f"{base}/api/f15/writeback",
                {"box_code": BOX, "cert_no": CERT_NO, "seat": name, "request_id": request_id},
                cookie,
            )
            responses.append((st, data))
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)

    t1 = threading.Thread(target=seat, args=("贯验席", "RACE-HTTP-SURVEY"))
    t2 = threading.Thread(target=seat, args=("放行席", "RACE-HTTP-RELEASE"))
    t1.start(); t2.start()
    t1.join(timeout=40); t2.join(timeout=40)

    st_list, rel, _ = _http("GET", f"{base}/api/releases?limit=500", cookie=cookie)
    st_active, active, _ = _http("GET", f"{base}/api/releases/active-formal?box_code={urllib.parse.quote(BOX)}", cookie=cookie)
    st_rec, rec, _ = _http("GET", f"{base}/api/f15/reconcile?box_code={urllib.parse.quote(BOX)}", cookie=cookie)

    cert_rows = {c["cert_no"]: c for c in rel.get("items", []) if c.get("box_code") == BOX}
    active_nos = {c["cert_no"] for c in active.get("items", [])}
    rec = rec if st_rec == 200 else {}

    lines = [
        f"base={base}",
        f"双请求 HTTP 状态: {[s for s, _ in responses]}；异常: {[repr(e) for e in errors]}",
        f"回写裁决: {[(d.get('rejected'), str(d.get('reason') or '')[:42]) for _, d in responses]}",
        f"证列表状态: { {no: cert_rows.get(no, {}).get('status') for no in (CERT_NO, SECOND_CERT_NO)} }",
        f"权威活证读口 active-formal: {sorted(active_nos)} (http={st_active})",
        f"对账 clean={rec.get('clean')} cross_voided={rec.get('cross_voided')} mismatches={rec.get('mismatches')} (http={st_rec})",
    ]
    ok = (
        not errors and len(responses) == 2 and all(200 <= s < 300 for s, _ in responses)
        and cert_rows.get(CERT_NO, {}).get("status") == "正式"
        and cert_rows.get(SECOND_CERT_NO, {}).get("status") == "正式"
        and CERT_NO in active_nos and SECOND_CERT_NO in active_nos
        and rec.get("clean") is True and not rec.get("cross_voided")
    )
    return _report("HTTP 双请求同证号回写", ok, lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="coldspan-15 并发双请求 race 脚本")
    parser.add_argument("--mode", choices=["inproc", "http"], default="http")
    parser.add_argument("--base", default="http://127.0.0.1:13100", help="HTTP 模式服务地址")
    parser.add_argument("--data", default=None, help="inproc 模式 COLDSPAN_DATA 目录")
    args = parser.parse_args()
    if args.mode == "inproc":
        return run_inproc(args.data)
    return run_http(args.base)


if __name__ == "__main__":
    raise SystemExit(main())
