import pytest

from shop.inventory import Inventory
from shop.orders import Order


def test_order_total_and_payment():
    order = Order(items=[("mug", 800, 2), ("tee", 1500, 1)])
    assert order.total() == 3100
    order.pay(3100)
    assert order.status == "paid"


def test_wrong_payment_rejected():
    order = Order(items=[("mug", 800, 1)])
    with pytest.raises(ValueError):
        order.pay(100)


def test_inventory_reserve():
    inv = Inventory({"mug": 5})
    inv.reserve("mug", 3)
    assert inv.stock["mug"] == 2
    with pytest.raises(ValueError):
        inv.reserve("mug", 3)
