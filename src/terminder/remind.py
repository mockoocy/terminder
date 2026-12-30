import os
import sys
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

from . import db
from .palette import ANSI_RESET, CATEGORY_HEX, ansi_fg, categorize

if TYPE_CHECKING:
    from .models import Todo


def _should_color() -> bool:
    return sys.stdout.isatty() and os.environ.get("NO_COLOR") is None


def _format_delta(due: datetime, now: datetime) -> str:
    delta = due - now
    total_seconds = int(delta.total_seconds())
    if total_seconds < 0:
        return "OVERDUE"
    days, rem = divmod(total_seconds, 86_400)
    hours, rem = divmod(rem, 3_600)
    minutes = rem // 60
    match (days, hours, minutes):
        case (0, 0, m):
            return f"in {m}m"
        case (0, h, m):
            return f"in {h}h {m}m"
        case (d, h, _):
            return f"in {d}d {h}h"


def _format_line(todo: Todo, now: datetime, days: int, *, color: bool) -> str:
    assert todo.due is not None
    local = todo.due.astimezone()
    text = (
        f"{local.strftime('%a %Y-%m-%d %H:%M')}  "
        f"({_format_delta(todo.due, now)})  {todo.title}"
    )
    if color:
        hexv = CATEGORY_HEX[categorize(todo, now, days)]
        return f"{ansi_fg(hexv)}{text}{ANSI_RESET}"
    return text


def render(
    now: datetime | None = None,
    days: int = 7,
    *,
    color: bool | None = None,
) -> str:
    now = now or datetime.now(UTC)
    if color is None:
        color = _should_color()
    end = now + timedelta(days=days)
    with db.connect() as conn:
        items = db.assignments_due_until(conn, end)
        open_count = db.count_open(conn)
    summary = f"{open_count} todo(s) not yet done."
    if not items:
        return f"No assignments due in the next {days} days.\n{summary}"
    header = f"Assignments due in the next {days} days ({len(items)}):"
    body = "\n".join(_format_line(t, now, days, color=color) for t in items)
    return f"{header}\n{body}\n\n{summary}"


def main() -> None:
    print(render())
