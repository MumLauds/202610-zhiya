"""List every SQLite execute call in the application, database tools and release helpers."""
import argparse
import ast
import csv
import re
import sqlite3
import sys
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[2]
PRODUCT = ("backend/app", "database", "infra/hk")
DML = {"SELECT", "WITH", "INSERT", "REPLACE", "UPDATE", "DELETE"}


def callsites():
    for directory in PRODUCT:
        for path in sorted((ROOT / directory).rglob("*.py")):
            if "tests" in path.parts or path.name.startswith("test_"):
                continue
            tree = ast.parse(path.read_text(encoding="utf-8-sig"))
            for call in sorted(ast.walk(tree), key=lambda node: getattr(node, "lineno", 0)):
                if isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute):
                    if call.func.attr in {"execute", "executemany", "executescript"} and call.args:
                        yield path.relative_to(ROOT).as_posix(), call


def describe(conn, call):
    argument = call.args[0]
    if not isinstance(argument, ast.Constant) or not isinstance(argument.value, str):
        return "composed", "", "", ast.unparse(argument)
    sql = argument.value.strip()
    operation = sql.split(None, 1)[0].upper() if sql else ""
    if operation not in DML:
        return "schema/transaction", operation, "", ""
    # EXPLAIN prepares application statements without executing writes.
    try:
        named = re.findall(r":([a-zA-Z_]\w*)", sql)
        bindings = {name: None for name in named} if named else [None] * sql.count("?")
        rows = conn.execute("EXPLAIN QUERY PLAN " + sql, bindings).fetchall()
    except sqlite3.Error as exc:
        return "requires runtime schema/bindings", operation, str(exc), ""
    return "prepared", operation, " | ".join(str(row[3]) for row in rows), ""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, help="CSV report; defaults to standard output")
    args = parser.parse_args()
    stream = args.out.open("w", encoding="utf-8", newline="") if args.out else sys.stdout
    try:
        sys.path.insert(0, str(ROOT / "backend"))
        from app.db.yaya_agent import SCHEMA
        with TemporaryDirectory(prefix="zhiya-query-plans-") as temp, closing(sqlite3.connect(":memory:")) as conn:
            conn.executescript((ROOT / "database/schema.sql").read_text(encoding="utf-8-sig"))
            for ddl in SCHEMA:
                conn.execute(ddl)
            prior = Path(temp) / "prior.sqlite3"
            with closing(sqlite3.connect(prior)) as saved:
                conn.backup(saved)
            conn.execute("ATTACH DATABASE ? AS prior", (str(prior),))
            writer = csv.writer(stream, lineterminator="\n")
            writer.writerow(("source", "line", "method", "classification", "operation", "plan_or_reason", "composed_expression"))
            for path, call in callsites():
                writer.writerow((path, call.lineno, call.func.attr, *describe(conn, call)))
    finally:
        if args.out:
            stream.close()


if __name__ == "__main__":
    main()
