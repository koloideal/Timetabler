import re
from dataclasses import dataclass
from datetime import date, datetime


from timetabler.application.ports.content_hasher import ContentHasher
from timetabler.application.ports.schedule_parser import CellValue
from timetabler.application.ports.sheet_reader import SheetValuesReader


@dataclass(frozen=True)
class SheetSnapshot:
    values: list[list[CellValue]]
    content_hash: str
    marker: str


def normalize_cell(value: CellValue) -> str:
    text = re.sub(r"\s+", " ", str(value).strip())
    return re.sub(r"^(-?\d+)\.0+$", r"\1", text)


def normalize_grid(values: list[list[CellValue]]) -> list[list[str]]:
    rows = []
    for row in values:
        cells = [normalize_cell(cell) for cell in row]
        while cells and cells[-1] == "":
            cells.pop()
        if cells:
            rows.append(cells)
    return rows


def a1_indexes(ref: str) -> tuple[int, int] | None:
    match = re.fullmatch(r"([A-Za-z]+)(\d+)", ref)
    if not match:
        return None
    col = 0
    for char in match.group(1).upper():
        col = col * 26 + (ord(char) - ord("A") + 1)
    return int(match.group(2)) - 1, col - 1


def a1_col(index: int) -> str:
    out = ""
    index += 1
    while index:
        index, remainder = divmod(index - 1, 26)
        out = chr(ord("A") + remainder) + out
    return out


def widened_range(a1_range: str, cell: str) -> str:
    bounds = re.fullmatch(r"([A-Za-z]+\d+):([A-Za-z]+\d+)", a1_range)
    target = a1_indexes(cell)
    if not bounds or target is None:
        return a1_range
    start = a1_indexes(bounds.group(1))
    end = a1_indexes(bounds.group(2))
    if not start or not end:
        return a1_range
    row0, col0 = min(start[0], target[0]), min(start[1], target[1])
    row1, col1 = max(end[0], target[0]), max(end[1], target[1])
    return f"{a1_col(col0)}{row0 + 1}:{a1_col(col1)}{row1 + 1}"


def cell_in_grid(
    values: list[list[CellValue]], a1_range: str, cell: str
) -> CellValue | None:
    bounds = re.fullmatch(r"([A-Za-z]+\d+):([A-Za-z]+\d+)", a1_range)
    if not bounds:
        return None
    start = a1_indexes(bounds.group(1))
    end = a1_indexes(bounds.group(2))
    target = a1_indexes(cell)
    if not start or not end or target is None:
        return None
    row, col = target
    if not (start[0] <= row <= end[0] and start[1] <= col <= end[1]):
        return None
    try:
        return values[row - start[0]][col - start[1]]
    except IndexError:
        return None


def parse_header_date(marker: str, formats: tuple[str, ...]) -> date | None:
    for match in re.findall(
        r"\d{1,4}\s*[.\-/]\s*\d{1,2}\s*[.\-/]\s*\d{1,4}", marker
    ):
        candidate = re.sub(r"\s+", "", match)
        for fmt in formats:
            try:
                return datetime.strptime(candidate, fmt).date()
            except ValueError:
                continue
    return None


class SheetSnapshotReader:
    def __init__(
        self, sheets_client: SheetValuesReader, content_hasher: ContentHasher
    ) -> None:
        self.sheets_client = sheets_client
        self.content_hasher = content_hasher

    async def read(
        self, spreadsheet_id: str, schedule_range: str, date_cell: str
    ) -> SheetSnapshot:
        fetch_range = widened_range(schedule_range, date_cell)
        values = await self.sheets_client.read_values(spreadsheet_id, fetch_range)
        raw_marker = cell_in_grid(values, fetch_range, date_cell)
        if raw_marker is None:
            marker = await self.read_marker(spreadsheet_id, date_cell)
        else:
            marker = normalize_cell(raw_marker)
        return SheetSnapshot(
            values=values,
            content_hash=self.content_hasher.digest(normalize_grid(values)),
            marker=marker,
        )

    async def read_marker(self, spreadsheet_id: str, date_cell: str) -> str:
        values: list[list[CellValue]] = await self.sheets_client.read_values(
            spreadsheet_id, date_cell
        )
        if not values or not values[0]:
            return ""
        return normalize_cell(values[0][0])
