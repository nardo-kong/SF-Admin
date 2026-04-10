"""SF Admin FastAPI application."""

from __future__ import annotations

import asyncio
import json
import os
import re
import time
from typing import Annotated, Any

import requests
from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app import conversations as conv
from app import job_progress
from app.cookie_auth import read_session_id, sign_session_id
from app.exceptions import (
    APIError,
    AuthenticationError,
    ConfigurationError,
    ExportError,
    SessionError,
    ValidationError,
)
from app.llm_chat import run_chat_completion
from app.logging_config import get_logger
from app.markdown_table import rows_to_markdown_table
from app.paths import web_dist_dir, workplace_dir
from app.sf_session import SFCredentials, create_session, destroy_session, get_session
from sf_defaults import DEFAULT_API_HOST, DEFAULT_COMPANY_ID
from sf_permission_export import ping_sf_credentials, run_permission_group_export
from sf_rbp_matrix_export import run_rbp_matrix_export

logger = get_logger("app.main")
COOKIE_NAME = "sfadmin_session"

CLIENT_STOP_MESSAGE = (
    "*You chose **Stop**.*\n\n"
    "The browser stopped waiting for the server response. A long **OData export** or "
    "**model** call may still be running in the background—refresh this chat or send "
    "another message in a moment to see the latest transcript."
)

WELCOME_MESSAGE = (
    "Welcome to SF Admin. You are connected to SuccessFactors with the credentials you provided at login."
)


def wants_extract(text: str) -> bool:
    t = text.strip().lower()
    if re.match(r"^1[\s.):\-]*$", t):
        return True
    if "option 1" in t:
        return True
    if "extract" in t and ("permission" in t or "group" in t):
        return True
    return False


def _validate_export_basename(name: str) -> None:
    ok = re.match(r"^permission_groups_[a-zA-Z0-9_\-]+\.(json|xlsx)$", name) or re.match(
        r"^rbp_matrix_[a-zA-Z0-9_\-]+\.(json|xlsx)$",
        name,
    )
    if not ok:
        raise HTTPException(status_code=400, detail="Invalid file name")


def _workplace_file(name: str) -> str:
    _validate_export_basename(name)
    wp = os.path.realpath(workplace_dir())
    path = os.path.realpath(os.path.join(wp, name))
    if not path.startswith(wp + os.sep) and path != wp:
        raise HTTPException(status_code=400, detail="Invalid path")
    if not os.path.isfile(path):
        raise HTTPException(status_code=404, detail="File not found")
    return path


class LoginBody(BaseModel):
    api_host: str = Field(default=DEFAULT_API_HOST)
    company_id: str = Field(default=DEFAULT_COMPANY_ID)
    username: str
    password: str


class MessageBody(BaseModel):
    content: str


def get_cred_session(
    request: Request,
) -> SFCredentials:
    raw = request.cookies.get(COOKIE_NAME)
    sid = read_session_id(raw)
    creds = get_session(sid)
    if creds is None:
        raise HTTPException(
            status_code=401,
            detail=(
                "Not authenticated. Sign in again — server restarts clear login sessions, "
                "and sessions expire after several hours."
            ),
        )
    return creds


Creds = Annotated[SFCredentials, Depends(get_cred_session)]

app = FastAPI(title="SF Admin")

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://127.0.0.1:5173",
        "http://localhost:5173",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/api/auth/defaults")
def auth_defaults() -> dict[str, str]:
    return {"api_host": DEFAULT_API_HOST, "company_id": DEFAULT_COMPANY_ID}


@app.get("/api/auth/me")
def auth_me(request: Request) -> dict[str, bool]:
    raw = request.cookies.get(COOKIE_NAME)
    sid = read_session_id(raw)
    ok = get_session(sid) is not None
    return {"authenticated": ok}


