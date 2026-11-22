"""Read a CSV file's rows."""
import csv
import io


def read_rows(text):
    """Return (header, data rows) of a CSV text; an empty text has an empty header and no rows."""
    rows = list(csv.reader(io.StringIO(text)))
    return (rows[0], rows[1:]) if rows else ([], [])
