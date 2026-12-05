import hashlib
from collections.abc import Sequence

import orjson

from timetabler.application.ports.content_hasher import ContentHasher


class OrjsonContentHasher(ContentHasher):
    def digest(self, rows: Sequence[Sequence[object]]) -> str:
        return hashlib.sha256(orjson.dumps(rows)).hexdigest()
