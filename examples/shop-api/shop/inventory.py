class Inventory:
    def __init__(self, stock: dict[str, int]):
        self.stock = dict(stock)

    def reserve(self, sku: str, qty: int) -> None:
        if qty <= 0:
            raise ValueError("qty must be positive")
        if self.stock.get(sku, 0) < qty:
            raise ValueError(f"not enough stock for {sku}")
        self.stock[sku] -= qty
