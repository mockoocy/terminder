import curses
import curses.ascii
import textwrap
from contextlib import suppress
from curses import textpad
from dataclasses import dataclass
from datetime import UTC, datetime
from itertools import count
from typing import TYPE_CHECKING

from . import db
from . import palette as dd
from .palette import Category, categorize

if TYPE_CHECKING:
    from sqlite3 import Connection

    from .models import Todo

HELP = (
    "j/k move  enter view  space done  a/A add  "
    "r rename  D due  e notes  d delete  q quit"
)
NOTE_GLYPH = "✎"
MIN_NOTES_HEIGHT = 6
MIN_NOTES_WIDTH = 20
ANSI_COLORS = 8
XTERM_COLORS = 256
ENTER_KEYS = (curses.ascii.NL, curses.ascii.CR, curses.KEY_ENTER)
QUIT_KEYS = (ord("q"), curses.ascii.ESC)
SCROLL_KEYS = {ord("j"): 1, curses.KEY_DOWN: 1, ord("k"): -1, curses.KEY_UP: -1}


class _CancelEditError(Exception):
    pass


_FALLBACK = {
    dd.BG: curses.COLOR_BLACK,
    dd.PANEL: curses.COLOR_BLACK,
    dd.TILE: curses.COLOR_BLACK,
    dd.BORDER: curses.COLOR_WHITE,
    dd.TEXT: curses.COLOR_WHITE,
    dd.DIM: curses.COLOR_WHITE,
    dd.PINK: curses.COLOR_RED,
    dd.YELLOW: curses.COLOR_YELLOW,
    dd.SKY: curses.COLOR_CYAN,
    dd.LILAC: curses.COLOR_MAGENTA,
    dd.MINT: curses.COLOR_GREEN,
}


@dataclass(slots=True)
class _Palette:
    rows: dict[Category, int]
    selected: dict[Category, int]
    text: int
    heading: int
    footer: int
    dim: int
    pick: int
    alert: int
    prompt: int
    field: int
    border: int


def _init_palette() -> _Palette:
    try:
        curses.start_color()
        ncolors = curses.COLORS
    except curses.error:
        ncolors = 0

    def color(hexv: str) -> int:
        if ncolors >= 1 << 24 and curses.has_extended_color_support():
            return int(hexv[1:], 16)
        if ncolors >= XTERM_COLORS:
            return dd.xterm256(hexv)
        return _FALLBACK[hexv]

    pairs = count(1)

    def pair(fg: str, bg: str = dd.BG, fallback: int = curses.A_NORMAL) -> int:
        if ncolors < ANSI_COLORS:
            return fallback
        pair_no = next(pairs)
        try:
            curses.init_pair(pair_no, color(fg), color(bg))
            return curses.color_pair(pair_no)
        except curses.error, ValueError:
            return fallback

    rows = {cat: pair(fg) for cat, fg in dd.CATEGORY_HEX.items()}
    if ncolors >= XTERM_COLORS:
        selected = {
            cat: pair(fg, dd.TILE, rows[cat] | curses.A_REVERSE)
            for cat, fg in dd.CATEGORY_HEX.items()
        }
    else:
        selected = {cat: attr | curses.A_REVERSE for cat, attr in rows.items()}
    return _Palette(
        rows=rows,
        selected=selected,
        text=pair(dd.TEXT),
        heading=pair(dd.MINT, dd.PANEL) | curses.A_BOLD,
        footer=pair(dd.DIM, dd.PANEL, curses.A_DIM),
        dim=pair(dd.DIM, dd.BG, curses.A_DIM),
        pick=pair(dd.INK, dd.PINK, curses.A_REVERSE),
        alert=pair(dd.INK, dd.YELLOW, curses.A_REVERSE),
        prompt=pair(dd.MINT, dd.TILE, curses.A_BOLD),
        field=pair(dd.TEXT, dd.TILE),
        border=pair(dd.BORDER),
    )


def _parse_due(text: str) -> datetime:
    return datetime.strptime(text.strip(), "%Y-%m-%d %H:%M").astimezone(UTC)


def _format_due(due: datetime | None) -> str:
    if due is None:
        return ""
    return due.astimezone().strftime("%Y-%m-%d %H:%M")


def _bar(stdscr: curses.window, row: int, text: str, attr: int) -> None:
    width = stdscr.getmaxyx()[1]
    stdscr.hline(row, 0, " ", width, attr)
    stdscr.addnstr(row, 0, text, width - 1, attr)


def _set_cursor(*, visible: bool) -> None:
    with suppress(curses.error):
        curses.curs_set(visible)


def _edit_line(buf: list[str], pos: int, key: int) -> int:
    match key:
        case curses.KEY_LEFT:
            pos = max(0, pos - 1)
        case curses.KEY_RIGHT:
            pos = min(len(buf), pos + 1)
        case curses.KEY_HOME:
            pos = 0
        case curses.KEY_END:
            pos = len(buf)
        case curses.KEY_BACKSPACE | curses.ascii.DEL | curses.ascii.BS if pos:
            pos -= 1
            buf.pop(pos)
        case curses.KEY_DC if pos < len(buf):
            buf.pop(pos)
        case _ if curses.ascii.isprint(key):
            buf.insert(pos, chr(key))
            pos += 1
    return pos


