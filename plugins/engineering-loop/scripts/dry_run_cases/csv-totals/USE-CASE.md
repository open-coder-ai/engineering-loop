# Use case: column totals

`csvtotals` only counts rows. I want it to add up each column:

    python -m csvtotals sales.csv --totals

prints one line per column, `name: total`, in the order the columns appear in the header. The first line of the file
is the header. Every cell is a whole number (`12`, `-4`, `0`); there are no decimals.

- A blank cell (empty, or only spaces) counts as 0.
- A row with fewer cells than the header counts its missing cells as blank.
- Negative numbers are added like any other.
- An empty file (no bytes) prints nothing and exits with status 0.
- A file with only a header prints each column with total `0` and exits with status 0.
- A cell that is not a whole number (`five`, `1.5`, `1e3`) is an error: print one line to the error output that
  starts `csvtotals: line N:` and names the cell, where N is the line number in the file (the header is line 1);
  print nothing on standard output, and exit with status 2. If several cells are wrong, name the first one, reading
  top to bottom, left to right.

Without `--totals` nothing changes: the output is exactly what it is today.
