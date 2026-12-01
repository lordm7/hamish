"""Read a seller's product list from an Excel, CSV or PDF file (pure Python, no database).

The flow, split so each step is easy to test:

    read_table(filename, data)   file bytes -> rows of text cells (one parser per format)
    parse_rows(table)            find the header row, map columns, validate every row
    template_workbook()          the Excel template the seller fills in

Nothing here saves anything. The web view shows the parsed rows as a preview, and only
the seller's confirmation creates products (see catalog.services.create_product). A row
with an error is never saved; the preview says why.

Columns are matched by their header text, in English or Arabic, in any column order.
Unknown columns are ignored. Limits (1000 rows, 2 MB, 50 PDF pages) keep one upload
small enough to check on screen.
"""

import csv
import io
import os
from dataclasses import dataclass, field
from decimal import Decimal

from django.utils.translation import gettext as _

from catalog.text import normalize_header
from pricing.money import parse_money

MAX_ROWS = 1000
MAX_FILE_BYTES = 2 * 1024 * 1024
MAX_PDF_PAGES = 50
# How far down a sheet we look for the header row (titles and notes may come first).
HEADER_SEARCH_ROWS = 15
ALLOWED_EXTENSIONS = (".xlsx", ".csv", ".pdf")

# key, header written in the template, other headers we also accept (any case, Arabic ok).
COLUMNS = (
    ("name_en", "Name (English)", ("name english", "english name", "name en",
                                   "الاسم بالإنجليزية")),
    ("name_ar", "Name (Arabic)", ("arabic name", "name arabic", "name ar",
                                  "الاسم بالعربية")),
    ("sku", "SKU", ("product sku", "رمز المنتج")),
    ("barcode", "Barcode", ("الباركود",)),
    ("brand", "Brand", ("الماركة",)),
    ("cost", "Cost (SAR)", ("cost sar", "التكلفة")),
    # What the seller pays to ship one order themselves (same for each channel in the
    # row). Empty = not entered (the profit shows "at most"); 0 = the customer pays.
    ("shipping", "Shipping per order (SAR)", ("shipping", "shipping sar",
                                              "shipping per order", "تكلفة الشحن")),
    ("amazon_price", "Amazon.sa price (SAR)", ("amazon price", "amazon sa price",
                                               "amazon.sa price", "سعر أمازون")),
    ("asin", "Amazon ASIN", ("asin",)),
    ("noon_price", "noon price (SAR)", ("noon price sar", "سعر نون")),
    ("noon_sku", "noon SKU", ()),
)
LABELS = {key: label for key, label, _aliases in COLUMNS}
# Which price column lists the product on which channel (channel codes from catalog.Channel).
PRICE_CHANNELS = {"amazon_price": "amazon_sa", "noon_price": "noon"}
MONEY_KEYS = ("cost", "shipping", "amazon_price", "noon_price")
# Money columns where 0 is a real answer (a price must be more than 0).
ZERO_OK_KEYS = ("cost", "shipping")
# Longest text each column may hold (the database columns are this long too).
MAX_LENGTHS = {"name_en": 200, "name_ar": 200, "sku": 64, "barcode": 64, "brand": 120,
               "asin": 20, "noon_sku": 64}

_HEADER_KEYS = {}
for _key, _label, _aliases in COLUMNS:
    for _text in (_label, *_aliases):
        _HEADER_KEYS[normalize_header(_text)] = _key


class ImportFileError(Exception):
    """The whole file cannot be used. The message is shown to the seller as it is."""


@dataclass
class ImportRow:
    """One product line from the file. `values` holds plain text (safe to keep in a session)."""

    row: int  # the row number in the file (PDF: the row within its tables)
    values: dict = field(default_factory=dict)
    errors: list = field(default_factory=list)

    @property
    def ok(self):
        return not self.errors

    def price_by_channel(self):
        """{channel code: Decimal} for every price the row gives (an empty price is skipped)."""
        return {
            channel: parse_money(self.values[key])
            for key, channel in PRICE_CHANNELS.items()
            if self.values.get(key)
        }

    def cost(self):
        """The cost as a Decimal, or None when the row has no cost."""
        return parse_money(self.values["cost"]) if self.values.get("cost") else None

    def shipping(self):
        """Shipping per order as a Decimal, or None when the cell is empty (not entered)."""
        return parse_money(self.values["shipping"]) if self.values.get("shipping") else None


# --- Reading the file -----------------------------------------------------------------


def read_table(filename, data):
    """Return the file's cells as a list of rows (lists of text). Raises ImportFileError."""
    if len(data) > MAX_FILE_BYTES:
        raise ImportFileError(_("The file is larger than 2 MB. Split it into smaller files."))
    extension = os.path.splitext(filename.lower())[1]
    if extension == ".xlsx":
        return _read_xlsx(data)
    if extension == ".csv":
        return _read_csv(data)
    if extension == ".pdf":
        return _read_pdf(data)
    raise ImportFileError(_("Upload an Excel (.xlsx), CSV or PDF file."))


def _cell_text(value):
    """One Excel cell as text. Whole numbers lose the '.0' that Excel stores them with."""
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def _read_xlsx(data):
    import openpyxl  # imported here so the rest of the module loads without it

    try:
        workbook = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except Exception:
        # openpyxl raises several different errors for a damaged file; all mean the same.
        raise ImportFileError(
            _("We couldn't open this Excel file. Save it again as .xlsx and try again.")
        ) from None
    sheet = workbook.worksheets[0]
    rows = []
    for cells in sheet.iter_rows(values_only=True):
        rows.append([_cell_text(value) for value in cells])
        if len(rows) > MAX_ROWS + HEADER_SEARCH_ROWS:
            break
    workbook.close()
    return rows


