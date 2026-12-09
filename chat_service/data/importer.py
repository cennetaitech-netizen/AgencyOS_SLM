"""Read a CSV or Excel export of daily campaign results and check it before anything is saved.

Pure functions, no database: ``read_table`` turns a file into a header and rows, ``guess_mapping`` matches its
columns to our fields, and ``check`` validates every row and returns the clean rows plus a report. Nothing is
silently fixed: a value we can't read rejects that row, and the report says which row, column and why.

The expected shape is one row per campaign per day, as Google Ads, Meta, LinkedIn and DV360 export it. Several
rows for the same campaign and day (e.g. an ad-set level export) are added together.

Every other column is kept too (impression share, reach, video views, quality score, …) as an extra field, typed and
combined by the rules in ``fields.py``. A value we can't read in an extra column only leaves that cell empty.
"""

from __future__ import annotations

import csv
import hashlib
import io
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from chat_service.data.fields import Catalogue, FieldDef

MAX_ROWS = 50_000
HEADER_SCAN_ROWS = 20  # exports often start with a title and a date-range line before the header

# Our field → header names seen in real exports (compared after lower-casing and removing punctuation).
FIELDS: dict[str, list[str]] = {
    "date": ["date", "day", "date start", "reporting starts", "segments date", "report date", "start date"],
    "client": ["client", "client name", "advertiser", "advertiser name", "account", "account name", "brand"],
    "campaign": ["campaign", "campaign name", "campaign title", "insertion order", "io name"],
    "campaign_id": ["campaign id", "campaign identifier", "insertion order id", "io id"],
    "platform": ["platform", "channel", "network", "source", "publisher", "media"],
    "spend": ["spend", "amount spent", "cost", "media cost", "total spent", "spent", "revenue advertiser currency"],
    "impressions": ["impressions", "impr", "imps"],
    "clicks": ["clicks", "link clicks", "clicks all", "total clicks"],
    "conversions": ["conversions", "results", "leads", "purchases", "conv", "total conversions", "all conv"],
    "revenue": [
        "revenue",
        "conversion value",
        "conv value",
        "purchase value",
        "purchases conversion value",
        "total conversion value",
        "all conv value",
    ],
}
REQUIRED = ("date", "campaign", "spend")
METRICS = ("impressions", "clicks", "spend", "conversions", "revenue")
WHOLE_NUMBERS = ("impressions", "clicks")

PLATFORMS = {
    "google_ads": ["google ads", "google", "adwords", "google search", "youtube", "search", "pmax", "performance max"],
    "meta": ["meta", "facebook", "instagram", "fb", "ig", "meta ads", "facebook ads"],
    "linkedin": ["linkedin", "linkedin ads"],
    "dv360": ["dv360", "display video 360", "dv 360", "programmatic"],
    "tiktok": ["tiktok", "tik tok", "tiktok ads"],
    "amazon_ads": ["amazon", "amazon ads"],
    "other": ["other"],
}
PLATFORM_LABELS = {
    "google_ads": "Google Ads",
    "meta": "Meta",
    "linkedin": "LinkedIn",
    "dv360": "DV360",
    "tiktok": "TikTok",
    "amazon_ads": "Amazon Ads",
    "other": "Other",
}

_TOTAL_ROW = re.compile(r"^(grand\s+)?totals?\b|^total:", re.I)
_DATE_FORMATS = (
    "%Y-%m-%d",
    "%d/%m/%Y",
    "%d-%m-%Y",
    "%d.%m.%Y",
    "%d %b %Y",
    "%d-%b-%Y",
    "%d-%b-%y",
    "%b %d, %Y",
    "%d %B %Y",
    "%B %d, %Y",
    "%Y/%m/%d",
    "%d/%m/%y",
)
_EXCEL_EPOCH = date(1899, 12, 30)


class ImportFileError(ValueError):
    """The file can't be read at all (wrong type, empty, no recognisable header)."""


def norm(text: Any) -> str:
    """Lower-case, no accents or punctuation, single spaces: 'Amount spent (INR)' → 'amount spent inr'."""
    s = unicodedata.normalize("NFKD", str(text or "")).encode("ascii", "ignore").decode()
    return " ".join(re.sub(r"[^a-z0-9]+", " ", s.lower()).split())