def _prompt(
    stdscr: curses.window,
    palette: _Palette,
    label: str,
    initial: str = "",
) -> str | None:
    h, w = stdscr.getmaxyx()
    buf = list(initial)
    pos = len(buf)
    field_w = max(1, w - len(label) - 1)
    _set_cursor(visible=True)
    try:
        while True:
            _bar(stdscr, h - 1, label, palette.prompt)
            stdscr.addnstr(h - 1, len(label), "".join(buf), field_w, palette.field)
            stdscr.move(h - 1, min(len(label) + pos, w - 1))
            stdscr.refresh()
            try:
                ch = stdscr.getch()
            except KeyboardInterrupt:
                return None
            if ch in ENTER_KEYS:
                return "".join(buf)
            if ch == curses.ascii.ESC:
                return None
            pos = _edit_line(buf, pos, ch)
    finally:
        _set_cursor(visible=False)


def _flash(stdscr: curses.window, palette: _Palette, msg: str) -> None:
    _bar(stdscr, stdscr.getmaxyx()[0] - 1, msg, palette.alert)
    stdscr.refresh()


def _compose_line(todo: Todo, width: int) -> str:
    mark = "[x]" if todo.done else "[ ]"
    flag = NOTE_GLYPH if todo.notes.strip() else " "
    prefix = f"{mark} {flag} "
    due = _format_due(todo.due)
    if not due:
        return (prefix + todo.title)[:width]

    gap = 2
    title_room = max(0, width - len(prefix) - len(due) - gap)
    left = prefix + todo.title[:title_room]
    pad = max(gap, width - len(left) - len(due))
    return (left + " " * pad + due)[:width]


def _draw(
    stdscr: curses.window,
    todos: list[Todo],
    cursor: int,
    palette: _Palette,
    now: datetime,
) -> None:
    stdscr.erase()
    h, w = stdscr.getmaxyx()
    width = w - 1
    _bar(stdscr, 0, f"terminder — {len(todos)} item(s)", palette.heading)

    list_height = max(0, h - 3)
    if not todos:
        stdscr.addnstr(2, 2, "(empty — press 'a' to add)", w - 3, palette.dim)
    else:
        offset = max(0, cursor - list_height + 1)
        for i, todo in enumerate(todos[offset : offset + list_height]):
            row = 2 + i
            selected = offset + i == cursor
            line = _compose_line(todo, width)
            cat = Category.DONE if todo.done else categorize(todo, now)
            attr = palette.selected[cat] if selected else palette.rows[cat]
            stdscr.addnstr(row, 0, line.ljust(w), w, attr)
            if selected:
                stdscr.addnstr(row, 0, line, min(3, width), palette.pick)

    _bar(stdscr, h - 1, HELP, palette.footer)
    stdscr.refresh()


def _confirm(stdscr: curses.window, palette: _Palette, msg: str) -> bool:
    _flash(stdscr, palette, msg)
    while True:
        try:
            ch = stdscr.getch()
        except KeyboardInterrupt:
            return False
        match ch:
            case c if c in (ord("y"), ord("Y")):
                return True
            case c if c in (ord("n"), ord("N"), curses.ascii.ESC):
                return False


def _notes_validator(ch: int) -> int:
    if ch == curses.ascii.ESC:
        raise _CancelEditError
    return ch


def _edit_notes(stdscr: curses.window, palette: _Palette, initial: str) -> str | None:
    h, w = stdscr.getmaxyx()
    if h < MIN_NOTES_HEIGHT or w < MIN_NOTES_WIDTH:
        _flash(stdscr, palette, "window too small for notes editor — press any key")
        stdscr.getch()
        return None

    bw = min(w - 2, 76)
    bh = min(h - 2, 16)
    by = (h - bh) // 2
    bx = (w - bw) // 2

    stdscr.erase()
    stdscr.attrset(palette.border)
    textpad.rectangle(stdscr, by, bx, by + bh - 1, bx + bw - 1)
    stdscr.attrset(curses.A_NORMAL)
    stdscr.addnstr(
        by,
        bx + 2,
        " notes — Ctrl+G save · Esc cancel ",
        bw - 4,
        palette.heading,
    )
    stdscr.refresh()

    edit = stdscr.derwin(bh - 2, bw - 2, by + 1, bx + 1)
    edit.bkgd(" ", palette.field)
    for i, ln in enumerate(initial.splitlines()[: bh - 2]):
        edit.addnstr(i, 0, ln, bw - 3)
    box = textpad.Textbox(edit, insert_mode=True)
    _set_cursor(visible=True)
    try:
        result = box.edit(_notes_validator)
    except _CancelEditError, KeyboardInterrupt:
        return None
    finally:
        _set_cursor(visible=False)
    return result.strip()


