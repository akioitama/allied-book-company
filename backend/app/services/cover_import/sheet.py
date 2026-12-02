"""Parse the client stock sheet exactly as supplied.

The sheet's 14 headers are fixed and must not be rearranged:

    CATEGORY,SUBJECT,CODE,ISBN,AUTHOR,TITLE,BINDING,YEAR,PUBLISHERS,CUR,
    LIST PRICE,CONVERSION,QTY,WEB LINK

Every value is kept as a **string**: ISBN and CODE never become numbers, so
leading zeros, `978...` / `979...` and `X` check digits survive, and `LIST PRICE`
/ `CONVERSION` keep whatever formatting the sheet used. Nothing here writes to
disk — the uploaded bytes are parsed in memory and the original file is never
modified.

Excel files (.xlsx/.xls) are read when openpyxl/xlrd are installed
(`pip install openpyxl`); otherwise the upload is rejected with a clear message
telling the admin to export to CSV. Because Excel itself turns long numbers into
floats, an ISBN/CODE cell read from Excel is repaired (scientific notation,
`…​.0` float tails) without ever inventing digits that were not there.
"""

from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass, field
from typing import Any, Optional

SOURCE_HEADERS: tuple[str, ...] = (
    "CATEGORY",
    "SUBJECT",
    "CODE",
    "ISBN",
    "AUTHOR",
    "TITLE",
    "BINDING",
    "YEAR",
    "PUBLISHERS",
    "CUR",
    "LIST PRICE",
    "CONVERSION",
    "QTY",
    "WEB LINK",
)

# Headers without which a row cannot be processed at all.
REQUIRED_HEADERS = ("CODE", "ISBN", "TITLE", "WEB LINK")

MAX_UPLOAD_BYTES = 12 * 1024 * 1024
MAX_ROWS = 20000


class SheetError(ValueError):
    """Upload rejected: wrong format, unreadable file, or too many rows."""


@dataclass
class SheetRow:
    line_number: int
    values: dict[str, str]

    def get(self, header: str) -> str:
        return self.values.get(header, "")


@dataclass
class ParsedSheet:
    rows: list[SheetRow] = field(default_factory=list)
    headers: list[str] = field(default_factory=list)
    missing_headers: list[str] = field(default_factory=list)
    extra_headers: list[str] = field(default_factory=list)
    skipped_blank: int = 0
    truncated: bool = False
    delimiter: str = ","

    @property
    def valid_headers(self) -> bool:
        return all(h in self.headers for h in REQUIRED_HEADERS)


def _norm_header(raw: str) -> str:
    return re.sub(r"\s+", " ", (raw or "").replace("\ufeff", "").strip()).upper()


def _header_map(headers: list[str]) -> dict[str, str]:
    """Map each canonical header to the actual (possibly re-cased) header text."""
    by_norm = {_norm_header(h): h for h in headers if h}
    out: dict[str, str] = {}
    for want in SOURCE_HEADERS:
        if want in by_norm:
            out[want] = by_norm[want]
    return out


def _decode(raw: bytes) -> str:
    for encoding in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def _looks_like_xlsx(raw: bytes) -> bool:
    return raw[:4] == b"PK\x03\x04"


def _looks_like_xls(raw: bytes) -> bool:
    return raw[:8] == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"


def _is_blank(values: dict[str, str]) -> bool:
    return not any(v.strip() for v in values.values())


def parse_upload(filename: str, raw: bytes) -> ParsedSheet:
    """Parse a CSV / TSV / Excel upload into `ParsedSheet` (all values as text)."""
    if not raw:
        raise SheetError("The uploaded file is empty.")
    if len(raw) > MAX_UPLOAD_BYTES:
        raise SheetError(
            f"The uploaded file is {len(raw) / 1_048_576:.1f} MB — the limit is "
            f"{MAX_UPLOAD_BYTES // 1_048_576} MB."
        )

    name = (filename or "").lower()
    if name.endswith((".xlsx", ".xlsm", ".xls")) or _looks_like_xlsx(raw) or _looks_like_xls(raw):
        return _from_table(_read_excel(raw))

    text = _decode(raw)
    delimiter = _sniff_delimiter(text)
    rows = list(csv.reader(io.StringIO(text, newline=""), delimiter=delimiter))
    return _from_table(rows, delimiter=delimiter)


