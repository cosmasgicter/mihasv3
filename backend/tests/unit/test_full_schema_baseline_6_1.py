"""The committed baseline ends with a statement and holds no psql meta-command (Spec B task 6.1).

Design section 7 point 3. ``pg_dump`` writes ``\\restrict`` / ``\\unrestrict`` lines
that a database cursor cannot execute, and ends with a comment-only trailer that
``_split_sql_statements`` would return as a final statement, which psycopg2
refuses ("can't execute an empty query"). The capture strips both; these tests
fail if either comes back.
"""

from __future__ import annotations

from pathlib import Path

BASELINE_PATH = Path(__file__).resolve().parents[2] / "scripts" / "00_full_schema.sql"


def _lines() -> list[str]:
    return BASELINE_PATH.read_text(encoding="utf-8").splitlines()


def test_no_line_starts_with_a_backslash():
    offenders = [number for number, line in enumerate(_lines(), start=1) if line.startswith("\\")]
    assert offenders == [], f"psql meta-command lines in 00_full_schema.sql: {offenders[:10]}"


def test_the_last_non_blank_line_ends_with_a_statement_terminator():
    last = [line for line in _lines() if line.strip()][-1]
    assert last.rstrip().endswith(";"), f"00_full_schema.sql must end with a statement, not {last!r}"
