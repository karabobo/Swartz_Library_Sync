from __future__ import annotations

import argparse
import asyncio
import logging
import sys
from pathlib import Path

from .config import Settings
from .runner import run_sync


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Collect public pharma & biotech congress posters and presentations.")
    p.add_argument("--sources", default="", help="Comma-separated source IDs to run (default: all enabled)")
    p.add_argument("--sources-file", default="", help="Path to sources.yaml")
    p.add_argument("--min-year", type=int, default=None, help="Minimum congress year to collect (default: 2025)")
    p.add_argument("--types", default="", help="Comma-separated doc types (poster,oral,presentation,abstract,publication)")
    p.add_argument("--limit", type=int, default=None, help="Max new PDFs to download/upload in this run")
    p.add_argument("--dry-run", action="store_true", help="Discover and print candidates without downloading or uploading")
    p.add_argument("--verbose", action="store_true", help="Enable debug logging")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    settings = Settings.from_env()
    if args.sources:
        settings.include_sources = tuple(s.strip().lower() for s in args.sources.split(",") if s.strip())
    if args.sources_file:
        settings.sources_file = Path(args.sources_file)
    if args.min_year is not None:
        settings.min_year = args.min_year
    if args.types:
        settings.include_types = tuple(t.strip().lower() for t in args.types.split(",") if t.strip())
    if args.limit is not None:
        settings.limit = args.limit
    if args.dry_run:
        settings.dry_run = True

    summary = asyncio.run(run_sync(settings))
    print(
        f"Summary: sources={summary.sources_scanned} discovered={summary.discovered} "
        f"filtered_out={summary.filtered_out} skipped={summary.skipped} "
        f"uploaded={len(summary.uploaded)} dry_run={len(summary.dry_run_candidates)} "
        f"failed={len(summary.failed)} source_errors={len(summary.source_errors)}"
    )
    for item in summary.dry_run_candidates[:30]:
        d = item.doc
        print(f"  [DRY-RUN] {d.company:20s} | {d.year or '----'} | {d.congress or '-':11s} | {d.doc_type:12s} | {item.filename}")
    for item in summary.uploaded[:30]:
        d = item.doc
        print(f"  [UPLOADED] {d.company:20s} | {d.year or '----'} | {d.congress or '-':11s} | {item.filename} ({item.size_bytes // 1024} KB)")
    for err in summary.source_errors:
        print(f"  [SOURCE-ERR] {err}", file=sys.stderr)
    return 1 if (summary.sources_scanned > 0 and len(summary.source_errors) == summary.sources_scanned) else 0


if __name__ == "__main__":
    raise SystemExit(main())
