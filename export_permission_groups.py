#!/usr/bin/env python3
"""CLI: export SAP SuccessFactors permission groups to Excel (see sf_permission_export)."""

from __future__ import annotations

import argparse
import os
import sys

from sf_defaults import DEFAULT_API_HOST, DEFAULT_COMPANY_ID
from sf_permission_export import MAX_WORKERS, run_permission_group_export


def _project_root() -> str:
    return os.path.dirname(os.path.abspath(__file__))


def _default_workplace_data() -> str:
    return os.path.join(_project_root(), "workplace", "data")


def main() -> int:
    p = argparse.ArgumentParser(description="Export SF permission groups to Excel")
    wp = _default_workplace_data()
    p.add_argument("--api-host", default=os.environ.get("SF_API_HOST", DEFAULT_API_HOST))
    p.add_argument(
        "--company", default=os.environ.get("SF_COMPANY_ID", DEFAULT_COMPANY_ID)
    )
    p.add_argument("--user", default=os.environ.get("SF_USER", ""))
    p.add_argument("--password", default=os.environ.get("SF_PASS", ""))
    p.add_argument(
        "--raw-json",
        default=os.path.join(wp, "permission_groups_raw.json"),
    )
    p.add_argument(
        "--raw-txt",
        default=os.path.join(wp, "permission_groups_summary.txt"),
    )
    p.add_argument(
        "--excel-out",
        default=os.path.join(wp, "permission_groups_export.xlsx"),
    )
    p.add_argument("--workers", type=int, default=MAX_WORKERS)
    p.add_argument("--limit", type=int, default=0, help="Max groups to fetch (0=all)")
    p.add_argument(
        "--omit-full-odata",
        action="store_true",
        help="JSON file stores excelRow only (smaller; no full OData payloads)",
    )
    args = p.parse_args()

    if not args.user or not args.password:
        print("Set SF_USER and SF_PASS or pass --user / --password", file=sys.stderr)
        return 1

    try:
        result = run_permission_group_export(
            args.api_host,
            args.company,
            args.user,
            args.password,
            raw_json_path=args.raw_json,
            raw_txt_path=args.raw_txt,
            excel_out_path=args.excel_out,
            workers=args.workers,
            limit=args.limit,
            omit_full_odata=args.omit_full_odata,
            log_print=print,
        )
    except Exception as e:  # noqa: BLE001
        print(e, file=sys.stderr)
        return 1

    return 2 if result.error_count else 0


if __name__ == "__main__":
    raise SystemExit(main())
