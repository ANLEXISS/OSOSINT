"""Command-line interface."""

from __future__ import annotations

import argparse
from contextlib import closing
import json
import sqlite3
import sys
from pathlib import Path

from .analysis import analyze
from .exchange import export_exchange
from .db import SCHEMA_VERSION, audit, connect, create_case, initialize, review
from .graph import export_graph, write_html, write_json
from .importer import import_jsonl
from .learning import exchange


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="osint-core", description="Local provenance-preserving OSINT case graph")
    p.add_argument("--db", default="workspace/osint-core.sqlite3", help="SQLite database path")
    sub = p.add_subparsers(dest="command", required=True)
    sub.add_parser("init", help="initialize the database")
    case = sub.add_parser("case", help="create a case")
    case.add_argument("title")
    case.add_argument("--description", default="")
    imp = sub.add_parser("import-normalized", help="transactionally import normalized JSONL")
    imp.add_argument("case_id", type=int)
    imp.add_argument("path", type=Path)
    structured = sub.add_parser("import-structured", help="normalize and classify structured JSONL")
    structured.add_argument("case_id", type=int)
    structured.add_argument("path", type=Path)
    board = sub.add_parser("export-board", help="export a versioned Investigation Board exchange")
    board.add_argument("case_id", type=int)
    board.add_argument("path", type=Path)
    board.add_argument("--producer", required=True, help="persistent UUID assigned to this Core database")
    analysis = sub.add_parser("analyze", help="find identity, corroboration and contradiction candidates")
    analysis.add_argument("case_id", type=int)
    rev = sub.add_parser("review", help="record a review status and its history")
    rev.add_argument("case_id", type=int)
    rev.add_argument("key")
    rev.add_argument("status", choices=("accepted", "rejected", "disputed", "unreviewed"))
    rev.add_argument("--reviewer", required=True)
    rev.add_argument("--note", default="")
    pyg = sub.add_parser("export-pyg", help="export a single-layer heterogeneous graph")
    pyg.add_argument("case_id", type=int)
    pyg.add_argument("path", type=Path)
    pyg.add_argument("--layer", default="evidence", choices=("evidence", "hypothesis"))
    pyg.add_argument("--seed", action="append", default=[])
    pyg.add_argument("--hops", type=int, default=1)
    expj = sub.add_parser("export-json", help="export a typed case graph")
    expj.add_argument("case_id", type=int)
    expj.add_argument("path", type=Path)
    exph = sub.add_parser("export-html", help="export a self-contained interactive graph")
    exph.add_argument("case_id", type=int)
    exph.add_argument("path", type=Path)
    aud = sub.add_parser("audit", help="check SQLite and provenance-layer integrity")
    aud.add_argument("--case-id", type=int)
    return p


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    db_path = Path(args.db)
    try:
        if args.command == "init":
            initialize(db_path)
            print(f"Initialized {db_path}")
            return 0
        if not db_path.exists():
            print(f"Database does not exist: {db_path}. Run 'init' first.", file=sys.stderr)
            return 2
        with closing(connect(db_path)) as conn, conn:
            version = conn.execute("SELECT value FROM meta WHERE key='schema_version'").fetchone()
            if not version or version[0] != SCHEMA_VERSION:
                raise ValueError("Run 'init' to upgrade this database")
            if args.command in ("audit", "analyze", "export-json", "export-html", "export-pyg", "export-board"):
                conn.execute("BEGIN")
            if args.command == "case":
                case_id = create_case(conn, args.title, args.description)
                print(case_id)
            elif args.command in ("import-normalized", "import-structured"):
                print(import_jsonl(conn, args.case_id, args.path, structured=args.command == "import-structured"))
            elif args.command == "analyze":
                print(json.dumps(analyze(conn, args.case_id), ensure_ascii=False, indent=2))
            elif args.command == "review":
                review(conn, args.case_id, args.key, args.status, args.reviewer, args.note)
            elif args.command == "export-board":
                write_json(export_exchange(conn, args.case_id, args.producer), args.path)
                print(args.path)
            elif args.command == "export-pyg":
                graph = export_graph(conn, args.case_id)
                write_json(exchange(graph, args.layer, seeds=args.seed, hops=args.hops), args.path)
                print(args.path)
            elif args.command == "export-json":
                write_json(export_graph(conn, args.case_id), args.path)
                print(args.path)
            elif args.command == "export-html":
                write_html(export_graph(conn, args.case_id), args.path)
                print(args.path)
            elif args.command == "audit":
                report = audit(conn, args.case_id)
                print(json.dumps(report, ensure_ascii=False, indent=2))
                return 0 if report["ok"] else 1
        return 0
    except (ValueError, OSError, sqlite3.Error) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

