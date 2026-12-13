from shop.cart import total
from shop.discount import apply_discount
from shop.tax import add_tax


def test_discount():
    assert apply_discount(200.0, 10) == 180.0


def test_tax():
    assert add_tax(100.0, 0.2) == 120.0


def test_total():
    assert total([10.0, 20.0], 10, 0.2) == 32.4