def _read_csv(data):
    # Excel on Arabic Windows saves CSV as cp1256, other tools as UTF-8. Try UTF-8 first.
    for encoding in ("utf-8-sig", "cp1256"):
        try:
            text = data.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    else:  # pragma: no cover - cp1256 accepts most bytes; kept for safety
        raise ImportFileError(_("We couldn't read this CSV file. Save it as UTF-8 CSV."))
    # Some locales separate columns with ';' (or a tab) instead of ','.
    sample = text[:4096]
    delimiter = max([",", ";", "\t"], key=sample.count)
    return [[cell.strip() for cell in row] for row in csv.reader(io.StringIO(text),
                                                                 delimiter=delimiter)]


def _read_pdf(data):
    import pdfplumber  # imported here so the rest of the module loads without it

    rows = []
    try:
        with pdfplumber.open(io.BytesIO(data)) as pdf:
            pages = pdf.pages[:MAX_PDF_PAGES]
            for page in pages:
                for table in page.extract_tables():
                    for row in table:
                        rows.append([_cell_text(cell) for cell in row])
            if not rows:
                has_text = any((page.extract_text() or "").strip() for page in pages)
    except Exception:
        # pdfminer raises many error types for broken or unusual PDFs; all mean the same.
        raise ImportFileError(
            _("We couldn't read this PDF. Export the product list as Excel or CSV instead.")
        ) from None
    if not rows:
        if has_text:
            raise ImportFileError(_("No table found in this PDF. Export the product list as "
                                    "Excel or CSV instead."))
        raise ImportFileError(_("This PDF has no selectable text, so it may be a scan. Export "
                                "the product list as Excel or CSV instead."))
    return rows


# --- Parsing the rows -----------------------------------------------------------------


def parse_rows(table):
    """Turn the cells into ImportRow objects. Raises ImportFileError for a bad layout."""
    header_index, columns = _find_header(table)
    rows = []
    seen_skus = {}  # sku -> the row it first appeared on (duplicates inside the file)
    for index in range(header_index + 1, len(table)):
        cells = table[index]
        if not any(cell.strip() for cell in cells):
            continue  # an empty line
        row_number = index + 1
        values = {key: _cell_at(cells, column) for key, column in columns.items()}
        for key in LABELS:
            values.setdefault(key, "")
        values["asin"] = values["asin"].upper()
        errors = _validate(values)
        sku = values["sku"]
        if sku and not errors:
            if sku in seen_skus:
                errors.append(_("This SKU is also on row %(row)d of the file.")
                              % {"row": seen_skus[sku]})
            else:
                seen_skus[sku] = row_number
        rows.append(ImportRow(row=row_number, values=values, errors=errors))
        if len(rows) > MAX_ROWS:
            raise ImportFileError(_("The file has more than %(max)d products. Split it into "
                                    "smaller files.") % {"max": MAX_ROWS})
    if not rows:
        raise ImportFileError(_("The file has a header row but no products under it."))
    return rows


def _find_header(table):
    """The first row (within the first few) with a SKU column and a name column."""
    for index, cells in enumerate(table[:HEADER_SEARCH_ROWS]):
        columns = {}
        for position, cell in enumerate(cells):
            key = _HEADER_KEYS.get(normalize_header(cell))
            if key and key not in columns:
                columns[key] = position
        if "sku" in columns and ("name_en" in columns or "name_ar" in columns):
            return index, columns
    raise ImportFileError(_("We couldn't find the header row. Use the Hamish template: it "
                            "needs a SKU column and a name column."))


def _cell_at(cells, position):
    if position < len(cells):
        return cells[position].strip()
    return ""


def _validate(values):
    """The list of problems with one row (empty when the row can be saved)."""
    errors = []
    if not values["name_en"] and not values["name_ar"]:
        errors.append(_("Enter an English or an Arabic name."))
    if not values["sku"]:
        errors.append(_("Enter a SKU."))
    for key, longest in MAX_LENGTHS.items():
        if len(values[key]) > longest:
            errors.append(_("%(column)s is longer than %(max)d characters.")
                          % {"column": LABELS[key], "max": longest})
    for key in MONEY_KEYS:
        text = values[key]
        if not text:
            continue
        try:
            amount = parse_money(text)
        except ValueError:
            errors.append(_("%(column)s is not a number.") % {"column": LABELS[key]})
            continue
        if key in ZERO_OK_KEYS:
            if amount < Decimal("0"):
                errors.append(_("%(column)s cannot be negative.") % {"column": LABELS[key]})
        elif amount <= Decimal("0"):
            errors.append(_("%(column)s must be more than 0.") % {"column": LABELS[key]})
    return errors


# --- The template -----------------------------------------------------------------------


def template_workbook():
    """The Excel template: one sheet with the column headers, no example rows."""
    from openpyxl import Workbook

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Products"
    sheet.append([label for _key, label, _aliases in COLUMNS])
    for position in range(1, len(COLUMNS) + 1):
        sheet.column_dimensions[sheet.cell(row=1, column=position).column_letter].width = 22
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()