@app.post("/api/auth/login")
def auth_login(response: Response, body: LoginBody) -> dict[str, str]:
    logger.info("login_attempt", username=body.username, company_id=body.company_id)
    try:
        ping_sf_credentials(
            body.api_host, body.company_id, body.username, body.password
        )
    except requests.HTTPError as e:
        logger.warning("login_failed_sf_error", status_code=e.response.status_code, error=str(e))
        raise HTTPException(
            status_code=401,
            detail=f"SuccessFactors rejected the request: {e.response.status_code}",
        ) from e
    except requests.RequestException as e:
        logger.error("login_failed_network_error", error=str(e))
        raise HTTPException(
            status_code=502, detail=f"Network error contacting SuccessFactors: {e}"
        ) from e
    except Exception as e:
        logger.error("login_failed_unexpected", error=str(e), exc_info=True)
        raise HTTPException(status_code=401, detail=str(e)) from e

    creds = SFCredentials(
        api_host=body.api_host.rstrip("/"),
        company_id=body.company_id,
        username=body.username,
        password=body.password,
        created_at=time.time(),
    )
    sid = create_session(creds)
    token = sign_session_id(sid)
    response.set_cookie(
        key=COOKIE_NAME,
        value=token,
        httponly=True,
        samesite="lax",
        max_age=8 * 3600,
        path="/",
    )
    logger.info("login_success", session_id=sid[:8] + "...")
    return {"status": "ok"}


@app.post("/api/auth/logout")
def auth_logout(request: Request, response: Response) -> dict[str, str]:
    raw = request.cookies.get(COOKIE_NAME)
    sid = read_session_id(raw)
    destroy_session(sid)
    response.delete_cookie(COOKIE_NAME, path="/")
    logger.info("logout_success", session_id=sid[:8] + "..." if sid else "none")
    return {"status": "ok"}


@app.get("/api/sessions")
def list_sessions(_creds: Creds) -> list[dict[str, Any]]:
    return conv.list_sessions()


@app.post("/api/sessions")
def create_chat_session(_creds: Creds) -> dict[str, str]:
    sid, _path = conv.create_session(WELCOME_MESSAGE)
    return {"id": sid}


@app.get("/api/sessions/{session_id}/job-progress")
def get_job_progress(session_id: str, _creds: Creds) -> dict[str, Any]:
    snap = job_progress.get_progress(session_id)
    if not snap:
        return {
            "phase": "idle",
            "done": 0,
            "total": 0,
            "error_count": 0,
            "percent": None,
            "detail": None,
        }
    phase = str(snap.get("phase") or "busy")
    done = int(snap.get("done") or 0)
    total = int(snap.get("total") or 0)
    err_c = int(snap.get("error_count") or 0)
    detail = snap.get("detail")
    pct: int | None = None
    if total > 0:
        pct = min(100, int(round(100 * done / total)))
    return {
        "phase": phase,
        "done": done,
        "total": total,
        "error_count": err_c,
        "percent": pct,
        "detail": detail,
    }


@app.post("/api/sessions/{session_id}/stopped")
def record_client_stopped(session_id: str, _creds: Creds) -> dict[str, Any]:
    try:
        conv.append_assistant_message(session_id, CLIENT_STOP_MESSAGE)
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="Session not found") from None
    job_progress.clear_progress(session_id)
    _, messages = conv.get_messages(session_id)
    return {
        "messages": [
            {
                "role": m.role,
                "content": m.content,
                "at": m.at,
                "meta": m.meta,
            }
            for m in messages
        ]
    }


@app.delete("/api/sessions/{session_id}")
def delete_chat_session(session_id: str, _creds: Creds) -> dict[str, str]:
    try:
        conv.delete_session(session_id)
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="Session not found") from None
    job_progress.clear_progress(session_id)
    return {"status": "deleted"}


