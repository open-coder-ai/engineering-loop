def format_price(cents, sign="$"):
    """Return a price in cents as text."""
    return f"{sign}{cents / 100:.2f}"
