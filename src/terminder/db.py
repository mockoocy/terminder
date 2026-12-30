import os
import sqlite3
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING

from .models import Todo

if TYPE_CHECKING:
    from collections.abc import Iterator


def default_db_path() -> Path:
    base = os.environ.get("XDG_DATA_HOME")
    root = Path(base) if base else Path.home() / ".local" / "share"
    return root / "terminder" / "terminder.db"


def _row_to_todo(row: sqlite3.Row) -> Todo:
    due_raw: str | None = row["due"]
    return Todo(
        id=row["id"],
        title=row["title"],
        done=bool(row["done"]),
        due=datetime.fromisoformat(due_raw) if due_raw else None,
        created_at=datetime.fromisoformat(row["created_at"]),
        notes=row["notes"] or "",
    )


def _to_iso(dt: datetime) -> str:
    if dt.tzinfo is None:
        msg = "datetime must be timezone-aware"
        raise ValueError(msg)
    return dt.isoformat()


@contextmanager
def connect(path: Path | None = None) -> Iterator[sqlite3.Connection]:
    db_path = path or default_db_path()
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        _init_schema(conn)
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _init_schema(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS todos (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            title       TEXT    NOT NULL,
            done        INTEGER NOT NULL DEFAULT 0,
            due         TEXT,
            created_at  TEXT    NOT NULL,
            notes       TEXT    NOT NULL DEFAULT ''
        )
        """,
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_todos_due ON todos(due)")
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(todos)")}
    if "notes" not in cols:
        conn.execute("ALTER TABLE todos ADD COLUMN notes TEXT NOT NULL DEFAULT ''")


def add_todo(
    conn: sqlite3.Connection,
    title: str,
    due: datetime | None,
    notes: str = "",
) -> Todo:
    now = datetime.now(UTC)
    cur = conn.execute(
        "INSERT INTO todos (title, done, due, created_at, notes) "
        "VALUES (?, 0, ?, ?, ?)",
        (title, _to_iso(due) if due else None, _to_iso(now), notes),
    )
    return Todo(
        id=cur.lastrowid,
        title=title,
        done=False,
        due=due,
        created_at=now,
        notes=notes,
    )


def remove_todo(conn: sqlite3.Connection, todo_id: int) -> bool:
    cur = conn.execute("DELETE FROM todos WHERE id = ?", (todo_id,))
    return cur.rowcount > 0


def set_done(conn: sqlite3.Connection, todo_id: int, *, done: bool) -> bool:
    cur = conn.execute("UPDATE todos SET done = ? WHERE id = ?", (int(done), todo_id))
    return cur.rowcount > 0


def set_title(conn: sqlite3.Connection, todo_id: int, title: str) -> bool:
    cur = conn.execute("UPDATE todos SET title = ? WHERE id = ?", (title, todo_id))
    return cur.rowcount > 0


def set_due(conn: sqlite3.Connection, todo_id: int, due: datetime | None) -> bool:
    cur = conn.execute(
        "UPDATE todos SET due = ? WHERE id = ?",
        (_to_iso(due) if due else None, todo_id),
    )
    return cur.rowcount > 0


def set_notes(conn: sqlite3.Connection, todo_id: int, notes: str) -> bool:
    cur = conn.execute("UPDATE todos SET notes = ? WHERE id = ?", (notes, todo_id))
    return cur.rowcount > 0


def count_open(conn: sqlite3.Connection) -> int:
    row = conn.execute("SELECT COUNT(*) AS n FROM todos WHERE done = 0").fetchone()
    return int(row["n"])


def list_todos(conn: sqlite3.Connection) -> list[Todo]:
    rows = conn.execute(
        """
        SELECT id, title, done, due, created_at, notes
        FROM todos
        ORDER BY done ASC,
                 CASE WHEN due IS NULL THEN 1 ELSE 0 END,
                 due ASC,
                 created_at ASC
        """,
    ).fetchall()
    return [_row_to_todo(r) for r in rows]


def assignments_due_until(conn: sqlite3.Connection, end: datetime) -> list[Todo]:
    rows = conn.execute(
        """
        SELECT id, title, done, due, created_at, notes
        FROM todos
        WHERE due IS NOT NULL
          AND done = 0
          AND due <= ?
        ORDER BY due ASC
        """,
        (_to_iso(end),),
    ).fetchall()
    return [_row_to_todo(r) for r in rows]
