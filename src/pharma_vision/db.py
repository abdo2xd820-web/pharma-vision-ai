"""Migration runner (SQLite for Phase 0; same SQL targets PostgreSQL)."""
from __future__ import annotations

import argparse
import sqlite3
from pathlib import Path


def apply_migrations(db_path: str, migrations_dir: str) -> list[str]:
    """Apply *.sql migrations in filename order. Returns applied filenames."""
    conn = sqlite3.connect(db_path)
    try:
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute(
            "CREATE TABLE IF NOT EXISTS schema_migrations ("
            " filename TEXT PRIMARY KEY, applied_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)"
        )
        applied = {row[0] for row in conn.execute("SELECT filename FROM schema_migrations")}
        newly_applied: list[str] = []
        for path in sorted(Path(migrations_dir).glob("*.sql")):
            if path.name in applied:
                continue
            conn.executescript(path.read_text(encoding="utf-8"))
            conn.execute("INSERT INTO schema_migrations(filename) VALUES (?)", (path.name,))
            newly_applied.append(path.name)
        conn.commit()
        return newly_applied
    finally:
        conn.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Apply PHARMA VISION AI migrations")
    parser.add_argument("--db", required=True)
    parser.add_argument("--migrations", required=True)
    args = parser.parse_args()
    applied = apply_migrations(args.db, args.migrations)
    print("applied:", applied if applied else "(already up to date)")


if __name__ == "__main__":
    main()
