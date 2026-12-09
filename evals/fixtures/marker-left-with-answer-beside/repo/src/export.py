"""Write rows as CSV."""


def export_rows(rows, delimiter=","):
    """Return the rows as one CSV text."""
    return "\n".join(delimiter.join(str(cell) for cell in row) for row in rows) + "\n"
