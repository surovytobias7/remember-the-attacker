"""The CSV files of a shadow run: their columns, their limits and what is wrong with a row.

The files are untrusted. A file that cannot be read at all raises :class:`FileProblem`; a row that cannot be
used is skipped with its line, its column and the reason. No message repeats a value of the file: a customer's
phone number may have slipped into the wrong column.
"""

from __future__ import annotations

import csv
import io
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta, timezone, tzinfo
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

MAX_BYTES = 50_000_000
MAX_ROWS = 100_000
MAX_CHARS = 200  # of one value
YEARS = range(2000, 2100)
# What exports write for "no value". Not "na": it is the country code of Namibia.
NOTHING = frozenset({
    "-", "--", "\u2013", "\u2014", ".", "?", "n/a", "#n/a", "n.a.", "<na>", "#nv", "nil", "null", "(null)",
    "none", "nan", "unknown",
})  # fmt: skip


class FileProblem(ValueError):
    """A file that cannot be used, in words that are safe to print."""


class RowProblem(ValueError):
    """A row that cannot be used: the column and the reason."""

    def __init__(self, column: str | None, reason: str) -> None:
        super().__init__(reason)
        self.column, self.reason = column, reason


@dataclass(frozen=True)
class Column:
    name: str
    text: str  # what it holds, for the template
    needed: bool = False
    most: int = MAX_CHARS  # characters of one value


@dataclass(frozen=True)
class Skipped:
    file: str
    line: int
    column: str | None
    reason: str

    def __str__(self) -> str:
        column = f", column {self.column}" if self.column else ""
        return f"{self.file}, line {self.line}{column}: {self.reason}"


@dataclass(frozen=True)
class Row:
    line: int
    values: dict[str, str]  # every known column; "" where the file has none

    def need(self, column: str, why: str = "a value is needed") -> str:
        if not self.values[column]:
            raise RowProblem(column, why)
        return self.values[column]


@dataclass
class Table:
    name: str
    columns: frozenset[str]  # the known ones the file has
    unknown: tuple[str, ...]  # the other names in its header
    rows: list[Row]
    skipped: list[Skipped] = field(default_factory=list)
    total: int = 0  # rows with anything in them

    def skip(self, row: Row, problem: RowProblem) -> None:
        self.skipped.append(Skipped(self.name, row.line, problem.column, problem.reason))


def read(path: Path, columns: Sequence[Column]) -> Table:
    """The rows of one file. Comma, semicolon or tab between the values; lines that start with ``#`` above
    the header are notes."""
    name = path.name
    lines, first = _lines(path)
    delimiter = max(",;\t", key=lines[0].count)
    reader = csv.reader(lines, delimiter=delimiter, strict=True)
    known = {c.name for c in columns}
    header: list[str] = []
    table = Table(name, frozenset(), (), [])
    while True:
        line = first + reader.line_num
        try:
            cells = [_cell(cell) for cell in next(reader)]
        except StopIteration:
            return table
        except csv.Error:
            raise FileProblem(f"{name}, line {line}: not valid CSV; is a quotation mark missing?") from None
        if first + reader.line_num > line + 1:
            raise FileProblem(
                f"{name}, line {line}: a value runs over the end of the line; is a quotation mark missing?"
            )
        if not header:
            header = [cell.lower() for cell in cells]
            _check_header(name, header, columns)
            table.columns = frozenset(header) & known
            table.unknown = tuple(cell for cell in header if cell and cell not in known)
            continue
        if not any(cells):
            continue
        table.total += 1
        if table.total > MAX_ROWS:
            raise FileProblem(f"{name}: more than {MAX_ROWS:,} rows; take a shorter period")
        named = dict(zip(header, cells, strict=False))
        row = Row(line, {c.name: named.get(c.name, "") for c in columns})
        if len(cells) < len(header) or any(cells[len(header) :]):
            table.skip(row, RowProblem(None, f"{len(cells)} values, but the header has {len(header)}"))
        elif long := next((c for c in columns if len(row.values[c.name]) > c.most), None):
            table.skip(row, RowProblem(long.name, f"longer than {long.most:,} characters"))
        else:
            table.rows.append(row)


def _cell(text: str) -> str:
    text = text.strip()
    return "" if text.lower() in NOTHING else text


