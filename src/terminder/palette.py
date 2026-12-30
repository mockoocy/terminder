from datetime import datetime, timedelta
from enum import Enum
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .models import Todo

BG = INK = "#141311"
PANEL = "#191919"
TILE = "#262626"
BORDER = "#8f8a80"
TEXT = "#fffdf5"
DIM = "#c4beb2"
PINK = "#e64c7f"
MINT = "#26e0a2"
YELLOW = "#ffe066"
SKY = "#67c9f5"
LILAC = "#c9a2ff"


class Category(Enum):
    OVERDUE = "overdue"
    SOON = "soon"
    LATER = "later"
    NO_DUE = "no_due"
    DONE = "done"


CATEGORY_HEX: dict[Category, str] = {
    Category.OVERDUE: PINK,
    Category.SOON: YELLOW,
    Category.LATER: SKY,
    Category.NO_DUE: LILAC,
    Category.DONE: MINT,
}


def categorize(todo: Todo, now: datetime, days: int = 7) -> Category:
    if todo.due is None:
        return Category.NO_DUE
    if todo.due < now:
        return Category.OVERDUE
    if todo.due <= now + timedelta(days=days):
        return Category.SOON
    return Category.LATER


def _hex_to_rgb(hexv: str) -> tuple[int, int, int]:
    h = hexv.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


_CUBE_LEVELS = (0, 95, 135, 175, 215, 255)


def _nearest_cube_index(v: int) -> int:
    return min(range(6), key=lambda i: abs(_CUBE_LEVELS[i] - v))


def xterm256(hexv: str) -> int:
    r, g, b = _hex_to_rgb(hexv)
    ri, gi, bi = _nearest_cube_index(r), _nearest_cube_index(g), _nearest_cube_index(b)
    cube = (_CUBE_LEVELS[ri], _CUBE_LEVELS[gi], _CUBE_LEVELS[bi])
    cube_idx = 16 + 36 * ri + 6 * gi + bi

    gi2 = min(range(24), key=lambda i: abs((8 + 10 * i) - (r + g + b) // 3))
    gray = (8 + 10 * gi2,) * 3
    gray_idx = 232 + gi2

    def dist(c: tuple[int, int, int]) -> int:
        return (c[0] - r) ** 2 + (c[1] - g) ** 2 + (c[2] - b) ** 2

    return cube_idx if dist(cube) <= dist(gray) else gray_idx


ANSI_RESET = "\x1b[0m"


def ansi_fg(hexv: str) -> str:
    r, g, b = _hex_to_rgb(hexv)
    return f"\x1b[38;2;{r};{g};{b}m"
