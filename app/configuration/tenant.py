"""Tenant identity derived from verified SuccessFactors host + company ID."""

from __future__ import annotations

import hashlib
from urllib.parse import urlparse


def normalize_api_host(api_host: str) -> str:
    host = (api_host or "").strip().rstrip("/")
    if not host:
        raise ValueError("api_host is required")
    parsed = urlparse(host if "://" in host else f"https://{host}")
    hostname = (parsed.hostname or "").lower()
    if not hostname:
        raise ValueError("api_host has no hostname")
    scheme = (parsed.scheme or "https").lower()
    netloc = hostname
    if parsed.port:
        netloc = f"{hostname}:{parsed.port}"
    return f"{scheme}://{netloc}"


def tenant_key(api_host: str, company_id: str) -> str:
    host = normalize_api_host(api_host)
    company = (company_id or "").strip()
    if not company:
        raise ValueError("company_id is required")
    raw = f"{host}|{company}".encode("utf-8")
    digest = hashlib.sha256(raw).hexdigest()[:16]
    return f"{company}@{digest}"
