"""SQLite persistence for configuration versions, jobs, schedules, cleanup."""

from __future__ import annotations

import os
import sqlite3
import threading
from contextlib import contextmanager
from typing import Iterator

from app.paths import configuration_data_dir

SCHEMA = """
PRAGMA journal_mode=WAL;
PRAGMA foreign_keys=ON;

CREATE TABLE IF NOT EXISTS configuration_version (
  id TEXT PRIMARY KEY,
  tenant_key TEXT NOT NULL,
  config_type TEXT NOT NULL,
  sequence INTEGER NOT NULL,
  components TEXT NOT NULL,
  schema_version TEXT NOT NULL,
  capture_started_at TEXT NOT NULL,
  capture_finished_at TEXT,
  created_by TEXT,
  job_id TEXT,
  manifest TEXT,
  artifact_refs TEXT,
  checksum TEXT,
  status TEXT NOT NULL,
  UNIQUE (tenant_key, config_type, sequence)
);

CREATE TABLE IF NOT EXISTS configuration_job (
  id TEXT PRIMARY KEY,
  tenant_key TEXT NOT NULL,
  config_type TEXT NOT NULL,
  components TEXT NOT NULL,
  trigger TEXT NOT NULL,
  schedule_id TEXT,
  actor TEXT,
  status TEXT NOT NULL,
  progress_done INTEGER DEFAULT 0,
  progress_total INTEGER DEFAULT 0,
  stage TEXT,
  error_code TEXT,
  error_message TEXT,
  started_at TEXT,
  finished_at TEXT,
  version_id TEXT,
  idempotency_key TEXT UNIQUE,
  attempt INTEGER DEFAULT 1,
  lease_owner TEXT,
  lease_until TEXT,
  credential_mode TEXT,
  api_host TEXT,
  company_id TEXT
);

CREATE TABLE IF NOT EXISTS configuration_schedule (
  id TEXT PRIMARY KEY,
  tenant_key TEXT NOT NULL,
  name TEXT NOT NULL,
  config_type TEXT NOT NULL,
  components TEXT NOT NULL,
  mode TEXT NOT NULL,
  recurrence TEXT NOT NULL,
  timezone TEXT NOT NULL,
  next_run_at TEXT,
  enabled INTEGER NOT NULL DEFAULT 1,
  credential_ref TEXT,
  created_by TEXT,
  updated_at TEXT,
  last_run_at TEXT,
  last_job_id TEXT,
  missed_count INTEGER DEFAULT 0,
  status TEXT NOT NULL,
  api_host TEXT,
  company_id TEXT
);

CREATE TABLE IF NOT EXISTS configuration_comparison (
  id TEXT PRIMARY KEY,
  tenant_key TEXT NOT NULL,
  config_type TEXT NOT NULL,
  base_version_id TEXT NOT NULL,
  target_version_id TEXT NOT NULL,
  components TEXT NOT NULL,
  scope TEXT NOT NULL,
  user_id TEXT,
  role_ids TEXT,
  summary TEXT,
  artifact_path TEXT,
  created_at TEXT,
  created_by TEXT
);

CREATE TABLE IF NOT EXISTS cleanup_scan (
  id TEXT PRIMARY KEY,
  tenant_key TEXT NOT NULL,
  config_type TEXT NOT NULL,
  object_type TEXT NOT NULL,
  scanned_at TEXT,
  status TEXT,
  result TEXT,
  operator TEXT,
  expires_at TEXT
);

CREATE TABLE IF NOT EXISTS cleanup_operation (
  id TEXT PRIMARY KEY,
  tenant_key TEXT NOT NULL,
  scan_id TEXT,
  actor TEXT,
  object_type TEXT,
  status TEXT,
  created_at TEXT,
  confirmation TEXT,
  idempotency_key TEXT UNIQUE
);

CREATE TABLE IF NOT EXISTS cleanup_item (
  id TEXT PRIMARY KEY,
  operation_id TEXT NOT NULL,
  object_id TEXT NOT NULL,
  object_name TEXT,
  status TEXT,
  evidence TEXT,
  archive_id TEXT,
  error TEXT,
  finished_at TEXT
);

CREATE TABLE IF NOT EXISTS group_archive (
  id TEXT PRIMARY KEY,
  tenant_key TEXT NOT NULL,
  original_id TEXT NOT NULL,
  definition TEXT NOT NULL,
  schema_version TEXT,
  checksum TEXT,
  created_at TEXT,
  restore_state TEXT,
  new_id TEXT
);

CREATE TABLE IF NOT EXISTS audit_event (
  id TEXT PRIMARY KEY,
  tenant_key TEXT NOT NULL,
  kind TEXT NOT NULL,
  actor TEXT,
  payload TEXT,
  created_at TEXT
);

CREATE TABLE IF NOT EXISTS local_user (
  username TEXT PRIMARY KEY,
  password_hash TEXT NOT NULL,
  created_at TEXT,
  created_by TEXT
);

CREATE INDEX IF NOT EXISTS idx_version_tenant ON configuration_version (tenant_key, config_type, sequence DESC);
CREATE INDEX IF NOT EXISTS idx_job_tenant ON configuration_job (tenant_key, started_at DESC);
CREATE INDEX IF NOT EXISTS idx_job_status ON configuration_job (status, lease_until);
CREATE INDEX IF NOT EXISTS idx_schedule_next ON configuration_schedule (enabled, next_run_at);
CREATE INDEX IF NOT EXISTS idx_cleanup_hist ON cleanup_item (object_id);
"""

_lock = threading.Lock()
_initialized = False


def db_path() -> str:
    root = configuration_data_dir()
    os.makedirs(root, exist_ok=True)
    os.makedirs(os.path.join(root, "artifacts"), exist_ok=True)
    return os.path.join(root, "sf_ops.sqlite")


def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(db_path(), timeout=30, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


def init_db() -> None:
    global _initialized
    with _lock:
        if _initialized:
            return
        conn = connect()
        try:
            conn.executescript(SCHEMA)
        finally:
            conn.close()
        _initialized = True


@contextmanager
def transaction() -> Iterator[sqlite3.Connection]:
    init_db()
    conn = connect()
    try:
        conn.execute("BEGIN IMMEDIATE")
        yield conn
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()


def reset_for_tests() -> None:
    """Drop the in-process init flag so tests can point at a temp directory."""

    global _initialized
    with _lock:
        _initialized = False
