"""Configuration-driven aggregate checks without collecting raw row values."""
from __future__ import annotations

import csv
import json
import math
import re
import sqlite3
from contextlib import contextmanager
from pathlib import Path

RULES = {"not_null", "not_blank", "unique", "accepted_values", "number_range",
         "regex", "foreign_key", "row_count"}

class ValidationError(ValueError):
    """Invalid input, schema or configuration."""


def identifier(value):
    if not isinstance(value, str) or not value or "\x00" in value:
        raise ValidationError("Identifiers must be non-empty strings without NUL characters")
    return '"' + value.replace('"', '""') + '"'


def numeric(value):
    if value is None or isinstance(value, bytes):
        return None
    try:
        parsed = float(value)
        return parsed if math.isfinite(parsed) else None
    except (ValueError, TypeError, OverflowError):
        return None


def _matches(value, pattern):
    if value is None or isinstance(value, bytes):
        return 0
    return int(re.fullmatch(pattern, str(value)) is not None)


def _register(connection):
    connection.create_function("sqldv_number", 1, numeric)
    connection.create_function("sqldv_matches", 2, _matches)
    connection.execute("PRAGMA trusted_schema = OFF")


@contextmanager
def open_source(path, table="data"):
    path = Path(path).resolve()
    if not path.is_file():
        raise ValidationError(f"Input file does not exist: {path}")
    if path.suffix.lower() == ".csv":
        conn = sqlite3.connect(":memory:", isolation_level=None)
        try:
            with path.open(encoding="utf-8-sig", newline="") as f:
                reader = csv.reader(f, strict=True)
                try:
                    headers = next(reader)
                except StopIteration:
                    raise ValidationError("CSV is empty; a header row is required")
                if not headers or any(not h.strip() for h in headers):
                    raise ValidationError("CSV headers must be non-empty")
                if len(set(h.casefold() for h in headers)) != len(headers):
                    raise ValidationError("CSV headers must be unique (case insensitive)")
                columns = ", ".join(identifier(h) + " TEXT" for h in headers)
                conn.execute(f"CREATE TABLE {identifier(table)} ({columns})")
                statement = f"INSERT INTO {identifier(table)} VALUES ({','.join(['?'] * len(headers))})"
                conn.execute("BEGIN")
                for row in reader:
                    if len(row) != len(headers):
                        raise ValidationError(f"CSV record ending at line {reader.line_num} has {len(row)} fields; expected {len(headers)}")
                    conn.execute(statement, [v if v != "" else None for v in row])
            conn.commit()
            _register(conn)
            conn.execute("PRAGMA query_only = ON")
            yield conn
        finally:
            conn.close()
    else:
        conn = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, isolation_level=None)
        try:
            _register(conn)
            conn.execute("PRAGMA query_only = ON")
            yield conn
        finally:
            conn.close()


def load_config(path):
    with Path(path).open(encoding="utf-8") as f:
        config = json.load(f)
    if not isinstance(config, dict):
        raise ValidationError("Configuration must be a JSON object")
    if set(config) - {"version", "checks"}:
        raise ValidationError("Unknown configuration keys")
    if config.get("version") != 1:
        raise ValidationError("Configuration version must be 1")
    checks = config.get("checks")
    if not isinstance(checks, list) or not checks:
        raise ValidationError("Configuration must contain a non-empty checks list")
    return checks


def _columns(conn, table):
    # Restrict to ordinary tables: views may contain user-supplied expressions.
    existing = conn.execute(
        "SELECT name FROM sqlite_schema WHERE type='table' AND name=? COLLATE NOCASE",
        (table,)).fetchone()
    if existing is None:
        raise ValidationError(f"Table not found: {table!r}")
    return {row[1].casefold() for row in conn.execute(f"PRAGMA table_info({identifier(table)})")}


def _column(columns, name):
    q = identifier(name)
    if name.casefold() not in columns:
        raise ValidationError(f"Column not found: {name!r}")
    return q


def _bounds(check, *, integer=False):
    lower, upper = check.get("min"), check.get("max")
    if lower is None and upper is None:
        raise ValidationError("At least min or max is required")
    for value in (lower, upper):
        if value is None:
            continue
        if type(value) not in (int, float) or numeric(value) is None:
            raise ValidationError("Bounds must be finite numbers")
        if integer and (type(value) is not int or value < 0):
            raise ValidationError("Row-count bounds must be non-negative integers")
    if lower is not None and upper is not None and lower > upper:
        raise ValidationError("min cannot exceed max")
    return lower, upper


def _count(conn, sql, params=()):
    return conn.execute(sql, params).fetchone()[0]