_CURRENCY_SUFFIX = re.compile(r"\s(inr|usd|eur|gbp|aed|sgd|aud|cad|rs)$")


def _header_field(header: str) -> str | None:
    h = _CURRENCY_SUFFIX.sub("", norm(header))
    for fld, names in FIELDS.items():
        if h in names:
            return fld
    return None


# --------------------------------------------------------------------------- reading files


@dataclass
class Table:
    header: list[str]
    rows: list[list[Any]]
    sheet: str | None = None
    header_row: int = 1  # 1-based line of the header in the file
    lines: list[int] | None = None  # 1-based file line of each row (blank lines are dropped), for error messages

    def line_of(self, offset: int) -> int:
        return self.lines[offset] if self.lines else self.header_row + 1 + offset

    def to_json(self) -> dict[str, Any]:
        return {
            "header": self.header,
            "rows": [[_jsonable(v) for v in r] for r in self.rows],
            "sheet": self.sheet,
            "header_row": self.header_row,
            "lines": self.lines,
        }

    @classmethod
    def from_json(cls, d: dict[str, Any]) -> Table:
        return cls(d["header"], d["rows"], d.get("sheet"), d.get("header_row", 1), d.get("lines"))


def _jsonable(v: Any) -> Any:
    if isinstance(v, datetime):
        return v.date().isoformat() if v.time() == datetime.min.time() else v.isoformat()
    if isinstance(v, date):
        return v.isoformat()
    if isinstance(v, Decimal):
        return str(v)
    return v


def read_table(data: bytes, filename: str) -> Table:
    """Parse a .csv, .tsv, .txt or .xlsx file into a header and rows (empty rows dropped)."""
    name = filename.lower()
    if not data:
        raise ImportFileError("The file is empty.")
    if name.endswith((".xlsx", ".xlsm")):
        grid, sheet = _read_xlsx(data)
    elif name.endswith((".csv", ".tsv", ".txt")):
        grid, sheet = _read_csv(data), None
    elif name.endswith(".xls"):
        raise ImportFileError("Old .xls files aren't supported. Save it as .xlsx or .csv and upload that.")
    else:
        raise ImportFileError("Upload a .csv or .xlsx file.")
    numbered = [(i + 1, r) for i, r in enumerate(grid) if any(str(v).strip() for v in r if v is not None)]
    grid = [r for _, r in numbered]
    if not grid:
        raise ImportFileError("The file has no rows.")
    h = _find_header(grid)
    if h is None:
        raise ImportFileError(
            "Couldn't find the header row. The file needs columns for at least a date, a campaign and spend."
        )
    header = [str(v).strip() if v is not None else "" for v in grid[h]]
    rows = [list(r) + [None] * (len(header) - len(r)) for r in grid[h + 1 :]]
    if len(rows) > MAX_ROWS:
        raise ImportFileError(
            f"The file has {len(rows):,} rows; the limit is {MAX_ROWS:,}. Split it and import each part."
        )
    return Table(header, [r[: len(header)] for r in rows], sheet, numbered[h][0], [n for n, _ in numbered[h + 1 :]])


def _read_csv(data: bytes) -> list[list[Any]]:
    for enc in ("utf-8-sig", "utf-16", "cp1252"):
        try:
            text = data.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    else:  # pragma: no cover - cp1252 decodes nearly anything
        raise ImportFileError("Couldn't read the file's text encoding. Save it as UTF-8 CSV.")
    sample = text[:20_000]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
        delim = dialect.delimiter
    except csv.Error:
        delim = "\t" if sample.count("\t") > sample.count(",") else ","
    return [row for row in csv.reader(io.StringIO(text), delimiter=delim)]


