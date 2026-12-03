"""Telegram 取证子服务。

该进程只承载 TG 账号授权、采集封存、离线查看/导出和保存路径选择。
主站前端只负责显示与发起请求；/api/tg/*、TG 保存路径选择、设备辅助授权、
采集、封存、查询和导出全部只在本服务实现。主 API 仅提供无业务回落的网关。
"""
from __future__ import annotations

import glob
import os
import re
import subprocess
import tempfile
import time
import xml.etree.ElementTree as ET

from fastapi import Body, FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response

from apkfx.path_picker import router as path_picker_router


ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
WORK = os.environ["PACKAGETRACE_TG_DATA"]

app = FastAPI(title="包迹 TG 云取证", docs_url=None, redoc_url=None, openapi_url=None)

app.include_router(path_picker_router)


@app.get("/health")
@app.get("/api/tg/health")
def health():
    from apkfx import telegram_mgr as tm
    return {
        "ok": True,
        "service": "telegram",
        "implementation_owner": "apkfx.tg_service",
        "accounts_dir": tm.ACCOUNTS_DIR,
        "accounts": len(tm.list_accounts()),
        "jobs": len(app.state.account_pool.jobs()) if getattr(app.state,'account_pool',None) else len(tm.job_list()),
    }


@app.get("/api/tg/accounts")
def tg_list_accounts():
    from apkfx import telegram_mgr as tm
    return tm.list_accounts()


@app.get("/api/tg/cases")
def tg_list_cases():
    from apkfx import telegram_mgr as tm
    return tm.list_cases()


@app.post("/api/tg/cases")
def tg_create_case(case_id: str = Form(...), title: str = Form(""), save_path: str = Form("")):
    from apkfx import telegram_mgr as tm
    return tm.create_case(case_id, title=title, save_path=save_path)


@app.get("/api/tg/cases/{case_id}/victim-anchors")
def tg_get_victim_anchors(case_id: str):
    from apkfx import telegram_mgr as tm
    return tm.get_victim_anchors(case_id)


@app.post("/api/tg/cases/{case_id}/victim-anchors")
def tg_save_victim_anchors(case_id: str, payload: dict = Body(default_factory=dict)):
    from apkfx import telegram_mgr as tm
    return tm.save_victim_anchors(case_id, payload or {})


@app.post("/api/tg/cases/{case_id}/victim-matches")
def tg_case_victim_matches(case_id: str, payload: dict = Body(default_factory=dict)):
    from apkfx import telegram_mgr as tm
    return tm.victim_matches_for_case(case_id, payload or {})


@app.get("/api/tg/requirements")
def tg_requirements():
    from apkfx.tg_requirements import requirement_matrix
    return requirement_matrix()


@app.get("/api/tg/jobs")
def tg_list_jobs(name: str = ""):
    from apkfx import telegram_mgr as tm
    return tm.job_list(name or None)


@app.get("/api/tg/jobs/{job_id}")
def tg_job_status(job_id: str, name: str):
    from apkfx import telegram_mgr as tm
    return tm.acquisition_status(job_id)


@app.post("/api/tg/jobs/{job_id}/cancel")
def tg_job_cancel(job_id: str, name: str):
    from apkfx import telegram_mgr as tm
    return tm.acquisition_cancel(job_id)


@app.get("/api/tg/accounts/{name}/acquisitions")
def tg_account_acquisitions(name: str):
    from apkfx import telegram_mgr as tm
    return tm.acquisition_list(name)


@app.post("/api/tg/accounts/{name}/victim-matches")
def tg_account_victim_matches(name: str, payload: dict = Body(default_factory=dict)):
    from apkfx import telegram_mgr as tm
    try:
        return tm.victim_matches_for_account(name, payload or {})
    except FileNotFoundError as exc:
        raise HTTPException(404, "该账号无存档数据") from exc


@app.get("/api/tg/accounts/{name}/sensitive-findings")
def tg_account_sensitive_findings(
    name: str,
    kind: str = "all",
    q: str = "",
    acquisition_id: str = "",
    offset: int = 0,
    limit: int = 100,
):
    from apkfx import telegram_mgr as tm
    try:
        return tm.sensitive_findings_for_account(
            name, kind=kind, q=q, acquisition_id=acquisition_id,
            offset=offset, limit=limit,
        )
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(404, "该账号无存档数据") from exc


