"""Command line: siteaudit example.com"""

from __future__ import annotations

import argparse
import sys

from . import __version__, render
from .audit import audit


def _read_targets(args):
    targets = list(args.targets)
    if args.from_file:
        with open(args.from_file, encoding="utf-8") as handle:
            for line in handle:
                line = line.split("#", 1)[0].strip()
                if line:
                    targets.append(line)
    return targets


def build_parser():
    parser = argparse.ArgumentParser(
        prog="siteaudit",
        description=(
            "Check a website for broken navigation links, pages that promise a form "
            "and have none, and the contact email that is actually publishable."
        ),
    )
    parser.add_argument("targets", nargs="*", metavar="SITE", help="domain or URL, e.g. example.com")
    parser.add_argument("--from", dest="from_file", metavar="FILE",
                        help="read one domain per line from FILE (# comments allowed)")
    parser.add_argument("--json", dest="json_path", metavar="FILE", help="also write the full report as JSON")
    parser.add_argument("--csv", dest="csv_path", metavar="FILE", help="also write one row per site as CSV")
    parser.add_argument("--max-links", type=int, default=25, metavar="N",
                        help="check at most N links from the homepage (default 25)")
    parser.add_argument("--timeout", type=float, default=15.0, metavar="SECONDS",
                        help="per-request timeout (default 15)")
    parser.add_argument("--workers", type=int, default=6, metavar="N",
                        help="parallel requests (default 6)")
    parser.add_argument("--show-ok", action="store_true", help="list the links and pages that passed too")
    parser.add_argument("--insecure", action="store_true",
                        help="do not verify TLS certificates (expired certs are common on small sites)")
    parser.add_argument("--strict", action="store_true",
                        help="exit 1 if any site has a finding, for cron and CI")
    parser.add_argument("--quiet", action="store_true", help="no progress notes on stderr")
    parser.add_argument("--version", action="version", version=f"siteaudit {__version__}")
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    targets = _read_targets(args)
    if not targets:
        print("siteaudit: give at least one domain, or --from FILE", file=sys.stderr)
        return 2

    def note(message):
        if not args.quiet:
            print(f"  ... {message}", file=sys.stderr)

    reports = []
    if not args.quiet and not args.json_path and not args.csv_path:
        print(render.banner())
    for index, target in enumerate(targets):
        if not args.quiet:
            print(f"  ... {target}", file=sys.stderr)
        try:
            reports.append(
                audit(
                    target,
                    max_links=args.max_links,
                    timeout=args.timeout,
                    insecure=args.insecure,
                    workers=args.workers,
                    on_note=note,
                )
            )
        except ValueError as exc:
            print(f"siteaudit: {target}: {exc}", file=sys.stderr)
            continue
        if index + 1 < len(targets):
            print("", file=sys.stderr)

    for position, report in enumerate(reports):
        if position:
            print()
        print("\n".join(render.text(report, show_ok=args.show_ok)))

    if args.json_path:
        render.write_json(reports, args.json_path)
        print(f"\njson written to {args.json_path}", file=sys.stderr)
    if args.csv_path:
        render.write_csv(reports, args.csv_path)
        print(f"csv written to {args.csv_path}", file=sys.stderr)

    if args.strict and any(report.findings for report in reports):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
