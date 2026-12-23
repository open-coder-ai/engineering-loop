def order_total(lines):
    """Return the order's total in cents."""
    return sum(line["price"] for line in lines)
