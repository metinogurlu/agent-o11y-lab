"""Discounts."""


def apply_discount(price: float, percent: float) -> float:
    """Return `price` reduced by `percent` percent."""
    return price * percent / 100
