"""The `money` template filter formats amounts for display."""

from decimal import Decimal

from django.template import Context, Template

from web.templatetags.money import money


def test_positive_amount_has_two_decimals_and_separators():
    assert money(Decimal("1234.5")) == "1,234.50"


def test_negative_amount_uses_real_minus_sign():
    assert money(Decimal("-15")) == "−15.00"


def test_rounds_half_up_to_halalas():
    assert money(Decimal("2.005")) == "2.01"


def test_empty_and_invalid_values():
    assert money(None) == ""
    assert money("abc") == "abc"


def test_filter_loads_in_templates():
    rendered = Template("{% load money %}{{ x|money }}").render(Context({"x": Decimal("-0.5")}))
    assert rendered == "−0.50"
