from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from datetime import datetime


@dataclass(slots=True)
class Todo:
    id: int | None
    title: str
    done: bool
    due: datetime | None
    created_at: datetime
    notes: str = ""

    @property
    def is_assignment(self) -> bool:
        return self.due is not None