def _read_xlsx(data: bytes) -> tuple[list[list[Any]], str]:
    try:
        from openpyxl import load_workbook
    except ImportError as exc:  # pragma: no cover - openpyxl is a dependency
        raise ImportFileError("Excel files aren't supported on this server.") from exc
    try:
        wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except Exception as exc:  # noqa: BLE001 - any corrupt/zip error means we can't read it
        raise ImportFileError("Couldn't open the Excel file. Is it a valid .xlsx?") from exc
    try:
        best: tuple[list[list[Any]], str] | None = None
        for ws in wb.worksheets:
            grid = [list(r) for r in ws.iter_rows(values_only=True)]
            if _find_header([r for r in grid if any(v is not None and str(v).strip() for v in r)]) is not None:
                return grid, ws.title
            best = best or (grid, ws.title)
        return best or ([], "")
    finally:
        wb.close()


def _find_header(grid: list[list[Any]]) -> int | None:
    for i, row in enumerate(grid[:HEADER_SCAN_ROWS]):
        found = {_header_field(v) for v in row if v is not None} - {None}
        if {"date", "campaign"} <= found or len(found) >= 3:
            return i
    return None


def guess_mapping(header: list[str]) -> dict[str, int | None]:
    """Our field → column index (first matching column), or None when the file has no such column."""
    mapping: dict[str, int | None] = dict.fromkeys(FIELDS)
    for i, h in enumerate(header):
        fld = _header_field(h)
        if fld and mapping[fld] is None:
            mapping[fld] = i
    return mapping


# --------------------------------------------------------------------------- values


def parse_date(v: Any) -> date:
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    if isinstance(v, int | float) and 20000 < v < 80000:  # an Excel serial date that arrived as a number
        return _EXCEL_EPOCH + timedelta(days=int(v))
    s = str(v or "").strip()
    if not s:
        raise ValueError("no date")
    s = re.sub(r"[T ]\d{1,2}:\d{2}(:\d{2})?.*$", "", s) if re.match(r"^\d{4}-\d{2}-\d{2}[T ]", s) else s
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"not a date we can read: {s!r} (use YYYY-MM-DD or DD/MM/YYYY)")


def parse_number(v: Any) -> Decimal:
    """'₹1,23,456.50' → 123456.50; '' or '-' → 0. Raises ValueError for text or negative numbers."""
    if v is None:
        return Decimal(0)
    if isinstance(v, bool):
        raise ValueError("not a number")
    if isinstance(v, int | float | Decimal):
        d = Decimal(str(v))
    else:
        s = str(v).strip()
        if s in ("", "-", "--", "—", "n/a", "N/A", "NA", "null", "None"):
            return Decimal(0)
        s = re.sub(r"(?i)^(rs\.?|inr|usd|eur|gbp)\s*|\s*(inr|usd|eur|gbp)$", "", s)
        s = s.replace("₹", "").replace("$", "").replace("€", "").replace("£", "").replace(",", "").replace(" ", "")
        if s.startswith("(") and s.endswith(")"):
            s = "-" + s[1:-1]
        try:
            d = Decimal(s)
        except InvalidOperation as exc:
            raise ValueError(f"not a number: {str(v)[:30]!r}") from exc
    if not d.is_finite():
        raise ValueError("not a number")
    if d < 0:
        raise ValueError("negative")
    return d


def parse_platform(v: Any) -> str | None:
    n = norm(v)
    if not n:
        return None
    for key, names in PLATFORMS.items():
        if n == key.replace("_", " ") or n in names:
            return key
    for key, names in PLATFORMS.items():  # 'Facebook Ads - India' etc.
        if any(n.startswith(name + " ") for name in names if len(name) > 3):
            return key
    return None


def slug_id(prefix: str, *parts: str) -> str:
    """A stable ID from names: the same client/campaign name always gets the same ID within an org."""
    base = "-".join(norm(p) for p in parts if p)
    words = re.sub(r"[^a-z0-9]+", "_", base).strip("_")[:40]
    digest = hashlib.sha256(base.encode()).hexdigest()[:6]
    return f"{prefix}_{words}_{digest}" if words else f"{prefix}_{digest}"


# --------------------------------------------------------------------------- checking


@dataclass
class Problem:
    row: int  # row number in the file (1-based, counting the header and any title lines)
    column: str
    value: str
    problem: str

    def to_json(self) -> dict[str, Any]:
        return {"row": self.row, "column": self.column, "value": self.value, "problem": self.problem}


