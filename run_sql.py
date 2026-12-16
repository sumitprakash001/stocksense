"""Run the queries in sql/analysis.sql. All of them: python run_sql.py   One: python run_sql.py q2"""
import re
import sys
from pathlib import Path

from sqlalchemy import text

SQL_FILE = Path(__file__).parent / "sql" / "analysis.sql"


def load_queries():
    """Return {"q1": "SELECT ..."}. A question with no query yet gives an empty string."""
    parts = re.split(r"^-- name: (\w+)\s*$", SQL_FILE.read_text(encoding="utf-8"), flags=re.M)[1:]
    strip = lambda body: "\n".join(l for l in body.splitlines() if not l.strip().startswith("--")).strip()
    return {name: strip(body).rstrip(";") for name, body in zip(parts[::2], parts[1::2])}


if __name__ == "__main__":
    from app.database import engine

    wanted = sys.argv[1:]
    with engine.connect() as con:
        for name, query in load_queries().items():
            if wanted and name not in wanted:
                continue
            print(f"\n== {name} ==")
            if not query:
                print("not written yet")
                continue
            result = con.execute(text(query))
            print(" | ".join(result.keys()))
            rows = result.fetchall()
            for row in rows[:15]:
                print(" | ".join(str(v) for v in row))
            if len(rows) > 15:
                print(f"... {len(rows) - 15} more rows")
