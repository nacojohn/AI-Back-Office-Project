"""Reads an uploaded .xlsx or .csv file from memory into rows of raw cell values."""

import csv
import io
import zipfile

from openpyxl import load_workbook

from app.uploads.template import COLUMNS, FILE_TYPES, SHEET

RawRow = tuple[int, dict[str, object]]  # (spreadsheet row number, column -> cell value)


class FileProblem(ValueError):
    """The file as a whole can't be checked: wrong type, unreadable or wrong header."""


def file_type(name: str, layout: str = "the template") -> str:
    lowered = name.lower()
    for ext in FILE_TYPES:
        if lowered.endswith(ext):
            return ext
    raise FileProblem(f"Upload an .xlsx or .csv file made from {layout}.")


def read_rows(
    data: bytes,
    name: str,
    columns: tuple[str, ...] = COLUMNS,
    layout: str = "the template",
    noun: str = "transactions",
) -> list[RawRow]:
    """Rows of a file whose header is exactly `columns`. `layout` and `noun` name the
    file's layout and its rows in messages."""
    ext = file_type(name, layout)
    table = _xlsx(data) if ext == ".xlsx" else _csv(data)
    if not table:
        raise FileProblem("The file is empty.")

    header = [_header_cell(v) for v in table[0]]
    while header and header[-1] == "":
        header.pop()
    if tuple(header) != columns:
        missing = [c for c in columns if c not in header]
        extra = [c for c in header if c not in columns]
        detail = []
        if missing:
            detail.append(f"missing {', '.join(missing)}")
        if extra:
            detail.append(f"unexpected {', '.join(extra)}")
        if not detail:
            detail.append("columns are out of order")
        raise FileProblem(
            f"The header row must match {layout} exactly (" + "; ".join(detail) + ")."
        )

    rows: list[RawRow] = []
    for number, values in enumerate(table[1:], start=2):
        cells = list(values)[: len(columns)]
        cells += [None] * (len(columns) - len(cells))
        if all(_blank(v) for v in cells):
            continue
        rows.append((number, dict(zip(columns, cells, strict=True))))
    if not rows:
        raise FileProblem(f"The file has a header but no {noun}.")
    return rows


def _xlsx(data: bytes) -> list[tuple]:
    try:
        wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except (zipfile.BadZipFile, KeyError, OSError, ValueError):
        raise FileProblem("The file could not be read as .xlsx.") from None
    try:
        ws = wb[SHEET] if SHEET in wb.sheetnames else wb.worksheets[0]
        return [tuple(r) for r in ws.iter_rows(values_only=True)]
    finally:
        wb.close()


def _csv(data: bytes) -> list[tuple]:
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise FileProblem("The .csv file must be saved as UTF-8 text.") from None
    return [tuple(r) for r in csv.reader(io.StringIO(text, newline=""))]


def _header_cell(value: object) -> str:
    return "" if value is None else str(value).strip()


def _blank(value: object) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())
