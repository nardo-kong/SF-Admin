"""SuccessFactors OAuth (SAML bearer) authentication.

SAP has disabled basic authentication / password logins against the OData API
(`[LGN0004] You're not allowed to access APIs using Basic Authentication or
OAuth on this server`).  The supported path is the OAuth2 SAML bearer flow:

    POST /oauth/idp    client_id, company_id, user_id, token_url, private_key
        -> SAML assertion (raw text)
    POST /oauth/token  grant_type=urn:ietf:params:oauth:grant-type:saml2-bearer
        -> { access_token, token_type, expires_in }

`client_id` is the API key of the registered OAuth2 client application, and the
private key belongs to the X.509 certificate uploaded for that client.

Configuration lives in `.configure/sf_oauth.json` (see
`.configure/sf_oauth.example.json`).  When that file exists every SuccessFactors
call in this app switches from basic auth to `Authorization: Bearer …`.
"""

from __future__ import annotations

import json
import os
import re
import ssl
import threading
import time
from typing import Any

import requests
from requests.adapters import HTTPAdapter

CONFIG_FILENAME = "sf_oauth.json"
CONFIG_DIR = ".configure"

# Password value stored in the browser session when OAuth is in use.  Never sent
# to SuccessFactors — it only marks "this session authenticates with a token".
SENTINEL = "__SF_OAUTH__"


def _tls12_context() -> ssl.SSLContext:
    """Python 3.13+ negotiates TLS 1.3 first; the SuccessFactors API edge drops
    that handshake (``UNEXPECTED_EOF_WHILE_READING``).  Pinning TLS 1.2 works."""

    ctx = ssl.create_default_context()
    ctx.maximum_version = ssl.TLSVersion.TLSv1_2
    try:
        ctx.set_alpn_protocols(["http/1.1"])
    except Exception:
        pass
    return ctx


class _Tls12Adapter(HTTPAdapter):
    def __init__(self, context: ssl.SSLContext | None = None) -> None:
        self._context = context or _tls12_context()
        super().__init__()

    def init_poolmanager(self, *args: Any, **kwargs: Any) -> None:
        kwargs["ssl_context"] = self._context
        super().init_poolmanager(*args, **kwargs)


def harden(session: requests.Session) -> requests.Session:
    """Force every https call of this session through the TLS 1.2 adapter."""

    session.mount("https://", _Tls12Adapter())
    return session


def http() -> requests.Session:
    """Plain TLS-1.2-hardened session (no auth headers)."""

    return harden(requests.Session())

_lock = threading.Lock()
_tokens: dict[str, tuple[str, float]] = {}  # key -> (access_token, expires_at)


def _repo_root() -> str:
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def config_path() -> str:
    return os.path.join(_repo_root(), CONFIG_DIR, CONFIG_FILENAME)


def _env_config() -> dict[str, Any] | None:
    client_id = os.environ.get("SF_OAUTH_CLIENT_ID")
    key_path = os.environ.get("SF_OAUTH_PRIVATE_KEY_PATH")
    if not (client_id and key_path):
        return None
    return {
        "client_id": client_id,
        "private_key_path": key_path,
        "api_host": os.environ.get("SF_OAUTH_API_HOST", ""),
        "company_id": os.environ.get("SF_OAUTH_COMPANY_ID", ""),
        "user_id": os.environ.get("SF_OAUTH_USER_ID", ""),
    }


def load_config() -> dict[str, Any] | None:
    """Return the OAuth settings, or None when the app should keep using basic auth."""

    env = _env_config()
    if env:
        return env
    path = config_path()
    if not os.path.isfile(path):
        return None
    try:
        with open(path, "r", encoding="utf-8") as fh:
            cfg = json.load(fh)
    except Exception:
        return None
    if not (cfg.get("client_id") and cfg.get("private_key_path")):
        return None
    return cfg


def is_enabled() -> bool:
    return load_config() is not None


