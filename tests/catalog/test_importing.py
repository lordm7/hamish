"""The product file reader (catalog/importing.py): Excel, CSV, PDF, headers and validation.

These tests need no database: they feed bytes in and check the rows that come out.
"""

import io
from decimal import Decimal

import openpyxl
import pytest

from catalog.importing import (
    MAX_ROWS,
    ImportFileError,
    parse_rows,
    read_table,
    template_workbook,
)

HEADER = ["Name (English)", "Name (Arabic)", "SKU", "Barcode", "Brand", "Cost (SAR)",
          "Amazon.sa price (SAR)", "Amazon ASIN", "noon price (SAR)", "noon SKU"]


def xlsx(rows):
    """An Excel file (bytes) with the given rows, the way a seller's sheet would look."""
    workbook = openpyxl.Workbook()
    sheet = workbook.active
    for row in rows:
        sheet.append(row)
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def parse(rows):
    """Read an in-memory table (list of rows) as parse_rows() would."""
    return parse_rows([[str(cell) for cell in row] for row in rows])


# --- Headers ----------------------------------------------------------------------------


def test_english_headers_and_one_product():
    rows = parse([HEADER, ["Kettle", "غلاية", "K-1", "629", "Acme", 40, 99, "B0ABC", 89, "N-1"]])
    assert len(rows) == 1
    row = rows[0]
    assert row.ok
    assert row.row == 2
    assert row.values["name_en"] == "Kettle"
    assert row.values["name_ar"] == "غلاية"
    assert row.values["asin"] == "B0ABC"
    assert row.price_by_channel() == {"amazon_sa": Decimal("99"), "noon": Decimal("89")}
    assert row.cost() == Decimal("40")


def test_arabic_headers_and_any_column_order():
    rows = parse([
        ["الاسم بالعربية", "رمز المنتج", "الاسم بالإنجليزية", "سعر نون"],
        ["غلاية", "K-2", "Kettle", "٨٩"],
    ])
    assert rows[0].ok
    assert rows[0].values["sku"] == "K-2"
    assert rows[0].values["name_en"] == "Kettle"
    assert rows[0].price_by_channel() == {"noon": Decimal("89")}


def test_header_row_can_come_after_a_title():
    rows = parse([["Hamish product list"], [], ["SKU", "Name (English)"], ["K-3", "Mug"]])
    assert rows[0].row == 4
    assert rows[0].values["sku"] == "K-3"


def test_no_header_row_is_a_file_error():
    with pytest.raises(ImportFileError, match="header row"):
        parse([["foo", "bar"], ["1", "2"]])


def test_header_needs_a_sku_and_a_name():
    with pytest.raises(ImportFileError):
        parse([["Name (English)", "Brand"], ["Mug", "Acme"]])


def test_header_with_no_products_is_a_file_error():
    with pytest.raises(ImportFileError, match="no products"):
        parse([HEADER, [""] * len(HEADER)])


# --- Row validation ---------------------------------------------------------------------


def test_row_needs_a_name_and_a_sku():
    row = parse([["SKU", "Name (English)"], ["", ""], ["K-4", ""]])
    # The first line is blank and skipped; the second has a SKU but no name.
    assert len(row) == 1
    assert "Enter an English or an Arabic name." in row[0].errors
    assert row[0].ok is False


def test_missing_sku_is_an_error():
    row = parse([["SKU", "Name (English)"], ["", "Mug"]])[0]
    assert row.errors == ["Enter a SKU."]


def test_price_must_be_a_number_above_zero():
    row = parse([HEADER, ["Mug", "", "K-5", "", "", "", "abc", "", "0", ""]])[0]
    assert "Amazon.sa price (SAR) is not a number." in row.errors
    assert "noon price (SAR) must be more than 0." in row.errors


def test_cost_may_be_zero_but_not_negative():
    assert parse([HEADER, ["Mug", "", "K-6", "", "", "0", "", "", "", ""]])[0].ok
    assert not parse([HEADER, ["Mug", "", "K-7", "", "", "-5", "", "", "", ""]])[0].ok


def test_arabic_digits_and_decimal_mark_are_read():
    row = parse([HEADER, ["Mug", "", "K-8", "", "", "٤٠٫٥", "", "", "", ""]])[0]
    assert row.ok
    assert row.cost() == Decimal("40.5")


def test_sku_repeated_inside_the_file_is_an_error_on_the_second_row():
    rows = parse([["SKU", "Name (English)"], ["K-9", "A"], ["K-9", "B"]])
    assert rows[0].ok
    assert rows[1].errors == ["This SKU is also on row 2 of the file."]