def _sniff_delimiter(text: str) -> str:
    first = text.splitlines()[0] if text.splitlines() else ""
    for candidate in (",", "\t", ";"):
        if first.upper().count(candidate) >= 4:
            return candidate
    return ","


def _read_excel(raw: bytes) -> list[list[Any]]:
    if _looks_like_xlsx(raw):
        try:
            from openpyxl import load_workbook  # type: ignore
        except ImportError as exc:  # pragma: no cover - depends on install
            raise SheetError(
                "Excel upload needs the optional 'openpyxl' package on the API "
                "(pip install openpyxl), or export the sheet as CSV."
            ) from exc
        wb = load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
        ws = wb.worksheets[0]
        return [list(row) for row in ws.iter_rows(values_only=True)]

    try:
        import xlrd  # type: ignore
    except ImportError as exc:  # pragma: no cover - depends on install
        raise SheetError(
            "Legacy .xls upload needs the optional 'xlrd' package on the API "
            "(pip install xlrd), or save the sheet as .xlsx / CSV."
        ) from exc
    book = xlrd.open_workbook(file_contents=raw)
    sheet = book.sheet_by_index(0)
    return [sheet.row_values(i) for i in range(sheet.nrows)]


def _cell_text(value: Any, header: str) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        text = str(int(value)) if value.is_integer() else repr(value)
        # Excel stores long numbers as floats; repair the digits it mangled.
        if header in {"ISBN", "CODE"}:
            return _repair_excel_number(text)
        return text
    return str(value).strip()


def _repair_excel_number(text: str) -> str:
    """`9.781292219929E12` -> `9781292219929`, `9781292219929.0` -> `9781292219929`."""
    if not text:
        return text
    if re.fullmatch(r"\d+(\.\d+)?[eE]\+?\d+", text):
        try:
            return f"{float(text):.0f}"
        except ValueError:
            return text
    if re.fullmatch(r"\d+\.0+", text):
        return text.split(".")[0]
    return text


def _from_table(table: list[list[Any]], *, delimiter: str = ",") -> ParsedSheet:
    # Locate the header row within the first few lines (sheets often start with
    # a title row). The header row is the first one carrying CODE/ISBN/TITLE.
    header_idx: Optional[int] = None
    for i, row in enumerate(table[:10]):
        cells = {_norm_header(str(c)) for c in row if c is not None}
        if {"CODE", "ISBN", "TITLE"} <= cells:
            header_idx = i
            break
    if header_idx is None:
        raise SheetError(
            "This file does not look like the stock sheet — the headers "
            "(CATEGORY, SUBJECT, CODE, ISBN, AUTHOR, TITLE, BINDING, YEAR, "
            "PUBLISHERS, CUR, LIST PRICE, CONVERSION, QTY, WEB LINK) were not found."
        )

    headers = [_norm_header(str(c)) for c in table[header_idx] if c is not None]
    headermap = _header_map(headers)
    sheet = ParsedSheet(
        headers=headers,
        missing_headers=[h for h in SOURCE_HEADERS if h not in headermap],
        extra_headers=[h for h in headers if h and h not in SOURCE_HEADERS],
        delimiter=delimiter,
    )
    if not sheet.valid_headers:
        sheet.missing_headers = sorted(set(sheet.missing_headers) | set(REQUIRED_HEADERS))
        return sheet

    position = {want: headers.index(actual) for want, actual in headermap.items()}
    for offset, row in enumerate(table[header_idx + 1 :]):
        if len(sheet.rows) >= MAX_ROWS:
            sheet.truncated = True
            break
        values = {
            want: _cell_text(row[idx] if idx < len(row) else None, want)
            for want, idx in position.items()
        }
        if _is_blank(values):
            sheet.skipped_blank += 1
            continue
        sheet.rows.append(SheetRow(line_number=offset + 2, values=values))
    return sheet