@app.get("/api/sessions/{session_id}")
def get_session_detail(session_id: str, _creds: Creds) -> dict[str, Any]:
    try:
        fm, messages = conv.get_messages(session_id)
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="Session not found") from None
    return {
        "meta": fm,
        "messages": [
            {
                "role": m.role,
                "content": m.content,
                "at": m.at,
                "meta": m.meta,
            }
            for m in messages
        ],
    }


@app.post("/api/sessions/{session_id}/export/permission-groups")
async def export_permission_groups(session_id: str, _creds: Creds) -> dict[str, Any]:
    """Run permission group OData export without adding chat messages (for Group worksheet UI)."""

    try:
        conv.get_messages(session_id)
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="Session not found") from None

    logger.info("export_permission_groups_ui", session_id=session_id[:8])
    job_progress.set_progress(
        session_id,
        phase="listing",
        done=0,
        total=0,
        error_count=0,
        detail="Loading permission group list from SuccessFactors…",
    )
    ts = time.strftime("%Y%m%d_%H%M%S")
    base = f"permission_groups_{session_id[:8]}_{ts}"
    wp = workplace_dir()
    os.makedirs(wp, exist_ok=True)
    json_path = os.path.join(wp, f"{base}.json")
    txt_path = os.path.join(wp, f"{base}_summary.txt")
    xlsx_path = os.path.join(wp, f"{base}.xlsx")

    export_result = None
    try:

        def _run():
            def cb(done: int, total: int, err_c: int) -> None:
                job_progress.set_progress(
                    session_id,
                    phase="export",
                    done=done,
                    total=total,
                    error_count=err_c,
                    detail=None,
                )

            return run_permission_group_export(
                _creds.api_host,
                _creds.company_id,
                _creds.username,
                _creds.password,
                raw_json_path=json_path,
                raw_txt_path=txt_path,
                excel_out_path=xlsx_path,
                progress_callback=cb,
            )

        export_result = await asyncio.to_thread(_run)
        logger.info(
            "export_ui_completed",
            row_count=len(export_result.excel_rows),
            error_count=export_result.error_count,
        )
    except Exception as e:
        logger.error("export_ui_failed", error=str(e), exc_info=True)
        raise HTTPException(status_code=500, detail=str(e)) from e
    finally:
        job_progress.clear_progress(session_id)

    assert export_result is not None
    rows = export_result.excel_rows
    json_bn = os.path.basename(json_path)
    xlsx_bn = os.path.basename(xlsx_path)
    latest = os.path.join(wp, "latest_permission_groups.json")
    try:
        with open(latest, "w", encoding="utf-8") as f:
            json.dump(
                {
                    "json": json_bn,
                    "excel": xlsx_bn,
                    "exportedAt": export_result.payload.get("exportedAt"),
                    "session_id": session_id,
                },
                f,
                indent=2,
            )
    except OSError as e:
        logger.warning("latest_export_write_failed", error=str(e))

    return {
        "json": json_bn,
        "excel": xlsx_bn,
        "row_count": len(rows),
        "exportedAt": export_result.payload.get("exportedAt"),
    }