def _private_key_b64(cert_path: str) -> str:
    """Extract the private key body as base64.

    Accepts both a plain PEM ("-----BEGIN … PRIVATE KEY-----") and the
    double-encoded file SuccessFactors hands out (PEM inside PEM).
    """

    raw = open(cert_path, "r", encoding="utf-8").read()
    match = re.search(r"-----BEGIN [^-]*PRIVATE KEY-----(.*?)-----END", raw, re.S)
    if not match:
        raise RuntimeError(f"no private key block found in {cert_path}")
    body = match.group(1).strip()

    decoded = ""
    try:
        import base64

        decoded = base64.b64decode(body).decode("utf-8", "ignore")
    except Exception:
        decoded = ""

    if "-----BEGIN" in decoded:
        inner = re.search(r"-----BEGIN [^-]*PRIVATE KEY-----(.*?)-----END", decoded, re.S)
        if inner:
            body = inner.group(1)
    else:
        # some exports append "###…" metadata after the key
        body = body.split("###")[0]
    return re.sub(r"\s+", "", body)


def _token_key(host: str, company: str, user: str) -> str:
    return f"{host}|{company}|{user}"


def get_token(cfg: dict[str, Any], *, host: str, company: str, user_id: str) -> str:
    """Return a cached or freshly minted access token."""

    key = _token_key(host, company, user_id)
    with _lock:
        cached = _tokens.get(key)
        if cached and cached[1] > time.time():
            return cached[0]

    private_key = _private_key_b64(cfg["private_key_path"])
    client_id = cfg["client_id"]
    token_url = f"{host}/oauth/token"

    client = http()
    idp = client.post(
        f"{host}/oauth/idp",
        data={
            "client_id": client_id,
            "company_id": company,
            "user_id": user_id,
            "token_url": token_url,
            "private_key": private_key,
        },
        timeout=60,
    )
    if idp.status_code != 200:
        raise RuntimeError(f"OAuth idp failed ({idp.status_code}): {idp.text[:300]}")

    token = client.post(
        token_url,
        data={
            "grant_type": "urn:ietf:params:oauth:grant-type:saml2-bearer",
            "assertion": idp.text.strip(),
            "client_id": client_id,
            "company_id": company,
            "user_id": user_id,
        },
        headers={"Accept": "application/json"},
        timeout=60,
    )
    if token.status_code != 200:
        raise RuntimeError(f"OAuth token failed ({token.status_code}): {token.text[:300]}")

    payload = token.json()
    access_token = payload["access_token"]
    expires_in = int(payload.get("expires_in") or 3600)
    with _lock:
        _tokens[key] = (access_token, time.time() + max(expires_in - 120, 60))
    return access_token


def oauth_session(
    *, api_host: str = "", company: str = "", user_id: str = ""
) -> requests.Session:
    """Build a requests.Session that authenticates with a bearer token."""

    cfg = load_config()
    if cfg is None:
        raise RuntimeError(
            f"OAuth not configured: create {config_path()} (see sf_oauth.example.json) "
            "or set SF_OAUTH_CLIENT_ID / SF_OAUTH_PRIVATE_KEY_PATH."
        )

    host = (api_host or cfg.get("api_host") or "").rstrip("/")
    if not host:
        host = "https://api10preview.sapsf.com"
    company = company or cfg.get("company_id") or ""
    user_id = user_id or cfg.get("user_id") or ""
    if not company or not user_id:
        raise RuntimeError("OAuth needs company_id and user_id (config or login form)")

    token = get_token(cfg, host=host, company=company, user_id=user_id)
    session = harden(requests.Session())
    session.headers.update(
        {"Authorization": f"Bearer {token}", "Accept": "application/json"}
    )
    return session


def invalidate(user_id: str = "") -> None:
    with _lock:
        if not user_id:
            _tokens.clear()
            return
        for key in [k for k in _tokens if k.endswith(f"|{user_id}")]:
            del _tokens[key]