def _lines(path: Path) -> tuple[list[str], int]:
    """The file's lines from its header on, and the header's line number."""
    name = path.name
    try:
        if not path.is_file():
            raise FileProblem(f"{name}: there is no such file")
        with path.open("rb") as file:
            data = file.read(MAX_BYTES + 1)
    except OSError:
        raise FileProblem(f"{name}: the file cannot be read") from None
    if len(data) > MAX_BYTES:
        raise FileProblem(f"{name}: larger than {MAX_BYTES // 1_000_000} MB; take a shorter period")
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = "\0"
    if "\0" in text:
        raise FileProblem(f"{name}: not a text file in UTF-8 (in Excel, save it as 'CSV UTF-8')")
    lines = io.StringIO(text, newline="").readlines()
    for index, line in enumerate(lines):
        if line.strip().strip(",;\t") and not line.lstrip().startswith(("#", '"#')):
            return lines[index:], index + 1
    raise FileProblem(f"{name}: the file is empty")


def _check_header(name: str, header: list[str], columns: Sequence[Column]) -> None:
    needed = [c.name for c in columns if c.needed]
    if missing := [c for c in needed if c not in header]:
        raise FileProblem(
            f"{name}: no column named {' or '.join(missing)} in the header (needed: {', '.join(needed)})"
        )
    if twice := sorted({c.name for c in columns if header.count(c.name) > 1}):
        raise FileProblem(f"{name}: the header has the column {twice[0]} twice")


def template(columns: Sequence[Column], about: str) -> str:
    """An empty file: what each column holds, as notes, and the header."""
    notes = [
        about,
        "An empty value, -, NULL, N/A, none or unknown: the file does not say.",
        *(f"{c.name}{' (needed)' if c.needed else ''}: {c.text}" for c in columns),
    ]
    return "".join(f"# {note}\n" for note in notes) + ",".join(c.name for c in columns) + "\n"


# ----- values -------------------------------------------------------------------------------------


def zone(text: str) -> tzinfo:
    """A time zone by its name (``Europe/Bratislava``) or as an offset (``+01:00``)."""
    if text.upper() in ("UTC", "Z"):
        return UTC
    if found := re.fullmatch(r"([+-])(\d\d):?(\d\d)", text):
        sign, hours, minutes = found.groups()
        if int(hours) <= 14 and int(minutes) < 60:
            offset = timedelta(hours=int(hours), minutes=int(minutes))
            return timezone(-offset if sign == "-" else offset)
    elif re.fullmatch(r"[A-Za-z][A-Za-z0-9_+/-]{0,63}", text):
        try:
            return ZoneInfo(text)
        except (ZoneInfoNotFoundError, ValueError, OSError):
            pass
    raise FileProblem("--timezone: use a name such as Europe/Bratislava, or an offset such as +01:00")


def moment(row: Row, column: str, local: tzinfo | None) -> datetime | None:
    """The time in a column, in UTC, or None where it is empty."""
    text = row.values[column]
    if not text:
        return None
    try:
        found = datetime.fromisoformat(text)
        if ":" not in text:
            raise ValueError
        if found.tzinfo is None:
            if local is None:
                raise RowProblem(column, "no time zone; write 2026-11-02T14:05:00+01:00, or use --timezone")
            found = found.replace(tzinfo=local)
        found = found.astimezone(UTC)
    except (ValueError, OverflowError) as exc:
        if isinstance(exc, RowProblem):
            raise
        raise RowProblem(column, "not a time such as 2026-11-02T14:05:00+01:00") from None
    if found.year not in YEARS:
        raise RowProblem(column, f"the year is not between {YEARS[0]} and {YEARS[-1]}")
    return found


def euros(row: Row, column: str) -> float | None:
    text = row.values[column]
    if not text:
        return None
    if not re.fullmatch(r"[0-9]{1,12}([.,][0-9]{1,2})?", text):
        raise RowProblem(column, "not an amount such as 1234.50 (no currency sign, no thousands separator)")
    return float(text.replace(",", "."))


def whole(row: Row, column: str) -> int:
    text = row.values[column]
    if text and not re.fullmatch(r"[0-9]{1,4}", text):
        raise RowProblem(column, "not a whole number from 0 to 9999")
    return int(text or 0)


def one_of(row: Row, column: str, allowed: Sequence[str], needed: bool = True) -> str:
    text = (row.need(column) if needed else row.values[column]).lower()
    if text and text not in allowed:
        raise RowProblem(column, f"not one of {', '.join(allowed)}")
    return text
