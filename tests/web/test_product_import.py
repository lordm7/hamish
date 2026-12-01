"""Importing products from a file: upload, preview and confirm (web/views/product_import.py)."""

import io
from decimal import Decimal

import openpyxl
import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse

from catalog.models import Listing, Product, ProductCost
from tests.factories import make_product

pytestmark = pytest.mark.django_db

HEADER = ["Name (English)", "Name (Arabic)", "SKU", "Barcode", "Brand", "Cost (SAR)",
          "Amazon.sa price (SAR)", "Amazon ASIN", "noon price (SAR)", "noon SKU"]


@pytest.fixture
def seller(client, two_accounts):
    """A logged-in client for seller A. Returns (client, account A, account B)."""
    account_a, account_b = two_accounts
    client.force_login(account_a.memberships.get().user)
    return client, account_a, account_b


def workbook(rows):
    """An .xlsx upload with the header row plus the given product rows."""
    book = openpyxl.Workbook()
    sheet = book.active
    sheet.append(HEADER)
    for row in rows:
        sheet.append(row)
    buffer = io.BytesIO()
    book.save(buffer)
    return SimpleUploadedFile("products.xlsx", buffer.getvalue(),
                              content_type="application/vnd.openxmlformats-officedocument"
                                           ".spreadsheetml.sheet")


def upload(client, rows):
    return client.post(reverse("product_import"), {"file": workbook(rows)})


def test_import_needs_a_logged_in_seller(client):
    response = client.get(reverse("product_import"))
    assert response.status_code == 302


def test_upload_then_preview_then_confirm_adds_only_the_ready_rows(seller):
    client, account, _ = seller
    make_product(account, sku="OLD-1", name_en="Already here")
    response = upload(client, [
        ["Kettle", "غلاية", "K-1", "629", "Acme", 40, 99, "b0abc", 89, "NOON-K1"],
        ["", "", "K-2", "", "", "", 50, "", "", ""],       # no name: skipped
        ["Mug", "", "OLD-1", "", "", "", 30, "", "", ""],   # SKU already used: skipped
        ["Lamp", "", "L-3", "", "", "", "", "", 25, ""],    # noon only
    ])
    assert response.status_code == 302
    assert response.url == reverse("product_import_preview")

    preview = client.get(reverse("product_import_preview")).content.decode()
    assert "Ready to add:" in preview
    assert "You already have a product with this SKU." in preview
    assert "Enter an English or an Arabic name." in preview

    response = client.post(reverse("product_import_preview"))
    assert response.status_code == 302
    assert response.url == reverse("product_list")

    kettle = Product.objects.for_account(account).get(sku="K-1")
    assert kettle.name_en == "Kettle"
    assert kettle.name_ar == "غلاية"
    assert kettle.asin == "B0ABC"
    assert kettle.noon_sku == "NOON-K1"
    prices = {
        listing.channel.code: listing.price
        for listing in Listing.objects.for_account(account).filter(product=kettle)
    }
    assert prices == {"amazon_sa": Decimal("99"), "noon": Decimal("89")}
    assert ProductCost.objects.for_account(account).get(product=kettle).purchase == Decimal("40")

    lamp = Product.objects.for_account(account).get(sku="L-3")
    assert Listing.objects.for_account(account).get(product=lamp).channel.code == "noon"
    assert not ProductCost.objects.for_account(account).filter(product=lamp).exists()

    # The skipped rows were not saved; the existing product is untouched.
    assert not Product.objects.for_account(account).filter(name_en="").exists()
    assert Product.objects.for_account(account).get(sku="OLD-1").name_en == "Already here"
    assert Product.objects.for_account(account).count() == 3


def test_confirm_clears_the_upload(seller):
    client, account, _ = seller
    upload(client, [["Mug", "", "M-1", "", "", "", "", "", "", ""]])
    client.post(reverse("product_import_preview"))
    response = client.get(reverse("product_import_preview"))
    assert response.status_code == 302
    assert response.url == reverse("product_import")


def test_preview_without_an_upload_goes_to_the_upload_page(seller):
    client, _, _ = seller
    response = client.get(reverse("product_import_preview"))
    assert response.status_code == 302
    assert response.url == reverse("product_import")


def test_upload_from_another_account_is_not_confirmed(seller):
    client, account, other = seller
    upload(client, [["Mug", "", "M-2", "", "", "", "", "", "", ""]])
    session = client.session
    session["product_import"]["account"] = other.pk  # as if the session belonged to B
    session.save()
    response = client.post(reverse("product_import_preview"))
    assert response.status_code == 302
    assert response.url == reverse("product_import")
    assert Product.objects.for_account(account).count() == 0
    assert Product.objects.for_account(other).count() == 0


def test_preview_with_no_ready_rows_disables_the_button(seller):
    client, _, _ = seller
    # The row has a name but no SKU, so it cannot be added.
    upload(client, [["Mug", "", "", "", "", "", "", "", "", ""]])
    html = client.get(reverse("product_import_preview")).content.decode()
    assert "Enter a SKU." in html
    assert "disabled" in html


def test_a_text_file_is_refused_on_upload(seller):
    client, account, _ = seller
    response = client.post(reverse("product_import"), {
        "file": SimpleUploadedFile("notes.txt", b"hello", content_type="text/plain"),
    })
    assert response.status_code == 200
    assert "Upload an Excel (.xlsx), CSV or PDF file." in response.content.decode()


def test_a_damaged_excel_file_shows_a_clear_message(seller):
    client, _, _ = seller
    response = client.post(reverse("product_import"), {
        "file": SimpleUploadedFile("products.xlsx", b"garbage", content_type="application/octet"),
    })
    assert response.status_code == 200
    # Django escapes the apostrophe in "couldn't" as &#x27;, so match the rest of the text.
    assert "open this Excel file." in response.content.decode()


def test_template_download_is_an_excel_file(seller):
    client, _, _ = seller
    response = client.get(reverse("product_import_template"))
    assert response.status_code == 200
    assert "attachment" in response["Content-Disposition"]
    assert response.content[:2] == b"PK"  # an .xlsx file is a zip archive


def test_confirm_saves_shipping_on_every_listing(seller):
    client, account, _ = seller
    book = openpyxl.Workbook()
    sheet = book.active
    sheet.append(["SKU", "Name (English)", "Shipping per order (SAR)",
                  "Amazon.sa price (SAR)", "noon price (SAR)"])
    sheet.append(["SH-1", "Cream", "15", 99, 95])
    sheet.append(["SH-2", "Serum", "", 89, ""])
    buffer = io.BytesIO()
    book.save(buffer)
    client.post(reverse("product_import"),
                {"file": SimpleUploadedFile("p.xlsx", buffer.getvalue())})
    client.post(reverse("product_import_preview"))

    from catalog.models import Listing

    listings = Listing.objects.for_account(account)
    assert {lst.own_shipping for lst in listings.filter(product__sku="SH-1")} == {Decimal("15")}
    assert listings.get(product__sku="SH-2").own_shipping is None  # empty = not entered