@app.get("/api/tg/accounts/{name}/sensitive-findings/export")
def tg_account_sensitive_findings_export(
    name: str,
    kind: str = "all",
    q: str = "",
    acquisition_id: str = "",
):
    from apkfx import telegram_mgr as tm
    try:
        body = tm.sensitive_findings_json(name, kind=kind, q=q, acquisition_id=acquisition_id)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(404, "该账号无存档数据") from exc
    return Response(
        content=body,
        media_type="application/json; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="tg_sensitive_findings.json"'},
    )


@app.post("/api/tg/accounts/{name}/dialogs/preview")
def tg_dialog_preview(name: str, payload: dict = Body(default_factory=dict)):
    from apkfx import telegram_mgr as tm
    try:
        return tm.dialog_preview(name, payload or {})
    except (ValueError, KeyError) as exc:
        raise HTTPException(422, str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(409, str(exc)) from exc


@app.post("/api/tg/import-tgnet")
def tg_import_tgnet(name: str = Form(...), dc_id: int = Form(...),
                    imcase: str = Form(""), tgnet_path: str = Form(""),
                    case_id: str = Form(""), save_path: str = Form("")):
    from apkfx import telegram_mgr as tm
    path = tgnet_path
    if not path and imcase:
        hits = glob.glob(os.path.join(WORK, imcase, "raw", "**", "tgnet.dat"),
                         recursive=True)
        if not hits:
            raise HTTPException(404, "该案件里没找到 tgnet.dat")
        path = hits[0]
    if not path or not os.path.isfile(path):
        raise HTTPException(400, "tgnet.dat 路径无效")
    try:
        return tm.import_from_tgnet(name, path, dc_id, case_id=case_id or imcase,
                                    save_path=save_path)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@app.post("/api/tg/import-backup")
async def tg_import_backup(name: str = Form(...), dc_id: int = Form(...),
                           file: UploadFile = File(...), case_id: str = Form(""),
                           save_path: str = Form("")):
    from apkfx import telegram_mgr as tm
    suffix = ".ab" if (file.filename or "").endswith(".ab") else ".dat"
    from .storage_manager import plain
    cache=plain(os.path.join(WORK,'temporary-cache'))
    cache.mkdir(parents=True,exist_ok=True)
    fd, tmp = tempfile.mkstemp(suffix=suffix,dir=cache)
    limit = max(1, int(os.environ.get("APKFX_TG_IMPORT_MAX_BYTES", str(2 * 1024 ** 3))))
    try:
        written = 0
        with os.fdopen(fd, "wb") as f:
            while True:
                chunk = await file.read(1024 * 1024)
                if not chunk:
                    break
                written += len(chunk)
                if written > limit:
                    raise HTTPException(413, f"取证备份超过上限 {limit} 字节")
                f.write(chunk)
            f.flush()
            os.fsync(f.fileno())
        return tm.import_from_backup(name, tmp, dc_id, case_id=case_id,
                                     save_path=save_path)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass


@app.post("/api/tg/import-key")
def tg_import_key(name: str = Form(...), dc_id: int = Form(...),
                  auth_key: str = Form(...), case_id: str = Form(""),
                  save_path: str = Form("")):
    from apkfx import telegram_mgr as tm
    try:
        return tm.import_authkey(name, dc_id, auth_key, case_id=case_id,
                                 save_path=save_path)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


def _frida_host(serial: str) -> str:
    if re.match(r"^\d+\.\d+\.\d+\.\d+:\d+$", serial):
        return f"{serial.split(':')[0]}:27042"
    subprocess.run(["adb", "-s", serial, "forward", "tcp:27042", "tcp:27042"],
                   capture_output=True)
    return "127.0.0.1:27042"


def _ensure_frida(serial: str):
    chk = subprocess.run(["adb", "-s", serial, "shell", "su", "-c",
                          "pgrep -x frida-server"], capture_output=True, text=True)
    if not chk.stdout.strip():
        try:
            from apkfx import emulator
            emulator.cmd_frida(serial)
        except Exception:
            pass
    subprocess.run(["adb", "-s", serial, "forward", "tcp:27042", "tcp:27042"],
                   capture_output=True)


def _adb(serial, *args, timeout=30):
    return subprocess.run(["adb", "-s", serial, *args],
                          capture_output=True, text=True, timeout=timeout)


@app.post("/api/tg/dump-authkey")
def tg_dump_authkey(pkg: str = Form(...), serial: str = Form(...),
                    duration: int = Form(45)):
    from apkfx.collectors import tg_authkey
    _ensure_frida(serial)
    r = tg_authkey.run(pkg, host=_frida_host(serial), duration=duration)
    return {"confirmed": r.confirmed, "candidates": r.candidates, "error": r.error}


@app.post("/api/tg/qr/start")
def tg_qr_start(name: str = Form(...), case_id: str = Form(""), save_path: str = Form("")):
    from apkfx import telegram_mgr as tm
    return tm.qr_start(name, case_id=case_id, save_path=save_path)


@app.get("/api/tg/qr/status")
def tg_qr_status(name: str):
    from apkfx import telegram_mgr as tm
    return tm.qr_status(name)


@app.post("/api/tg/qr/password")
def tg_qr_password(name: str = Form(...), password: str = Form(...)):
    from apkfx import telegram_mgr as tm
    return tm.qr_password(name, password)


@app.get("/api/tg/qr/image")
def tg_qr_image(name: str):
    from apkfx import telegram_mgr as tm
    return Response(content=tm.qr_image_png(name), media_type="image/png",
                    headers={"Cache-Control": "no-store"})


_TG_CONFIRM_WORDS = ["登录", "登 录", "确认", "确定", "授权", "允许", "接受",
                     "Log in", "Login", "LOG IN", "Accept", "Confirm", "Yes", "OK"]


@app.post("/api/tg/qr/device")
def tg_qr_device(serial: str = Form(...), name: str = Form(...),
                 pkg: str = Form("org.telegram.messenger.web"),
                 case_id: str = Form(""), save_path: str = Form("")):
    from apkfx import telegram_mgr as tm
    tm.qr_start(name, case_id=case_id, save_path=save_path)
    url = ""
    for _ in range(40):
        s = tm.qr_status(name)
        url = s.get("url") or ""
        if url or s["state"] in ("error", "done"):
            break
        time.sleep(0.3)
    if not url:
        return {"state": "error", "error": "未能生成登录二维码(Telethon连接超时)"}
    _adb(serial, "shell", "am", "start", "-a", "android.intent.action.VIEW",
         "-d", url, pkg)
    tapped = False
    for _ in range(18):
        time.sleep(1.2)
        s = tm.qr_status(name)
        if s["state"] in ("done", "need_password", "error", "expired"):
            break
        _adb(serial, "shell", "uiautomator", "dump", "/sdcard/_tgqr.xml")
        xml = _adb(serial, "shell", "cat", "/sdcard/_tgqr.xml").stdout
        try:
            root = ET.fromstring(xml)
        except Exception:
            continue
        for el in root.iter("node"):
            txt = (el.get("text", "") or "") + (el.get("content-desc", "") or "")
            if el.get("clickable") == "true" and any(w in txt for w in _TG_CONFIRM_WORDS):
                m = re.match(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]", el.get("bounds", ""))
                if m:
                    x1, y1, x2, y2 = map(int, m.groups())
                    _adb(serial, "shell", "input", "tap",
                         str((x1 + x2) // 2), str((y1 + y2) // 2))
                    tapped = True
    _adb(serial, "shell", "rm", "-f", "/sdcard/_tgqr.xml")
    f = tm.qr_status(name)
    return {"state": f["state"], "me": f.get("me"), "error": f.get("error"),
            "auto_confirmed": tapped}


@app.post("/api/tg/phone/send")
def tg_phone_send(name: str = Form(...), phone: str = Form(...),
                  case_id: str = Form(""), save_path: str = Form("")):
    from apkfx import telegram_mgr as tm
    try:
        return tm.live_send_code(name, phone, case_id=case_id, save_path=save_path)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@app.post("/api/tg/phone/verify")
def tg_phone_verify(name: str = Form(...), code: str = Form(...),
                    password: str = Form("")):
    from apkfx import telegram_mgr as tm
    return tm.live_sign_in(name, code, password)


@app.post("/api/tg/dump")
def tg_dump(name: str = Form(...), dialogs: int = Form(100), msgs: int = Form(1000),
            media: bool = Form(False), media_cap: int = Form(0),
            include_profile: bool = Form(True), include_contacts: bool = Form(True),
            include_dialogs: bool = Form(True), include_messages: bool = Form(True),
            media_types: str = Form(""), dialog_ids: str = Form(""),
            min_id: int = Form(0), date_from: str = Form(""), date_to: str = Form(""),
            dialog_workers: int = Form(2), media_workers: int = Form(4)):
    from apkfx import telegram_mgr as tm
    try:
        selection = {
            "include_profile": include_profile,
            "include_contacts": include_contacts,
            "include_dialogs": include_dialogs,
            "include_messages": include_messages,
            "media_types": [x.strip() for x in media_types.split(",") if x.strip()] if media_types else (
                ["photo", "video", "voice", "audio", "document", "sticker"] if media else []
            ),
            "dialog_limit": dialogs,
            "msg_limit": msgs,
            "media_cap": media_cap,
            "dialog_ids": [int(x) for x in dialog_ids.split(",") if x.strip().isdigit()] if dialog_ids else [],
            "min_id": min_id,
            "date_from": date_from,
            "date_to": date_to,
            "dialog_workers": dialog_workers,
            "media_workers": media_workers,
        }
        return tm.live_dump(name, selection=selection)
    except Exception as exc:
        raise HTTPException(500, str(exc)) from exc


@app.post("/api/tg/accounts/{name}/acquisitions")
def tg_start_acquisition(name: str, payload: dict = Body(default_factory=dict)):
    from apkfx import telegram_mgr as tm
    try:
        return tm.acquisition_start(name, payload or {})
    except (ValueError, KeyError) as exc:
        raise HTTPException(422, str(exc)) from exc


@app.get("/api/tg/media")
def tg_media(p: str, name: str):
    from apkfx import telegram_mgr as tm
    from apkfx.account_isolation import lookup, owned_file
    if p.startswith('official:'):
        from apkfx.official_exports import resolve_media
        real = resolve_media(p, name=name)
        if not real:
            raise HTTPException(404, '引用的附件不存在，请检查原导出目录')
        # Exported attachments can contain active HTML/SVG. Never execute them
        # under the trusted module origin; unknown formats download as files.
        import mimetypes
        mime = mimetypes.guess_type(real)[0] or 'application/octet-stream'
        safe = mime.startswith(('image/', 'audio/', 'video/')) and mime != 'image/svg+xml'
        return FileResponse(real, media_type=mime if safe else 'application/octet-stream',
                            filename=None if safe else os.path.basename(real),
                            headers={'X-Content-Type-Options': 'nosniff', 'Content-Security-Policy': "sandbox; default-src 'none'"})
    real = tm.resolve_archive_media_path(p)
    if not real:
        raise HTTPException(404, "文件不存在或越权")
    try: owned_file(lookup(name), real)
    except ValueError as exc: raise HTTPException(403, str(exc)) from exc
    return FileResponse(real)


@app.get("/api/tg/accounts/{name}/dumps")
def tg_list_dumps(name: str):
    from apkfx import telegram_mgr as tm
    return tm.list_acquisitions(name)


def _merge_tg_data(name: str, include_messages: bool = True, include_group_members: bool = True) -> dict:
    from apkfx import telegram_mgr as tm
    try:
        return tm.acquisition_data(
            name,
            include_messages=include_messages,
            include_group_members=include_group_members,
        )
    except FileNotFoundError as exc:
        raise HTTPException(404, "该账号无存档数据") from exc


@app.get("/api/tg/data/{name}")
def tg_data(name: str, messages: bool = True, group_members: bool = True):
    return _merge_tg_data(name, include_messages=messages, include_group_members=group_members)


@app.get("/api/tg/data/{name}/group-members/{dialog_id}")
def tg_group_members(
    name: str,
    dialog_id: int,
    offset: int = 0,
    limit: int = 100,
    q: str = "",
    acquisition_id: str = "",
    member_id: str = "",
    member_name: str = "",
    username: str = "",
    phone: str = "",
    role: str = "",
    status: str = "",
    date: str = "",
):
    from apkfx import telegram_mgr as tm
    try:
        return tm.acquisition_group_members(
            name,
            dialog_id,
            offset=offset,
            limit=limit,
            q=q,
            acquisition_id=acquisition_id,
            member_id=member_id,
            member_name=member_name,
            username=username,
            phone=phone,
            role=role,
            status=status,
            date=date,
        )
    except FileNotFoundError as exc:
        raise HTTPException(404, "该账号无存档数据") from exc


@app.get("/api/tg/data/{name}/dialogs/{dialog_id}")
def tg_dialog_data(name: str, dialog_id: int):
    from apkfx import telegram_mgr as tm
    try:
        return tm.acquisition_dialog_data(name, dialog_id)
    except FileNotFoundError as exc:
        raise HTTPException(404, "该会话无存档数据") from exc


@app.get("/api/tg/data/{name}/dialogs/{dialog_id}/messages/{message_id}/context")
def tg_message_context(
    name: str,
    dialog_id: int,
    message_id: int,
    before: int = 40,
    after: int = 40,
    acquisition_id: str = "",
):
    from apkfx import telegram_mgr as tm
    try:
        return tm.acquisition_message_context(
            name,
            dialog_id,
            message_id,
            before=before,
            after=after,
            acquisition_id=acquisition_id,
        )
    except FileNotFoundError as exc:
        raise HTTPException(404, "该消息上下文无存档数据") from exc


@app.get("/api/tg/search/{name}")
def tg_search(name: str, q: str, limit: int = 500, acquisition_id: str = ""):
    from apkfx import telegram_mgr as tm
    if not q.strip():
        return {"hits": [], "total": 0}
    return tm.acquisition_search(name, q, limit=limit, acquisition_id=acquisition_id)


@app.post("/api/tg/ocr/{name}")
def tg_build_ocr(name: str, acquisition_id: str = "", lang: str = "", force: bool = False, limit: int = 0, timeout: int = 60):
    from apkfx import telegram_mgr as tm
    return tm.build_ocr_index(name, acquisition_id=acquisition_id, lang=lang, force=force, limit=limit, timeout=timeout)


@app.get("/api/tg/export/{name}")
def tg_export(name: str):
    from apkfx import telegram_mgr as tm
    safe = "".join(c for c in name if c.isalnum() or c in "-_")
    z = tm.export_bundle(name)
    return Response(content=z, media_type="application/zip",
                    headers={"Content-Disposition": f'attachment; filename="tg_{safe}_export.zip"'})


@app.get("/api/tg/export/{name}/{acquisition_id}")
def tg_export_acquisition(name: str, acquisition_id: str):
    from apkfx import telegram_mgr as tm
    safe = "".join(c for c in name if c.isalnum() or c in "-_")
    try:
        z = tm.export_acquisition_bundle(name, acquisition_id)
    except FileNotFoundError as exc:
        raise HTTPException(404, str(exc)) from exc
    return Response(content=z, media_type="application/zip",
                    headers={"Content-Disposition": f'attachment; filename="tg_{safe}_{acquisition_id}.zip"'})


@app.get("/api/tg/dump-file")
def tg_dump_file(name: str, ts: str, fmt: str = "md"):
    from apkfx import telegram_mgr as tm
    safe = "".join(c for c in name if c.isalnum() or c in "-_")
    ts = "".join(c for c in ts if c.isalnum() or c == "_")
    p = ""
    for row in tm.list_acquisitions(name):
        rid = str(row.get("acquisition_id") or "")
        created = str(row.get("created_at") or "")
        if ts in (rid, created.replace(":", "").replace("-", "").replace("T", "_")):
            candidate = row.get("view_html" if fmt == "html" else "view_md")
            if fmt == "json":
                candidate = row.get("result")
            if candidate:
                p = tm._resolve_archive_reference(candidate)
                break
    if not p:
        legacy = os.path.join(tm.ACCOUNTS_DIR, "dumps", safe, f"dump_{ts}.{'json' if fmt == 'json' else 'md'}")
        if os.path.isfile(legacy):
            p = legacy
    real = os.path.realpath(p) if p else ""
    if not p or not os.path.isfile(real):
        raise HTTPException(404, "存档不存在")
    from apkfx.account_isolation import lookup, owned_file
    try: owned_file(lookup(name), real)
    except ValueError as exc: raise HTTPException(403, str(exc)) from exc
    return FileResponse(real, filename=os.path.basename(real))


@app.delete("/api/tg/accounts/{name}")
def tg_delete_account(name: str):
    from apkfx import telegram_mgr as tm
    sync = getattr(app.state, 'tg_sync', None)
    aid = tm._account_entry(name)['account_id']
    if sync and aid in getattr(sync,'runs',{}) and sync.runs[aid]['thread'].is_alive():
        raise HTTPException(409, '请先暂停该账号的增量同步，再撤销凭据')
    return tm.revoke_account(name)