@dataclass
class DailyRow:
    client_name: str
    campaign_name: str
    campaign_id: str | None
    platform: str | None
    day: date
    impressions: int = 0
    clicks: int = 0
    spend: Decimal = Decimal(0)
    conversions: Decimal = Decimal(0)
    revenue: Decimal = Decimal(0)
    combined: int = 1  # how many file rows were added together into this one
    extra: dict[str, Any] = field(default_factory=dict)  # field key → value, for every other kept column


@dataclass
class DetailRow(DailyRow):
    """A row below the campaign: the same figures for one combination of breakdowns (ad group, keyword, device…)."""

    dims: dict[str, str | None] = field(default_factory=dict)


@dataclass
class CheckResult:
    rows: list[DailyRow]
    errors: list[Problem]
    warnings: list[str]
    rows_in_file: int
    rows_skipped: int  # total lines and fully blank campaign/date lines
    missing: list[str]  # fields the commit has to supply (client, platform) because the file has no column
    mapping: dict[str, int | None]
    header: list[str]
    extra: dict[str, Any] = field(default_factory=dict)
    skip: list[int] = field(default_factory=list)  # columns the user chose not to keep
    extras: list[tuple[int, FieldDef, bool]] = field(default_factory=list)  # (column, field, new to the org)
    filled: dict[str, int] = field(default_factory=dict)  # field key → rows with a value
    dims: list[tuple[int, str, bool]] = field(default_factory=list)  # (column, breakdown key, worked out by us)
    detail: list[DetailRow] = field(default_factory=list)  # rows at the file's own level, when it has breakdowns
    dims_on: list[int] = field(default_factory=list)  # columns the user marked as breakdowns
    dims_off: list[int] = field(default_factory=list)  # columns the user said aren't breakdowns

    @property
    def grain(self) -> str:
        from chat_service.data.levels import grain_of

        return grain_of([k for _, k, _ in self.dims])

    def saved_mapping(self) -> dict[str, Any]:
        return {**self.mapping, "_skip": self.skip, "_dims": self.dims_on, "_not_dims": self.dims_off}

    @property
    def rows_rejected(self) -> int:
        return len({e.row for e in self.errors})

    def report(self, existing_campaigns: set[tuple[str, str]] | None = None, sample: int = 15) -> dict[str, Any]:
        """The summary the import screen shows. ``existing_campaigns``: (client name, campaign name) already
        stored, normalised, so the report can say which campaigns are new."""
        existing = existing_campaigns or set()
        camps: dict[tuple[str, str], dict[str, Any]] = {}
        totals = dict.fromkeys(METRICS, Decimal(0))
        for r in self.rows:
            key = (r.client_name, r.campaign_name)
            c = camps.setdefault(
                key,
                {
                    "client": r.client_name or None,
                    "campaign": r.campaign_name,
                    "platform": r.platform,
                    "days": 0,
                    "spend": Decimal(0),
                    "new": (norm(r.client_name) or "*", norm(r.campaign_name)) not in existing,
                },
            )
            c["days"] += 1
            c["spend"] += r.spend
            for m in METRICS:
                totals[m] += getattr(r, m)
        from chat_service.data.levels import grain_label, label_of

        days = [r.day for r in self.rows]
        kept = {i for i, _, _ in self.extras} | {i for i, _, _ in self.dims}
        unmapped = [h for i, h in enumerate(self.header) if h and i not in self.mapping.values() and i not in kept]
        breakdowns = []
        for i, key, auto in self.dims:
            counts: dict[str, int] = {}
            for d in self.detail:
                v = d.dims.get(key)
                if v is not None:
                    counts[v] = counts.get(v, 0) + 1
            top = sorted(counts, key=lambda v: (-counts[v], v))
            breakdowns.append(
                {"column": self.header[i], "key": key, "label": label_of(key), "auto": auto, "values": len(counts),
                 "sample": top[:5]}
            )  # fmt: skip
        return {
            "level": grain_label(self.grain),
            "breakdowns": breakdowns,
            "detail_rows": len(self.detail),
            "header": self.header,
            "mapping": {k: (self.header[v] if v is not None else None) for k, v in self.mapping.items()},
            "unmapped_columns": unmapped,
            "extra_fields": [
                {
                    "column": self.header[i],
                    "key": fd.key,
                    "label": fd.label,
                    "unit": fd.unit,
                    "aggregation": fd.aggregation,
                    "weight": fd.weight,
                    "how": fd.how(),
                    "filled": self.filled.get(fd.key, 0),
                    "new": new,
                }
                for i, fd, new in self.extras
            ],
            "skipped_columns": [self.header[i] for i in self.skip if i < len(self.header)],
            "missing_required": self.extra.get("missing_required", []),
            "blocking": self.extra.get("blocking"),
            "needs": self.missing,
            "rows_in_file": self.rows_in_file,
            "rows_ok": self.rows_in_file - self.rows_skipped - self.rows_rejected,
            "rows_rejected": self.rows_rejected,
            "rows_skipped": self.rows_skipped,
            "daily_rows": len(self.rows),
            "rows_combined": sum(r.combined - 1 for r in (self.detail if self.dims else self.rows)),
            "date_from": min(days).isoformat() if days else None,
            "date_to": max(days).isoformat() if days else None,
            "totals": {m: _num(v) for m, v in totals.items()},
            "campaigns": sorted(
                ({**c, "spend": _num(c["spend"])} for c in camps.values()),
                key=lambda c: (-c["spend"], c["campaign"]),
            ),
            "errors": [e.to_json() for e in self.errors[:100]],
            "errors_total": len(self.errors),
            "warnings": self.warnings,
            "sample": [
                {
                    "date": r.day.isoformat(),
                    "client": r.client_name or None,
                    "campaign": r.campaign_name,
                    "platform": r.platform,
                    **{m: _num(getattr(r, m)) for m in METRICS},
                }
                for r in self.rows[:sample]
            ],
        }