def evaluate_check(conn, check):
    if not isinstance(check, dict):
        raise ValidationError("Each check must be an object")
    kind = check.get("rule")
    if not isinstance(kind, str) or kind not in RULES:
        raise ValidationError(f"Unsupported rule: {kind!r}")
    extra = {
        "not_null": {"column"}, "not_blank": {"column"},
        "unique": {"column", "columns"}, "accepted_values": {"column", "values"},
        "number_range": {"column", "min", "max"}, "regex": {"column", "pattern"},
        "foreign_key": {"column", "reference_table", "reference_column"},
        "row_count": {"min", "max"},
    }[kind]
    if set(check) - ({"name", "rule", "table"} | extra):
        raise ValidationError(f"Unknown keys for {kind}")
    name = check.get("name")
    if not isinstance(name, str) or not name.strip():
        raise ValidationError("Every check requires a non-empty name")
    table = check.get("table")
    t = identifier(table)
    columns = _columns(conn, table)
    row_count = _count(conn, f"SELECT COUNT(*) FROM {t}")
    params = ()
    if kind == "row_count":
        lo, hi = _bounds(check, integer=True)
        violations = int((lo is not None and row_count < lo) or
                         (hi is not None and row_count > hi))
    elif kind == "unique":
        if "columns" in check and "column" in check:
            raise ValidationError("Use either column or columns, not both")
        names = check.get("columns", [check.get("column")])
        if not isinstance(names, list) or not names:
            raise ValidationError("Unique requires a non-empty columns list or a column")
        quoted = [_column(columns, c) for c in names]
        if len(set(c.casefold() for c in names)) != len(names):
            raise ValidationError("Unique columns cannot repeat")
        group = ", ".join(quoted)
        non_null = " AND ".join(c + " IS NOT NULL" for c in quoted)
        violations = _count(conn, f"SELECT COALESCE(SUM(n - 1), 0) FROM (SELECT COUNT(*) n FROM {t} WHERE {non_null} GROUP BY {group} HAVING n > 1)")
    else:
        c = _column(columns, check.get("column"))
        if kind == "not_null":
            predicate = f"{c} IS NULL"
        elif kind == "not_blank":
            predicate = f"{c} IS NULL OR TRIM(CAST({c} AS TEXT), char(9)||char(10)||char(13)||' ') = ''"
        elif kind == "accepted_values":
            values = check.get("values")
            if not isinstance(values, list) or not values or any(
                type(v) not in (str, int, float, bool) or
                (type(v) in (int, float) and numeric(v) is None) for v in values
            ):
                raise ValidationError("accepted_values requires a non-empty list of finite scalar values")
            predicate = f"{c} IS NOT NULL AND {c} NOT IN ({','.join(['?'] * len(values))})"
            params = tuple(values)
        elif kind == "number_range":
            lo, hi = _bounds(check)
            parts = [f"sqldv_number({c}) IS NULL"]
            p = []
            if lo is not None:
                parts.append(f"sqldv_number({c}) < ?")
                p.append(lo)
            if hi is not None:
                parts.append(f"sqldv_number({c}) > ?")
                p.append(hi)
            predicate = f"{c} IS NOT NULL AND ({' OR '.join(parts)})"
            params = tuple(p)
        elif kind == "regex":
            pattern = check.get("pattern")
            if not isinstance(pattern, str):
                raise ValidationError("regex requires a string pattern")
            try:
                re.compile(pattern)
            except re.error as exc:
                raise ValidationError(f"Invalid regex: {exc}") from exc
            predicate = f"{c} IS NOT NULL AND sqldv_matches({c}, ?) = 0"
            params = (pattern,)
        elif kind == "foreign_key":
            rt = check.get("reference_table")
            rq = identifier(rt)
            rc = _column(_columns(conn, rt), check.get("reference_column"))
            predicate = f"src.{c} IS NOT NULL AND NOT EXISTS (SELECT 1 FROM {rq} AS ref WHERE ref.{rc} = src.{c})"
        violations = _count(conn, f"SELECT COUNT(*) FROM {t} AS src WHERE {predicate}", params)
    return {"name": name, "rule": kind, "table": table,
            "rows": row_count, "violations": violations,
            "status": "PASS" if violations == 0 else "FAIL"}


def validate(conn, checks):
    results = []
    names = set()
    # Keep all checks on one read snapshot, and never commit to the source.
    conn.execute("BEGIN")
    try:
        for check in checks:
            result = evaluate_check(conn, check)
            if result["name"] in names:
                raise ValidationError(f"Duplicate check name: {result['name']!r}")
            names.add(result["name"])
            results.append(result)
    finally:
        conn.rollback()
    failed = sum(r["status"] == "FAIL" for r in results)
    return {"version": 1, "summary": {"checks": len(results),
            "passed": len(results) - failed, "failed": failed}, "results": results}
