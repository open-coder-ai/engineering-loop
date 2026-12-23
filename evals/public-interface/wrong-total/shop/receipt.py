from shop.orders import order_total


def receipt(lines):
    """Return the receipt's last line."""
    return f"Total: {order_total(lines) / 100:.2f}"
