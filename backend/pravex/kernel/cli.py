"""CLI for audit-chain verification: `pravex audit verify --tenant T --rooftop R`."""

from __future__ import annotations

import argparse
import sys

from pravex.config import get_settings
from pravex.kernel.audit import verify_audit_chain
from pravex.state.db import Database
from pravex.state.read import ReadRepository


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="pravex")
    sub = parser.add_subparsers(dest="cmd", required=True)
    audit_p = sub.add_parser("audit")
    audit_sub = audit_p.add_subparsers(dest="audit_cmd", required=True)
    verify_p = audit_sub.add_parser("verify")
    verify_p.add_argument("--tenant", required=True)
    verify_p.add_argument("--rooftop", required=True)
    verify_p.add_argument("--db-url", default=None)

    args = parser.parse_args(argv)
    if args.cmd == "audit" and args.audit_cmd == "verify":
        db = Database(args.db_url or get_settings().database_url)
        rows = ReadRepository(db).list_audit_rows(args.tenant, args.rooftop)
        ok, broken_seq = verify_audit_chain(rows)
        if ok:
            print(f"AUDIT_CHAIN_OK tenant={args.tenant} rooftop={args.rooftop} rows={len(rows)}")
            return 0
        print(f"AUDIT_CHAIN_BROKEN tenant={args.tenant} rooftop={args.rooftop} first_broken_seq={broken_seq}", file=sys.stderr)
        return 1
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
