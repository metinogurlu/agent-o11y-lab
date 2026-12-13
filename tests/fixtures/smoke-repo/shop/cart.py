"""Cart totals."""

from shop.discount import apply_discount
from shop.tax import add_tax


def total(prices: list[float], discount_percent: float, tax_rate: float) -> float:
    """Sum prices, apply the discount, then add tax; rounded to cents."""
    subtotal = sum(prices)
    return round(add_tax(apply_discount(subtotal, discount_percent), tax_rate), 2)