def _num(d: Decimal | int) -> float | int:
    return int(d) if isinstance(d, int) or d == d.to_integral_value() else float(round(d, 2))


def _dimension_columns(
    table: Table,
    mapping: dict[str, int | None],
    skip: set[int],
    dims_on: set[int],
    dims_off: set[int],
    catalogue: Catalogue | None,
) -> tuple[list[tuple[int, str, bool]], list[str]]:
    """The columns that split a campaign's day into finer rows: known ones by name (ad group, keyword, device, …),
    the ones the user marked, and text columns we don't know whose value changes between rows for the same campaign
    and day (an unknown breakdown). Returns (column, key, worked out by us) and warnings."""
    from chat_service.data.fields import KNOWN, Catalogue, field_key, header_norm, parse_value
    from chat_service.data.levels import MAX_DIMENSIONS_PER_FILE, clean_value

    cat = catalogue or Catalogue({}, {})
    used = {i for i in mapping.values() if i is not None}
    candidates = [i for i, h in enumerate(table.header) if i not in used and i not in skip and str(h).strip()]
    out: list[tuple[int, str, bool]] = []
    for i in candidates:
        if i in dims_off:
            continue
        key = cat.dimension(table.header[i])
        if key or i in dims_on:
            out.append((i, key or field_key(table.header[i]), False))
    # Unknown text columns that vary within a campaign's day are breakdowns too (e.g. "Ad set objective" alone is an
    # attribute, but a column like "Creative variant" with several values a day splits the rows).
    known = {i for i, _, _ in out}
    c_idx = mapping.get("campaign") if mapping.get("campaign") is not None else mapping.get("campaign_id")
    d_idx, cl_idx = mapping.get("date"), mapping.get("client")
    if c_idx is not None and d_idx is not None:
        groups: dict[tuple, dict[int, set[str]]] = {}
        maybe = []
        for i in candidates:
            if i in known or i in dims_off or header_norm(table.header[i]) in KNOWN:
                continue
            sample = [r[i] for r in table.rows[:500] if i < len(r) and r[i] not in (None, "")]
            numeric = 0
            for v in sample:
                try:
                    parse_value(v, "number")
                    numeric += 1
                except ValueError:
                    pass
            if sample and numeric < 0.8 * len(sample):
                maybe.append(i)
        for r in table.rows:
            g = (
                r[cl_idx] if cl_idx is not None and cl_idx < len(r) else None,
                r[c_idx] if c_idx < len(r) else None,
                r[d_idx] if d_idx < len(r) else None,
                *(clean_value(k, r[i] if i < len(r) else None) for i, k, _ in out),
            )
            seen = groups.setdefault(g, {})
            for i in maybe:
                v = r[i] if i < len(r) else None
                if v not in (None, ""):
                    seen.setdefault(i, set()).add(str(v).strip())
        for i in maybe:
            if any(len(vals.get(i, ())) > 1 for vals in groups.values()):
                out.append((i, field_key(table.header[i]), True))
    warnings = []
    if len(out) > MAX_DIMENSIONS_PER_FILE:
        dropped = [table.header[i] for i, _, _ in out[MAX_DIMENSIONS_PER_FILE:]]
        warnings.append(
            f"Only {MAX_DIMENSIONS_PER_FILE} breakdowns are kept per file; kept as fields: {', '.join(dropped)}."
        )
        out = out[:MAX_DIMENSIONS_PER_FILE]
    # Two columns meaning the same breakdown (e.g. "Ad set name" and "Ad group"): keep the first.
    seen_keys: set[str] = set()
    unique = []
    for i, k, auto in out:
        if k not in seen_keys:
            seen_keys.add(k)
            unique.append((i, k, auto))
    return unique, warnings


