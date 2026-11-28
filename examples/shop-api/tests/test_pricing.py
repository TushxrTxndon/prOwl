import pytest

from shop.pricing import line_total


def test_small_order_has_no_discount():
    assert line_total(250, 3) == 750


def test_bulk_discount_applies_at_threshold():
    # 10 items is a bulk order: 10% off
    assert line_total(1000, 10) == 9000


def test_bulk_discount_above_threshold():
    assert line_total(1000, 12) == 10800


def test_negative_quantity_rejected():
    with pytest.raises(ValueError):
        line_total(100, -1)
