# SQL Data Validator

A lightweight, local CLI for detecting common data-quality problems before a
data import or downstream analysis. It reads SQLite databases and UTF-8 CSV
files, applies declarative JSON checks, and reports aggregate violation counts.

No account, internet connection, API key or runtime dependency is required.
The tool never changes the source database or CSV file. It does not include raw
row values in its validation report.

## Quick start

Requirements: Python 3.10 or newer. From the project folder:

```sh
python -m sqldv examples/trades.csv examples/trades.rules.json
```

The included fictional trade data has deliberate errors. The example should
report 3/7 passing checks and exit with status 1. A non-zero exit is expected.

For machine-readable output:

```sh
python -m sqldv examples/trades.csv examples/trades.rules.json --format json
```

Optional local installation (requires setuptools to build):

```sh
python -m pip install .
sqldv --help
```

On Windows, use `py` instead of `python` if necessary.

## Supported checks

| Rule | Required fields (besides name, rule, table) | What counts as a violation |
|---|---|---|
| not_null | column | A SQL NULL |
| not_blank | column | NULL, empty text, or text containing only spaces, tabs and line breaks |
| unique | column **or** columns | Additional rows in each duplicate group; NULL-containing keys ignored |
| accepted_values | column, values | Non-NULL value outside the provided list |
| number_range | column, min and/or max | Non-NULL non-numeric/non-finite value or numeric value outside inclusive bounds |
| regex | column, pattern | Non-NULL value which does not fully match a Python regular expression |
| foreign_key | column, reference_table, reference_column | Non-NULL value with no match in the reference column |
| row_count | min and/or max | One violation if the total row count falls outside inclusive bounds |

NULL is ignored by unique, accepted_values, number_range, regex and foreign_key
to keep missing-value validation separate. Add a not_null check where needed.
SQLite's native type affinity and comparison rules apply to equality checks.
CSV is loaded into a temporary in-memory SQLite table named `data` by default;
all CSV fields are text and empty fields become NULL. Use strings in CSV
accepted_values rules and number_range when validating numeric text.

## SQLite example

Create a JSON rules file:

```json
{
  "version": 1,
  "checks": [
    {"name": "Order identifiers", "rule": "unique", "table": "orders", "column": "order_id"},
    {"name": "Customer exists", "rule": "foreign_key", "table": "orders",
     "column": "customer_id", "reference_table": "customers", "reference_column": "id"}
  ]
}
```

Then run `python -m sqldv shop.sqlite3 rules.json`. Each table and column must
exist. There are no arbitrary SQL predicates or database write operations.

## Automation

Exit code | Meaning
---|---
0 | All checks passed
1 | One or more checks failed
2 | Invalid input or configuration, or a database error

Example: use a scheduled job or CI step to validate a file before importing it.
JSON output is versioned (currently 1) and includes a summary and the individual
check names, rules, status, row totals and violation counts.

## Testing

```sh
python -m unittest discover -v
```

## Scope and limitations

* Version 0.1 supports SQLite and CSV only; SQL Server, PostgreSQL and MySQL are
  not supported yet.
* CSV data is staged in memory; use modest files. A large CSV may exhaust RAM.
* Each check scans or aggregates the relevant data. Performance depends on table
  size and existing indexes; no large-scale benchmarks are claimed.
* Use only input databases and regular expressions you trust. There is no regex
  execution timeout, so a costly pattern may take a long time.
* Python's float conversion is used for numeric ranges. It is not appropriate
  for exact decimal or high-precision financial calculations.
* The tool reports aggregate counts, not row-level fixes. Configuration and error
  messages may include schema names or paths, but reports do not expose row values.
* Use sanitized or synthetic examples in bug reports; never upload employer or
  customer data to a public repository.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). Bug reports, test cases and documentation
improvements are welcome. This is an initial release; no adoption or production
readiness is claimed.

Licensed under the [MIT License](LICENSE).
