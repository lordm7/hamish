from decimal import Decimal as D

import pytest

from pricing.money import parse_money, q


def test_q_rounds_half_up():
    assert q(D("0.005")) == D("0.01")
    assert q(D("2.675")) == D("2.68")
    assert q(D("1.004")) == D("1.00")


def test_parse_money_arabic_digits():
    assert parse_money("٩٩٫٥") == D("99.5")


def test_parse_money_thousands():
    assert parse_money("1,234.50") == D("1234.50")
    assert parse_money("١٬٢٣٤٫٥٠") == D("1234.50")


def test_parse_money_rejects_garbage():
    with pytest.raises(ValueError):
        parse_money("abc")
    with pytest.raises(ValueError):
        parse_money("")
