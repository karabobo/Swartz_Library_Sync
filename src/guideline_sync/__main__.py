from __future__ import annotations

import argparse
import asyncio
import logging
import sys

from .config import Settings
from .runner import run_sync


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Collect Open-Access ASCO & ESMO Clinical Practice Guidelines.")
    p.add_argument("--orgs", default="", help="Comma-separated orgs (ASCO,ESMO)")
    p.add_argument("--min-year", type=int, default=None, help="Minimum publication year (default: 2023)")
    p.add_argument("--limit", type=int, default=None, help="Max new PDFs to download/upload")
    p.add_argument("--dry-run", action="store_true", help="Discover and print candidates without uploading")
    p.add_argument("--verbose", action="store_true", help="Enable debug logging")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)
    settings = Settings.from_env()
    if args.orgs:
        settings.orgs = tuple(o.strip().upper() for o in args.orgs.split(",") if o.strip())
    if args.min_year is not None:
        settings.min_year = args.min_year
    if args.limit is not None:
        settings.limit = args.limit
    if args.dry_run:
        settings.dry_run = True

    summary = asyncio.run(run_sync(settings))
    print(
        f"Summary: discovered={summary.discovered} skipped={summary.skipped} "
        f"unavailable={summary.unavailable} uploaded={len(summary.uploaded)} "
        f"dry_run={len(summary.dry_run_candidates)} failed={len(summary.failed)} errors={len(summary.errors)}"
    )
    for item in summary.dry_run_candidates[:30]:
        d = item.doc
        print(f"  [DRY-RUN] {d.org:4s} | {d.year} | {item.channel:16s} | {item.filename}")
    for item in summary.uploaded[:30]:
        d = item.doc
        print(f"  [UPLOADED] {d.org:4s} | {d.year} | {item.channel:16s} | {item.filename} ({item.size_bytes // 1024} KB)")
    for err in summary.errors:
        print(f"  [ERR] {err}", file=sys.stderr)
    return 1 if (summary.discovered == 0 and summary.errors) else 0


if __name__ == "__main__":
    raise SystemExit(main())
