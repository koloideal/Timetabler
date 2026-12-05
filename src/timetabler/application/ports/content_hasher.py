from collections.abc import Sequence
from typing import Protocol


class ContentHasher(Protocol):
    def digest(self, rows: Sequence[Sequence[object]]) -> str: ...