def _show_detail(
    stdscr: curses.window,
    todo: Todo,
    palette: _Palette,
    now: datetime,
) -> None:
    offset = 0
    while True:
        try:
            stdscr.erase()
            h, w = stdscr.getmaxyx()
            width = w - 1
            cat = Category.DONE if todo.done else categorize(todo, now)
            color = palette.rows[cat]

            body: list[tuple[str, int]] = [
                (todo.title, color | curses.A_BOLD),
                ("", curses.A_NORMAL),
                (f"Status   {'done' if todo.done else 'pending'}", curses.A_NORMAL),
                (
                    f"Due      {_format_due(todo.due) or '(no due date)'}",
                    curses.A_NORMAL,
                ),
                ("", curses.A_NORMAL),
                ("Notes", curses.A_BOLD),
            ]
            if todo.notes.strip():
                for raw in todo.notes.splitlines():
                    if not raw.strip():
                        body.append(("", curses.A_NORMAL))
                        continue
                    body.extend(
                        ("  " + wrapped, curses.A_NORMAL)
                        for wrapped in textwrap.wrap(raw, max(1, width - 2))
                    )
            else:
                body.append(("  (none — press e on the list to add)", palette.dim))

            _bar(stdscr, 0, "terminder — detail", palette.heading)
            view_h = max(1, h - 3)
            max_off = max(0, len(body) - view_h)
            offset = min(offset, max_off)
            for i, (text, attr) in enumerate(body[offset : offset + view_h]):
                stdscr.addnstr(2 + i, 0, text[:width], width, attr)
            footer = "j/k scroll · q/esc/enter back"
            _bar(stdscr, h - 1, footer, palette.footer)
            stdscr.refresh()

            key = stdscr.getch()
        except KeyboardInterrupt:
            return
        if key in QUIT_KEYS or key in ENTER_KEYS:
            return
        offset = max(0, offset + SCROLL_KEYS.get(key, 0))


def _prompt_title(stdscr: curses.window, palette: _Palette, initial: str = "") -> str:
    title = (_prompt(stdscr, palette, "title: ", initial) or "").strip()
    if not title:
        raise _CancelEditError
    return title


def _prompt_due(
    stdscr: curses.window,
    palette: _Palette,
    initial: datetime | None,
    *,
    required: bool,
) -> datetime | None:
    hint = "" if required else ", empty clears"
    label = f"due (YYYY-MM-DD HH:MM{hint}): "
    raw = _prompt(stdscr, palette, label, _format_due(initial))
    if raw is None or (required and not raw.strip()):
        raise _CancelEditError
    if not raw.strip():
        return None
    try:
        return _parse_due(raw)
    except ValueError as exc:
        _flash(stdscr, palette, "invalid datetime — press any key")
        stdscr.getch()
        raise _CancelEditError from exc


def _handle_todo_key(
    stdscr: curses.window,
    palette: _Palette,
    conn: Connection,
    todo: Todo,
    key: int,
) -> bool:
    assert todo.id is not None
    if key in (ord(" "), ord("x")):
        return db.set_done(conn, todo.id, done=not todo.done)
    if key == ord("d"):
        msg = f"delete '{todo.title}'?  (y/n)"
        return _confirm(stdscr, palette, msg) and db.remove_todo(conn, todo.id)
    if key == ord("e"):
        notes = _edit_notes(stdscr, palette, todo.notes)
        return notes is not None and db.set_notes(conn, todo.id, notes)
    if key == ord("r"):
        title = _prompt_title(stdscr, palette, todo.title)
        return db.set_title(conn, todo.id, title)
    if key == ord("D"):
        due = _prompt_due(stdscr, palette, todo.due, required=False)
        return db.set_due(conn, todo.id, due)
    if key in ENTER_KEYS:
        _show_detail(stdscr, todo, palette, datetime.now(UTC))
    return False


def run(stdscr: curses.window) -> None:
    _set_cursor(visible=False)
    palette = _init_palette()
    stdscr.bkgd(" ", palette.text)

    with db.connect() as conn:
        todos = db.list_todos(conn)
        cursor = 0

        while True:
            try:
                cursor = max(0, min(cursor, len(todos) - 1))
                _draw(stdscr, todos, cursor, palette, datetime.now(UTC))
                key = stdscr.getch()
            except KeyboardInterrupt:
                continue

            if key in QUIT_KEYS:
                return
            if key in SCROLL_KEYS:
                cursor += SCROLL_KEYS[key]
                continue

            focus_title = None
            try:
                if key in (ord("a"), ord("A")):
                    title = _prompt_title(stdscr, palette)
                    due = None
                    if key == ord("A"):
                        due = _prompt_due(
                            stdscr,
                            palette,
                            datetime.now(UTC),
                            required=True,
                        )
                    else:
                        focus_title = title
                    db.add_todo(conn, title, due)
                elif not todos or not _handle_todo_key(
                    stdscr,
                    palette,
                    conn,
                    todos[cursor],
                    key,
                ):
                    continue
            except _CancelEditError:
                continue

            conn.commit()
            todos = db.list_todos(conn)
            if focus_title:
                cursor = next(
                    (i for i, t in enumerate(todos) if t.title == focus_title),
                    cursor,
                )


def main() -> None:
    curses.wrapper(run)
