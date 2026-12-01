"""Import many products at once from an Excel, CSV or PDF file: upload, preview, confirm.

Three steps, each its own page (they also work without JavaScript):

    1. Upload    the file is read and checked (catalog.importing). The rows go into the
                 session, nothing is saved yet.
    2. Preview   every row is shown with "Ready" or the reason it will be skipped.
    3. Confirm   the seller presses the button; each ready row becomes a product with
                 its channels and cost, all in one transaction. Skipped rows are left out.

The session copy is checked against the account on every step, so a session from
another account can never be confirmed here. A new upload clears the previous one.
"""

from dataclasses import asdict

from django.contrib import messages
from django.db import IntegrityError, transaction
from django.http import HttpResponse
from django.shortcuts import redirect, render
from django.utils.translation import gettext as _
from django.views import View

from accounts.mixins import AccountRequiredMixin
from catalog.importing import ImportFileError, ImportRow, parse_rows, read_table, template_workbook
from catalog.services import create_product, existing_skus
from web.forms import ProductImportForm

SESSION_KEY = "product_import"
TEMPLATE_CONTENT_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def preview_items(account, rows):
    """[(row, problem)] for each row; problem is None when the row will be added."""
    taken = existing_skus(account, {row.values["sku"] for row in rows if row.values["sku"]})
    items = []
    for row in rows:
        if row.errors:
            problem = row.errors[0]
        elif row.values["sku"] in taken:
            problem = _("You already have a product with this SKU.")
        else:
            problem = None
        items.append((row, problem))
    return items


def product_values(row):
    """The product's text fields from one row (the names create_product expects)."""
    values = row.values
    return {
        "name_en": values["name_en"],
        "name_ar": values["name_ar"],
        "sku": values["sku"],
        "barcode": values["barcode"],
        "brand": values["brand"],
        "asin": values["asin"],
        "noon_sku": values["noon_sku"],
    }


class ProductImportView(AccountRequiredMixin, View):
    template_name = "products/import.html"

    def get(self, request):
        request.session.pop(SESSION_KEY, None)  # a new upload starts over
        return render(request, self.template_name, {"form": ProductImportForm()})

    def post(self, request):
        form = ProductImportForm(request.POST, request.FILES)
        if not form.is_valid():
            return render(request, self.template_name, {"form": form})
        upload = form.cleaned_data["file"]
        try:
            rows = parse_rows(read_table(upload.name, upload.read()))
        except ImportFileError as error:
            form.add_error("file", str(error))
            return render(request, self.template_name, {"form": form})
        request.session[SESSION_KEY] = {
            "account": request.account.pk,
            "filename": upload.name,
            "rows": [asdict(row) for row in rows],
        }
        return redirect("product_import_preview")


class ProductImportPreviewView(AccountRequiredMixin, View):
    template_name = "products/import_preview.html"

    def stored_rows(self, request):
        """The uploaded rows for this account, or None when there is nothing to confirm."""
        data = request.session.get(SESSION_KEY)
        if not data or data.get("account") != request.account.pk:
            request.session.pop(SESSION_KEY, None)
            return None, None
        return data["filename"], [ImportRow(**row) for row in data["rows"]]

    def get(self, request):
        filename, rows = self.stored_rows(request)
        if rows is None:
            return redirect("product_import")
        items = preview_items(request.account, rows)
        ready = sum(1 for _row, problem in items if problem is None)
        return render(request, self.template_name, {
            "filename": filename,
            "items": items,
            "ready_count": ready,
            "skipped_count": len(items) - ready,
        })

    def post(self, request):
        filename, rows = self.stored_rows(request)
        if rows is None:
            return redirect("product_import")
        ready = [row for row, problem in preview_items(request.account, rows)
                 if problem is None]
        try:
            with transaction.atomic():
                for row in ready:
                    create_product(
                        request.account,
                        values=product_values(row),
                        listing_prices=row.price_by_channel(),
                        cost=row.cost(),
                        own_shipping=row.shipping(),
                    )
        except IntegrityError:
            # Another window added one of these SKUs after the preview. Nothing was saved.
            messages.error(request, _("Nothing was added: a SKU in your file was just added "
                                      "by someone else. Upload the file again."))
            return redirect("product_import")
        request.session.pop(SESSION_KEY, None)
        messages.success(request, _("Added %(count)d products from your file.")
                         % {"count": len(ready)})
        return redirect("product_list")


class ProductImportTemplateView(AccountRequiredMixin, View):
    """The Excel template with the column headers the importer understands."""

    def get(self, request):
        response = HttpResponse(template_workbook(), content_type=TEMPLATE_CONTENT_TYPE)
        response["Content-Disposition"] = 'attachment; filename="hamish-products-template.xlsx"'
        return response
