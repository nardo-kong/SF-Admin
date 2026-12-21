"""SF Admin FastAPI application."""

from __future__ import annotations

import asyncio
import json
import os
import re
import time
from typing import Annotated, Any
from urllib.parse import urlparse

import requests
from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app import conversations as conv
from app import sf_oauth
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
from app.export_context import (
    build_system_extra,
    export_tools_schema,
    is_allowed_export_basename,
    list_local_exports,
    resolve_json_basename,
    run_export_tool,
)
from app.export_derived import write_derived_for_export
from app.llm_chat import DEFAULT_BASE_URL, DEFAULT_MODEL, run_chat_completion_with_tools
from app.llm_config import load_llm_settings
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
    if not is_allowed_export_basename(name):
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


class ActiveExportBody(BaseModel):
    """Which downloaded export JSON the assistant should ground on (optional)."""

    kind: str | None = None
    json_basename: str | None = None


class MessageBody(BaseModel):
    content: str
    active_export: ActiveExportBody | None = None
    allow_live_sf: bool = False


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


@app.get("/api/llm/info")
def llm_info(_creds: Creds) -> dict[str, str]:
    """Resolved LLM endpoint + model ids for UI (no secrets)."""

    settings = load_llm_settings()
    base = str(settings.get("base_url") or DEFAULT_BASE_URL).strip()
    raw_model = settings.get("model")
    if isinstance(raw_model, str) and raw_model.strip():
        model_s = raw_model.strip()
    else:
        model_s = DEFAULT_MODEL
    raw_fb = settings.get("fallback_model")
    fb_s = raw_fb.strip() if isinstance(raw_fb, str) and raw_fb.strip() else None
    try:
        p = urlparse(base)
        host = p.hostname or ""
        port = p.port
        if host and port:
            origin = f"{host}:{port}"
        elif host:
            origin = host
        else:
            origin = base.rstrip("/").removesuffix("/v1") or "localhost"
    except Exception:
        origin = "localhost"
    out: dict[str, str] = {"origin": origin, "model": model_s}
    if fb_s and fb_s != model_s:
        out["fallback_model"] = fb_s
    return out


@app.post("/api/auth/login")
def auth_login(response: Response, body: LoginBody) -> dict[str, str]:
    logger.info("login_attempt", username=body.username, company_id=body.company_id)

    # SuccessFactors no longer accepts username/password against the API. When an
    # OAuth2 client certificate is configured the password is irrelevant: keep the
    # typed company/host, replace the user with the certificate's user and mark the
    # session so every export authenticates with a bearer token.
    if sf_oauth.is_enabled():
        oauth_cfg = sf_oauth.load_config() or {}
        # The certificate + API key belong to one tenant, so the config wins over
        # whatever the login form pre-fills (it defaults to another company ID).
        body.username = oauth_cfg.get("user_id") or body.username
        body.company_id = oauth_cfg.get("company_id") or body.company_id or DEFAULT_COMPANY_ID
        body.api_host = oauth_cfg.get("api_host") or body.api_host or DEFAULT_API_HOST
        body.password = sf_oauth.SENTINEL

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


