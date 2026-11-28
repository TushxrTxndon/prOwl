from dataclasses import dataclass, field

from .pricing import line_total


@dataclass
class Order:
    items: list[tuple[str, int, int]] = field(default_factory=list)  # (sku, unit_price_cents, qty)
    status: str = "open"
    paid: int = 0

    def total(self) -> int:
        return sum(line_total(price, qty) for _, price, qty in self.items)

    def pay(self, amount: int) -> None:
        if self.status != "open":
            raise ValueError(f"cannot pay an order that is {self.status}")
        if amount != self.total():
            raise ValueError("payment must equal the order total")
        self.paid = amount
        self.status = "paid"
