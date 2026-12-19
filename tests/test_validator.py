import io
import json
import sqlite3
import tempfile
import unittest
from contextlib import redirect_stdout, redirect_stderr
from pathlib import Path

from sqldv.cli import main
from sqldv.validator import ValidationError, open_source, validate, load_config


def rule(kind, **kwargs):
    return {"name": kind, "rule": kind, "table": "trades", **kwargs}


class ValidatorTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.db = self.root / "sample.db"
        conn = sqlite3.connect(self.db)
        conn.executescript("""
            CREATE TABLE trades (id TEXT, qty, currency TEXT, note TEXT);
            INSERT INTO trades VALUES ('T001', 5, 'USD', 'fine');
            INSERT INTO trades VALUES ('T002', 0, 'EUR', '  ');
            INSERT INTO trades VALUES ('T002', 'bad', 'XXX', NULL);
            INSERT INTO trades VALUES (NULL, NULL, 'USD', 'ok');
            CREATE TABLE currencies (code TEXT PRIMARY KEY);
            INSERT INTO currencies VALUES ('USD'), ('EUR');
            CREATE TABLE "quote""table" ("odd""column" TEXT);
            INSERT INTO "quote""table" VALUES ('x');
        """)
        conn.close()

    def test_all_rule_types(self):
        checks = [
            rule("not_null", column="id"),
            rule("not_blank", column="note"),
            rule("unique", column="id"),
            rule("accepted_values", column="currency", values=["USD", "EUR"]),
            rule("number_range", column="qty", min=1, max=10),
            rule("regex", column="id", pattern="T[0-9]{3}"),
            rule("foreign_key", column="currency", reference_table="currencies", reference_column="code"),
            rule("row_count", min=1, max=4)
        ]
        with open_source(self.db) as conn:
            report = validate(conn, checks)
        self.assertEqual([r["violations"] for r in report["results"]], [1,2,1,1,2,0,1,0])
        self.assertEqual(report["summary"], {"checks":8, "passed":2, "failed":6})

    def test_read_only(self):
        original = self.db.read_bytes()
        with open_source(self.db) as conn:
            with self.assertRaises(sqlite3.OperationalError):
                conn.execute("DELETE FROM trades")
            validate(conn, [rule("row_count", min=1)])
        self.assertEqual(self.db.read_bytes(), original)

    def test_csv_null_and_numeric(self):
        file = self.root / "data.csv"
        file.write_text("id,qty\nA,7\nB,not_numeric\nC,\n", encoding="utf-8")
        with open_source(file, "trades") as conn:
            report = validate(conn, [rule("not_null", column="qty"),
                                     rule("number_range", column="qty", min=1)])
        self.assertEqual([r["violations"] for r in report["results"]], [1,1])

    def test_csv_quoted_header_and_values(self):
        file = self.root / "data.csv"
        file.write_text('"a,b",id\n"hello, world",1\n', encoding="utf-8")
        with open_source(file, "trades") as conn:
            self.assertEqual(validate(conn, [rule("not_null", column="a,b")])["summary"]["passed"], 1)

    def test_csv_rejects_malformed_rows(self):
        file = self.root / "bad.csv"
        file.write_text("a,b\n1\n", encoding="utf-8")
        with self.assertRaises(ValidationError):
            with open_source(file):
                pass

    def test_duplicate_headers(self):
        file = self.root / "bad.csv"
        file.write_text("ID,id\nx,y\n", encoding="utf-8")
        with self.assertRaises(ValidationError):
            with open_source(file):
                pass

    def test_composite_uniqueness(self):
        with open_source(self.db) as conn:
            report = validate(conn, [rule("unique", columns=["id","currency"])])
        self.assertEqual(report["results"][0]["violations"], 0)

    def test_quoted_identifier(self):
        check = {"name":"quoted", "rule":"not_null", "table":'quote"table', "column":'odd"column'}
        with open_source(self.db) as conn:
            self.assertEqual(validate(conn, [check])["summary"]["passed"], 1)

    def test_unknown_column(self):
        with open_source(self.db) as conn:
            with self.assertRaises(ValidationError):
                validate(conn, [rule("not_null", column="missing")])

    def test_unknown_keys(self):
        with open_source(self.db) as conn:
            with self.assertRaises(ValidationError):
                validate(conn, [rule("not_null", column="id", typo=True)])

    def test_invalid_bounds(self):
        with open_source(self.db) as conn:
            with self.assertRaises(ValidationError):
                validate(conn, [rule("number_range", column="qty", min=5, max=2)])

    def test_invalid_regex(self):
        with open_source(self.db) as conn:
            with self.assertRaises(ValidationError):
                validate(conn, [rule("regex", column="id", pattern="[")])

    def test_duplicate_check_names(self):
        with open_source(self.db) as conn:
            with self.assertRaises(ValidationError):
                validate(conn, [rule("row_count", min=1), rule("row_count", min=2)])

    def test_empty_config(self):
        p = self.root / "config.json"
        p.write_text('{"version":1,"checks":[]}', encoding="utf-8")
        with self.assertRaises(ValidationError):
            load_config(p)

    def test_cli_pass_fail_error(self):
        p = self.root / "config.json"
        p.write_text(json.dumps({"version":1,"checks":[rule("row_count", min=1)]}))
        with redirect_stdout(io.StringIO()) as out:
            code = main([str(self.db), str(p), "--format", "json"])
        self.assertEqual(code,0)
        self.assertEqual(json.loads(out.getvalue())["summary"]["passed"],1)
        p.write_text(json.dumps({"version":1,"checks":[rule("not_null", column="id")]}))
        with redirect_stdout(io.StringIO()):
            self.assertEqual(main([str(self.db), str(p)]),1)
        with redirect_stderr(io.StringIO()):
            self.assertEqual(main([str(self.db), str(self.root/"missing.json")]),2)

if __name__ == "__main__":
    unittest.main()