@app.get("/api/workplace/exports")
def list_workplace_exports(_creds: Creds) -> dict[str, Any]:
    """Basenames of downloaded exports for chat dataset picker."""

    return {"exports": list_local_exports()}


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
    digest_bn, audit_bn = write_derived_for_export(
        json_path, "permission_groups", export_result.payload
    )
    latest = os.path.join(wp, "latest_permission_groups.json")
    latest_payload: dict[str, Any] = {
        "json": json_bn,
        "excel": xlsx_bn,
        "exportedAt": export_result.payload.get("exportedAt"),
        "session_id": session_id,
    }
    if digest_bn:
        latest_payload["digest"] = digest_bn
    if audit_bn:
        latest_payload["audit"] = audit_bn
    try:
        with open(latest, "w", encoding="utf-8") as f:
            json.dump(latest_payload, f, indent=2)
    except OSError as e:
        logger.warning("latest_export_write_failed", error=str(e))

    return {
        "json": json_bn,
        "excel": xlsx_bn,
        "digest": digest_bn,
        "audit": audit_bn,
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
    digest_bn, audit_bn = write_derived_for_export(
        json_path, "rbp_matrix", export_result.payload
    )
    latest = os.path.join(wp, "latest_rbp_matrix.json")
    latest_payload_rbp: dict[str, Any] = {
        "json": json_bn,
        "excel": xlsx_bn,
        "exportedAt": export_result.payload.get("exportedAt"),
        "session_id": session_id,
    }
    if digest_bn:
        latest_payload_rbp["digest"] = digest_bn
    if audit_bn:
        latest_payload_rbp["audit"] = audit_bn
    try:
        with open(latest, "w", encoding="utf-8") as f:
            json.dump(latest_payload_rbp, f, indent=2)
    except OSError as e:
        logger.warning("latest_rbp_write_failed", error=str(e))

    return {
        "json": json_bn,
        "excel": xlsx_bn,
        "digest": digest_bn,
        "audit": audit_bn,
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

    if wants_extract(user_text):
        if not body.allow_live_sf:
            reply = (
                "**Live SuccessFactors from chat is off.**\n\n"
                "Enable **Allow live SuccessFactors** next to the chat box and send your extract request again, "
                "or run **Export** from the Permission Group or Role Matrix worksheet (no toggle needed there)."
            )
            conv.append_assistant_message(session_id, reply)
        else:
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
                logger.info(
                    "export_completed",
                    row_count=len(export_result.excel_rows),
                    error_count=export_result.error_count,
                )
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
                digest_bn, audit_bn = write_derived_for_export(
                    json_path, "permission_groups", export_result.payload
                )
                dig_line = (
                    f"\n- `{digest_bn}` (LLM digest)\n- `{audit_bn}` (audit)"
                    if digest_bn and audit_bn
                    else ""
                )
                reply = (
                    f"**Extraction complete.** {len(rows)} permission groups exported.\n\n"
                    f"{table_md}\n\n"
                    f"Files saved:\n- `{json_bn}`\n- `{xlsx_bn}`{dig_line}\n\n"
                    "Use **Download Excel** below or call the export API when ready."
                )
                conv.append_assistant_message(
                    session_id,
                    reply,
                    {
                        "export": {
                            "json": json_bn,
                            "excel": xlsx_bn,
                            "row_count": len(rows),
                            "digest": digest_bn,
                            "audit": audit_bn,
                        }
                    },
                )

                latest = os.path.join(wp, "latest_permission_groups.json")
                latest_chat: dict[str, Any] = {
                    "json": json_bn,
                    "excel": xlsx_bn,
                    "exportedAt": export_result.payload.get("exportedAt"),
                    "session_id": session_id,
                }
                if digest_bn:
                    latest_chat["digest"] = digest_bn
                if audit_bn:
                    latest_chat["audit"] = audit_bn
                try:
                    with open(latest, "w", encoding="utf-8") as f:
                        json.dump(latest_chat, f, indent=2)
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
            history = [
                {"role": m.role, "content": m.content}
                for m in msgs[:-1]
                if m.role in ("user", "assistant") and m.content
            ]
            active = body.active_export
            explicit = active.json_basename if active else None
            kind_raw = active.kind if active else None
            kind = (
                kind_raw
                if kind_raw in (None, "permission_groups", "rbp_matrix")
                else None
            )
            resolved_json = resolve_json_basename(explicit, kind, session_id)
            system_extra = build_system_extra(resolved_json, body.allow_live_sf)
            tools = export_tools_schema()
            allow_sf = body.allow_live_sf

            def _tool_runner(name: str, args: dict[str, Any]) -> str:
                return run_export_tool(name, args, allow_live_sf=allow_sf)

            try:
                reply = await asyncio.to_thread(
                    run_chat_completion_with_tools,
                    history,
                    user_text,
                    system_extra=system_extra,
                    tools=tools,
                    tool_runner=_tool_runner,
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