@app.post("/api/sessions/{session_id}/export/rbp-role-matrix")
async def export_rbp_role_matrix(session_id: str, _creds: Creds) -> dict[str, Any]:
    """RBP export: permission list rows — Excel Role sheet layout; all roles by default; optional SF_RBP_ROLE_FILTER; SF_RBP_MAX_ROLES to cap."""

    try:
        conv.get_messages(session_id)
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="Session not found") from None

    logger.info("export_rbp_matrix_ui", session_id=session_id[:8])
    job_progress.set_progress(
        session_id,
        phase="listing",
        done=0,
        total=0,
        error_count=0,
        detail="Discovering permission roles (RBPRole / PermissionRole)…",
    )
    ts = time.strftime("%Y%m%d_%H%M%S")
    base = f"rbp_matrix_{session_id[:8]}_{ts}"
    wp = workplace_dir()
    os.makedirs(wp, exist_ok=True)
    json_path = os.path.join(wp, f"{base}.json")
    xlsx_path = os.path.join(wp, f"{base}.xlsx")

    export_result = None
    try:

        def _run():
            def cb(done: int, total: int, err_c: int) -> None:
                job_progress.set_progress(
                    session_id,
                    phase="export",
                    done=done,
                    total=total,
                    error_count=err_c,
                    detail=None,
                )

            return run_rbp_matrix_export(
                _creds.api_host,
                _creds.company_id,
                _creds.username,
                _creds.password,
                raw_json_path=json_path,
                excel_out_path=xlsx_path,
                progress_callback=cb,
            )

        export_result = await asyncio.to_thread(_run)
        logger.info(
            "export_rbp_ui_completed",
            row_count=len(export_result.payload.get("rows", [])),
            error_count=export_result.error_count,
        )
    except Exception as e:
        logger.error("export_rbp_ui_failed", error=str(e), exc_info=True)
        raise HTTPException(status_code=500, detail=str(e)) from e
    finally:
        job_progress.clear_progress(session_id)

    assert export_result is not None
    rows = export_result.payload.get("rows", [])
    json_bn = os.path.basename(json_path)
    xlsx_bn = os.path.basename(xlsx_path)
    latest = os.path.join(wp, "latest_rbp_matrix.json")
    try:
        with open(latest, "w", encoding="utf-8") as f:
            json.dump(
                {
                    "json": json_bn,
                    "excel": xlsx_bn,
                    "exportedAt": export_result.payload.get("exportedAt"),
                    "session_id": session_id,
                },
                f,
                indent=2,
            )
    except OSError as e:
        logger.warning("latest_rbp_write_failed", error=str(e))

    return {
        "json": json_bn,
        "excel": xlsx_bn,
        "row_count": len(rows),
        "exportedAt": export_result.payload.get("exportedAt"),
    }


