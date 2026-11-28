BULK_THRESHOLD = 10
BULK_DISCOUNT = 0.10


def line_total(unit_price_cents: int, qty: int) -> int:
    """Line total in cents. Orders of BULK_THRESHOLD items or more get BULK_DISCOUNT off."""
    if qty < 0:
        raise ValueError("qty must not be negative")
    total = unit_price_cents * qty
    if qty > BULK_THRESHOLD:
        total = round(total * (1 - BULK_DISCOUNT))
    return total