def test_too_long_values_are_errors():
    row = parse([["SKU", "Name (English)", "ASIN"], ["K-10", "Mug", "B" * 21]])[0]
    assert "Amazon ASIN is longer than 20 characters." in row.errors


def test_empty_lines_are_skipped():
    rows = parse([["SKU", "Name (English)"], ["K-11", "A"], ["", ""], ["K-12", "B"]])
    assert [r.values["sku"] for r in rows] == ["K-11", "K-12"]


def test_asin_is_stored_in_capitals():
    row = parse([HEADER, ["Mug", "", "K-13", "", "", "", "", "b0abc", "", ""]])[0]
    assert row.values["asin"] == "B0ABC"


def test_too_many_rows_is_a_file_error():
    table = [["SKU", "Name (English)"]] + [[f"K-{i}", "Mug"] for i in range(MAX_ROWS + 1)]
    with pytest.raises(ImportFileError, match="more than"):
        parse_rows(table)


# --- Reading the files ------------------------------------------------------------------


def test_excel_whole_numbers_keep_no_decimal_point():
    data = xlsx([["SKU", "Name (English)", "Barcode"], ["K-20", "Mug", 6281000000001]])
    table = read_table("products.xlsx", data)
    assert table[1][2] == "6281000000001"
    assert parse_rows(table)[0].values["barcode"] == "6281000000001"


def test_csv_utf8_with_commas():
    text = "SKU,Name (English),Cost (SAR)\nK-21,Mug,12.5\n"
    rows = parse_rows(read_table("list.csv", text.encode("utf-8")))
    assert rows[0].values["cost"] == "12.5"


def test_csv_saved_by_arabic_excel_cp1256_with_semicolons():
    text = "SKU;الاسم بالعربية;سعر نون\nK-22;كوب;45\n"
    rows = parse_rows(read_table("list.csv", text.encode("cp1256")))
    assert rows[0].values["name_ar"] == "كوب"
    assert rows[0].price_by_channel() == {"noon": Decimal("45")}


def test_damaged_excel_file_is_a_file_error():
    with pytest.raises(ImportFileError, match="couldn't open"):
        read_table("list.xlsx", b"not really an excel file")


def test_unknown_extension_is_refused():
    with pytest.raises(ImportFileError, match="Upload an Excel"):
        read_table("list.exe", b"MZ")


def test_pdf_without_text_is_a_file_error():
    # A minimal, valid PDF with one empty page: it has no text and no table.
    pdf = (
        b"%PDF-1.4\n"
        b"1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n"
        b"2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj\n"
        b"3 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 200 200]>>endobj\n"
        b"trailer<</Root 1 0 R>>\n%%EOF\n"
    )
    with pytest.raises(ImportFileError):
        read_table("list.pdf", pdf)


def test_file_over_two_megabytes_is_refused():
    with pytest.raises(ImportFileError, match="larger than 2 MB"):
        read_table("list.csv", b"a" * (2 * 1024 * 1024 + 1))


# --- The template -----------------------------------------------------------------------


def test_template_round_trips_through_the_reader():
    table = read_table("template.xlsx", template_workbook())
    assert table[0][0] == "Name (English)"
    # Only the header row: the template has no product, so reading it is an error.
    with pytest.raises(ImportFileError, match="no products"):
        parse_rows(table)


# --- Shipping per order (2026-12-01) ------------------------------------------------------


def test_shipping_column_empty_zero_and_amount():
    rows = parse([
        ["SKU", "Name (English)", "Shipping per order (SAR)", "noon price (SAR)"],
        ["S-1", "Cream", "", 89],     # not entered
        ["S-2", "Serum", "0", 99],    # the customer pays shipping
        ["S-3", "Mist", "18.5", 95],
    ])
    assert [row.ok for row in rows] == [True, True, True]
    assert [row.shipping() for row in rows] == [None, Decimal("0"), Decimal("18.5")]


def test_shipping_column_arabic_header_and_negative_is_an_error():
    rows = parse([["رمز المنتج", "الاسم بالعربية", "تكلفة الشحن"], ["S-4", "كريم", "-5"]])
    assert rows[0].values["shipping"] == "-5"
    assert not rows[0].ok


def test_template_has_the_shipping_column():
    sheet = openpyxl.load_workbook(io.BytesIO(template_workbook())).active
    headers = [cell.value for cell in sheet[1]]
    assert "Shipping per order (SAR)" in headers
