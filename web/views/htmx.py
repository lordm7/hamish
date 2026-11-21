"""Small HTMX helpers shared by the views (products, settings, calculators, dashboard).

The response pattern they support is documented in web/views/products.py.
"""

from django.http import HttpResponse
from django.template.loader import render_to_string
from django.utils.cache import patch_vary_headers
from django_htmx.http import reswap, retarget


def is_htmx(request):
    """True for requests sent by htmx (django-htmx reads the HX-Request header)."""
    return bool(getattr(request, "htmx", False))


def vary_on_htmx(response):
    """Mark a GET response that differs for htmx (a partial) and for a normal request.

    "Vary: HX-Request" tells the browser cache (and back/forward) that the same URL
    has two answers, so it never shows a bare partial as if it were the full page.
    """
    patch_vary_headers(response, ("HX-Request",))
    return response


def section_response(request, template, context, section_id):
    """An HTMX success response: the updated section, plus the flash messages.

    HX-Retarget/HX-Reswap tell htmx to replace the whole section instead of the form
    that was posted. The messages partial is added as an out-of-band swap, so the
    "Saved" message appears in the page's normal message area.
    """
    html = render_to_string(template, context, request=request)
    html += render_to_string("partials/messages_oob.html", {}, request=request)
    response = retarget(HttpResponse(html), f"#{section_id}")
    return reswap(response, "outerHTML")