def _extra_columns(
    table: Table,
    mapping: dict[str, int | None],
    skip: set[int],
    catalogue: Catalogue | None,
    exclude: set[int] = frozenset(),
) -> tuple[list[tuple[int, FieldDef, bool]], list[str]]:
    """Every column not matched to a core field, not a breakdown and not skipped: (column, field, new to the org)."""
    from chat_service.data.fields import MAX_FIELDS_PER_FILE, Catalogue, FieldDef

    cat = catalogue or Catalogue({}, {})
    used_cols = {i for i in mapping.values() if i is not None} | set(exclude)
    out: list[tuple[int, FieldDef, bool]] = []
    keys: set[str] = set()
    warnings: list[str] = []
    for i, header in enumerate(table.header):
        if i in used_cols or i in skip or not str(header).strip():
            continue
        if len(out) >= MAX_FIELDS_PER_FILE:
            warnings.append(f"Only the first {MAX_FIELDS_PER_FILE} extra columns are kept.")
            break
        values = [r[i] for r in table.rows[:500] if i < len(r)]
        fd, new = cat.resolve(header, values)
        if fd.key in keys:  # two columns that mean the same field (e.g. "Views" and "Video views"): keep both
            n = 2
            while f"{fd.key}_{n}" in keys:
                n += 1
            fd = FieldDef(f"{fd.key}_{n}"[:64], str(header).strip()[:200], fd.unit, fd.aggregation, fd.weight)
            new = True
        keys.add(fd.key)
        out.append((i, fd, new))
    return out, warnings


