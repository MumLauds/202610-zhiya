"""Install and validate the team-library review table before the application serves requests."""
import logging
import re
import sqlite3
from contextlib import closing

from app.core.config import ROOT
from app.db.connection import STARTUP_TABLES, connect

TABLE = "library_edition_reviews"
MIGRATION = ROOT / "database" / "migrations" / "library_edition_reviews.sql"
logger = logging.getLogger(__name__)

# SQLite exposes columns and foreign keys through pragmas, but not CHECK expressions.
# Compare the stored column/constraint list with the shipped DDL, preserving string literals.
_SQL_TOKENS = re.compile(r"""'(?:''|[^'])*'|"(?:""|[^"])*"|--[^\n]*|/\*.*?\*/|\w+|[^\s]""", re.DOTALL)


def _definition(sql: str) -> list[str]:
    tokens = [token if token.startswith(("'", '"')) else token.lower()
              for token in _SQL_TOKENS.findall(sql) if not token.startswith(("--", "/*"))]
    return tokens[tokens.index("("):] if "(" in tokens else []


def migrate() -> None:
    try:
        ddl = MIGRATION.read_text(encoding="utf-8").strip().removesuffix(";")
        with closing(connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            tables = {row[0] for row in db.execute("SELECT name FROM main.sqlite_schema WHERE type='table'")}
            if not STARTUP_TABLES <= tables:
                raise RuntimeError(f"{TABLE}: database lacks the Zhiya business schema")
            stored = db.execute("SELECT type, sql FROM main.sqlite_schema WHERE name=? COLLATE NOCASE", (TABLE,)).fetchone()
            created = stored is None
            if created:
                # The shipped migration contains exactly one CREATE statement. execute rejects batches.
                db.execute(ddl)
                stored = db.execute("SELECT type, sql FROM main.sqlite_schema WHERE name=?", (TABLE,)).fetchone()
            if stored is None or stored["type"] != "table" or _definition(stored["sql"]) != _definition(ddl):
                raise RuntimeError(f"{TABLE}: incompatible columns, defaults, constraints or STRICT declaration")
            if not created:
                # SQLite may accept BEGIN IMMEDIATE on a read-only file. This write probe touches zero rows.
                db.execute("UPDATE main.library_edition_reviews SET review_notes=review_notes WHERE 0")
            if db.execute("PRAGMA main.foreign_key_check").fetchone() is not None:
                raise RuntimeError(f"{TABLE}: foreign_key_check failed")
        if created:
            logger.info("Installed %s", TABLE)
    except (OSError, sqlite3.Error) as exc:
        raise RuntimeError(f"{TABLE}: startup migration failed: {exc}") from exc
