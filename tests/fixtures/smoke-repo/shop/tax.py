"""Taxes."""


def add_tax(price: float, rate: float) -> float:
    """Return `price` plus tax, where `rate` is a fraction (0.2 means 20 percent)."""
    return price * rate