def check(table: Table, mapping: dict[str, Any] | None = None, catalogue: Catalogue | None = None) -> CheckResult:
    """Validate every row. Rows with an unreadable core value are rejected whole and listed in ``errors``; an
    unreadable value in an extra column only leaves that cell empty. ``mapping`` may carry ``_skip``: the columns
    the user chose not to keep. ``catalogue``: the organisation's fields, so known columns keep their key and type."""
    from chat_service.data.fields import Combiner, parse_value
    from chat_service.data.levels import clean_value

    given = dict(mapping or {})
    if not any(k in FIELDS for k in given):  # only column settings (skip, breakdowns): match the columns ourselves
        given = {**guess_mapping(table.header), **given}

    def columns(name: str) -> list[int]:
        return sorted({int(i) for i in given.pop(name, None) or [] if 0 <= int(i) < len(table.header)})

    skip, dims_on, dims_off = columns("_skip"), columns("_dims"), columns("_not_dims")
    mapping = {**dict.fromkeys(FIELDS), **{k: v for k, v in given.items() if k in FIELDS}}
    for fld, idx in mapping.items():
        if idx is not None and not (0 <= idx < len(table.header)):
            mapping[fld] = None
    dims, dim_warnings = _dimension_columns(table, mapping, set(skip), set(dims_on), set(dims_off), catalogue)
    extras, extra_warnings = _extra_columns(table, mapping, set(skip), catalogue, {i for i, _, _ in dims})
    extra_warnings = dim_warnings + extra_warnings
    defs = {fd.key: fd for _, fd, _ in extras}
    levels = {"dims": dims, "dims_on": dims_on, "dims_off": dims_off}
    errors: list[Problem] = []
    warnings: list[str] = []
    missing_required = [
        f for f in REQUIRED if mapping[f] is None and not (f == "campaign" and mapping["campaign_id"] is not None)
    ]
    missing = [f for f in ("client", "platform") if mapping[f] is None]
    if missing_required:
        # Not an error yet: the preview shows the file's columns so the user can choose the right one.
        names = {"date": "a date", "campaign": "a campaign name", "spend": "spend (or cost)"}
        blocking = (
            "Choose the file's column for "
            + ", ".join(names[f] for f in missing_required)
            + " below (or add it to the file)."
        )
        result = CheckResult(
            [], [], [], len(table.rows), 0, missing, mapping, table.header, skip=skip, extras=extras, **levels
        )
        result.extra = {"blocking": blocking, "missing_required": missing_required}
        return result
    for m in METRICS:
        if mapping[m] is None:
            warnings.append(f"No {m} column: {m} will be saved as 0.")

    def cell(row: list[Any], fld: str) -> Any:
        idx = mapping[fld]
        return row[idx] if idx is not None and idx < len(row) else None

    merged: dict[tuple[str, str, date], DailyRow] = {}
    combiners: dict[tuple[str, str, date], Combiner] = {}
    detail: dict[tuple, DetailRow] = {}  # rows at the file's own level, when it has breakdowns
    detail_comb: dict[tuple, Combiner] = {}
    bad_extra: dict[int, int] = {}
    skipped = 0
    clicks_over_impr = 0
    unknown_platforms: set[str] = set()
    for offset, row in enumerate(table.rows):
        line = table.line_of(offset)
        campaign = str(cell(row, "campaign") or "").strip()
        campaign_id = str(cell(row, "campaign_id") or "").strip() or None
        raw_date = cell(row, "date")
        first = str(row[0] or "").strip() if row else ""
        if _TOTAL_ROW.match(campaign) or _TOTAL_ROW.match(first) or _TOTAL_ROW.match(str(raw_date or "")):
            skipped += 1
            continue
        if not campaign and not campaign_id and (raw_date is None or not str(raw_date).strip()):
            skipped += 1
            continue
        row_errors: list[Problem] = []
        if not campaign and not campaign_id:
            row_errors.append(Problem(line, table.header[mapping["campaign"] or 0], "", "no campaign name"))
        try:
            day = parse_date(raw_date)
        except ValueError as exc:
            row_errors.append(Problem(line, table.header[mapping["date"]], str(raw_date or "")[:40], str(exc)))
            day = None
        values: dict[str, Decimal] = {}
        for m in METRICS:
            raw = cell(row, m)
            try:
                values[m] = parse_number(raw)
                if m in WHOLE_NUMBERS and values[m] != values[m].to_integral_value():
                    raise ValueError("should be a whole number")
            except ValueError as exc:
                row_errors.append(Problem(line, table.header[mapping[m]], str(raw)[:40], str(exc)))
        platform_raw = cell(row, "platform")
        platform = parse_platform(platform_raw)
        if platform_raw not in (None, "") and platform is None:
            unknown_platforms.add(str(platform_raw)[:40])
            platform = "other"
        if row_errors or day is None:
            errors.extend(row_errors)
            continue
        if values["clicks"] > values["impressions"] > 0:
            clicks_over_impr += 1
        client = str(cell(row, "client") or "").strip()
        key = (norm(client), campaign_id or norm(campaign), day)
        weights = {m: float(values[m]) for m in ("impressions", "clicks", "conversions", "spend")}
        comb = combiners.setdefault(key, Combiner())
        row_dims = {k: clean_value(k, row[i] if i < len(row) else None) for i, k, _ in dims}
        dkey = (*key, *(row_dims[k] for _, k, _ in dims)) if dims else None
        dcomb = detail_comb.setdefault(dkey, Combiner()) if dims else None
        for i, fd, _ in extras:
            raw = row[i] if i < len(row) else None
            try:
                val = parse_value(raw, fd.unit)
            except ValueError:
                bad_extra[i] = bad_extra.get(i, 0) + 1
                val = None
            comb.add(fd, val, weights, first=key not in merged)
            if dcomb is not None:
                dcomb.add(fd, val, weights, first=dkey not in detail)
        if dims:
            if dkey in detail:
                d = detail[dkey]
                d.impressions += int(values["impressions"])
                d.clicks += int(values["clicks"])
                d.spend += values["spend"]
                d.conversions += values["conversions"]
                d.revenue += values["revenue"]
                d.combined += 1
            else:
                detail[dkey] = DetailRow(
                    client_name=client,
                    campaign_name=campaign or campaign_id or "",
                    campaign_id=campaign_id,
                    platform=platform,
                    day=day,
                    impressions=int(values["impressions"]),
                    clicks=int(values["clicks"]),
                    spend=values["spend"],
                    conversions=values["conversions"],
                    revenue=values["revenue"],
                    dims=row_dims,
                )
        if key in merged:
            r = merged[key]
            r.impressions += int(values["impressions"])
            r.clicks += int(values["clicks"])
            r.spend += values["spend"]
            r.conversions += values["conversions"]
            r.revenue += values["revenue"]
            r.combined += 1
            if r.platform != platform and platform:
                r.platform = r.platform or platform
        else:
            merged[key] = DailyRow(
                client_name=client,
                campaign_name=campaign or campaign_id or "",
                campaign_id=campaign_id,
                platform=platform,
                day=day,
                impressions=int(values["impressions"]),
                clicks=int(values["clicks"]),
                spend=values["spend"],
                conversions=values["conversions"],
                revenue=values["revenue"],
            )
    for r_key, r in merged.items():
        r.extra = combiners[r_key].result(defs)
    for d_key, d in detail.items():
        d.extra = detail_comb[d_key].result(defs)
    filled: dict[str, int] = {}
    for r in merged.values():
        for k in r.extra:
            filled[k] = filled.get(k, 0) + 1
    for i, n in sorted(bad_extra.items()):
        warnings.append(f"{table.header[i]}: {n} value(s) couldn't be read and were left empty.")
    warnings.extend(extra_warnings)
    if clicks_over_impr:
        warnings.append(f"{clicks_over_impr} row(s) have more clicks than impressions. Check the columns are matched.")
    if unknown_platforms:
        warnings.append("Platform not recognised, saved as Other: " + ", ".join(sorted(unknown_platforms)[:5]))
    combined = sum(r.combined - 1 for r in (detail.values() if dims else merged.values()))
    if combined:
        warnings.append(f"{combined} row(s) were for a campaign and day already in the file and were added together.")
    rows = sorted(merged.values(), key=lambda r: (r.day, r.client_name, r.campaign_name))
    return CheckResult(
        rows,
        errors,
        warnings,
        len(table.rows),
        skipped,
        missing,
        mapping,
        table.header,
        skip=skip,
        extras=extras,
        filled=filled,
        detail=sorted(detail.values(), key=lambda r: (r.day, r.client_name, r.campaign_name)),
        **levels,
    )


TEMPLATE_CSV = (
    "Date,Client,Campaign,Platform,Spend,Impressions,Clicks,Conversions,Revenue\n"
    "2026-11-01,Acme Foods,Acme Diwali Search,Google Ads,12500.50,48210,1032,61,58210.00\n"
    "2026-11-01,Acme Foods,Acme Diwali Social,Meta,9800.00,61004,733,38,30110.00\n"
)