@app.post("/api/sessions/{session_id}/messages")
async def post_message(session_id: str, body: MessageBody, _creds: Creds) -> dict[str, Any]:
    logger.info("message_received", session_id=session_id[:8], user_message=body.content[:50])
    try:
        conv.append_user_message(session_id, body.content)
        conv.update_title_from_first_user_line(session_id)
    except FileNotFoundError:
        logger.warning("session_not_found", session_id=session_id[:8])
        raise HTTPException(status_code=404, detail="Session not found") from None

    user_text = body.content
    reply = ""
    meta: dict[str, Any] | None = None

    if wants_extract(user_text):
        logger.info("extract_requested", session_id=session_id[:8])
        job_progress.set_progress(
            session_id,
            phase="listing",
            done=0,
            total=0,
            error_count=0,
            detail="Loading permission group list from SuccessFactors…",
        )
        ts = time.strftime("%Y%m%d_%H%M%S")
        base = f"permission_groups_{session_id[:8]}_{ts}"
        wp = workplace_dir()
        os.makedirs(wp, exist_ok=True)
        json_path = os.path.join(wp, f"{base}.json")
        txt_path = os.path.join(wp, f"{base}_summary.txt")
        xlsx_path = os.path.join(wp, f"{base}.xlsx")

        try:
            def _run():
                def cb(done: int, total: int, err_c: int) -> None:
                    job_progress.set_progress(
                        session_id,
                        phase="export",
                        done=done,
                        total=total,
                        error_count=err_c,
                        detail=None,
                    )

                return run_permission_group_export(
                    _creds.api_host,
                    _creds.company_id,
                    _creds.username,
                    _creds.password,
                    raw_json_path=json_path,
                    raw_txt_path=txt_path,
                    excel_out_path=xlsx_path,
                    progress_callback=cb,
                )

            export_result = await asyncio.to_thread(_run)
            logger.info("export_completed", row_count=len(export_result.excel_rows), error_count=export_result.error_count)
        except Exception as e:
            logger.error("export_failed", error=str(e), exc_info=True)
            reply = (
                f"**Extraction failed.**\n\n```\n{e!s}\n```\n\n"
                "Check API host, company ID, and credentials."
            )
            conv.append_assistant_message(session_id, reply)
        else:
            rows = export_result.excel_rows
            table_md = rows_to_markdown_table(rows, max_rows=50)
            json_bn = os.path.basename(json_path)
            xlsx_bn = os.path.basename(xlsx_path)
            reply = (
                f"**Extraction complete.** {len(rows)} permission groups exported.\n\n"
                f"{table_md}\n\n"
                f"Files saved:\n- `{json_bn}`\n- `{xlsx_bn}`\n\n"
                "Use **Download Excel** below or call the export API when ready."
            )
            meta = {
                "export": {
                    "json": json_bn,
                    "excel": xlsx_bn,
                    "row_count": len(rows),
                }
            }
            conv.append_assistant_message(session_id, reply, meta)

            latest = os.path.join(wp, "latest_permission_groups.json")
            try:
                with open(latest, "w", encoding="utf-8") as f:
                    json.dump(
                        {
                            "json": json_bn,
                            "excel": xlsx_bn,
                            "exportedAt": export_result.payload.get("exportedAt"),
                            "session_id": session_id,
                        },
                        f,
                        indent=2,
                    )
            except OSError as e:
                logger.warning("latest_export_write_failed", error=str(e))
        finally:
            job_progress.clear_progress(session_id)
    else:
        logger.info("llm_chat_requested", session_id=session_id[:8])
        job_progress.set_progress(
            session_id,
            phase="llm",
            done=0,
            total=0,
            error_count=0,
            detail="Calling the model…",
        )
        try:
            _, msgs = conv.get_messages(session_id)
            history: list[dict[str, str]] = []
            for m in msgs[:-1]:
                if m.role in ("user", "assistant") and m.content:
                    history.append({"role": m.role, "content": m.content})
            try:
                reply = await asyncio.to_thread(
                    run_chat_completion, history, user_text
                )
                logger.info("llm_response_sent", response_length=len(reply))
            except Exception as e:
                logger.error("llm_call_failed", error=str(e), exc_info=True)
                reply = f"**LLM error:** `{e!s}`"
            conv.append_assistant_message(session_id, reply)
        finally:
            job_progress.clear_progress(session_id)

    _, final_msgs = conv.get_messages(session_id)
    return {
        "messages": [
            {
                "role": m.role,
                "content": m.content,
                "at": m.at,
                "meta": m.meta,
            }
            for m in final_msgs
        ]
    }


@app.get("/api/export/excel")
def download_excel(name: str, _creds: Creds) -> FileResponse:
    logger.info("download_excel_requested", filename=name)
    path = _workplace_file(name)
    return FileResponse(
        path,
        filename=os.path.basename(path),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


@app.get("/api/export/json")
def download_json(name: str, _creds: Creds) -> FileResponse:
    logger.info("download_json_requested", filename=name)
    path = _workplace_file(name)
    return FileResponse(
        path,
        filename=os.path.basename(path),
        media_type="application/json",
    )


dist = web_dist_dir()
if os.path.isdir(dist):
    app.mount(
        "/assets",
        StaticFiles(directory=os.path.join(dist, "assets")),
        name="assets",
    )

    @app.get("/{full_path:path}", response_model=None)
    def spa_fallback(full_path: str):
        if full_path.startswith("api"):
            raise HTTPException(404)
        index = os.path.join(dist, "index.html")
        if os.path.isfile(index):
            return FileResponse(index)
        raise HTTPException(404)


@app.get("/", response_model=None)
def root_index():
    index = os.path.join(dist, "index.html")
    if os.path.isfile(index):
        return FileResponse(index)
    return JSONResponse(
        {"message": "Build the web UI (cd web && npm run build) or use /docs"}
    )
