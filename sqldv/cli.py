"""Command-line interface; output never includes raw data values."""
import argparse
import csv
import json
import sqlite3
import sys

from . import __version__
from .validator import ValidationError, load_config, open_source, validate


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="sqldv", description="Validate SQLite or CSV data against JSON rules.")
    parser.add_argument("--version", action="version", version=__version__)
    parser.add_argument("source", help="SQLite database or UTF-8 CSV file")
    parser.add_argument("config", help="JSON validation rules")
    parser.add_argument("--csv-table", default="data", help="Name for CSV table (default: data)")
    parser.add_argument("--format", choices=["text", "json"], default="text")
    args = parser.parse_args(argv)
    try:
        checks = load_config(args.config)
        with open_source(args.source, args.csv_table) as connection:
            report = validate(connection, checks)
    except (ValidationError, OSError, UnicodeError, sqlite3.Error, csv.Error, ValueError) as exc:
        print(f"sqldv error: {exc}", file=sys.stderr)
        return 2
    if args.format == "json":
        print(json.dumps(report, indent=2, ensure_ascii=True))
    else:
        for result in report["results"]:
            print(f'{result["status"]:4}  {result["name"]}: '
                  f'{result["violations"]} violation(s); {result["rows"]} row(s)')
        s = report["summary"]
        print(f'{s["passed"]}/{s["checks"]} checks passed; {s["failed"]} failed')
    return 1 if report["summary"]["failed"] else 0
