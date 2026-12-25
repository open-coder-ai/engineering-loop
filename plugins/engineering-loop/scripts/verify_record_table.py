"""The results table of verify.md: its row digests, the seal over them, and why a table is not the sealed one."""
import hashlib
import os

import loop_paths
from loop_md import section, table_rows
from verify_record_base import (RESEAL, SEAL_FIELD, SEALED, STAMP_LINE, STAMP_ORDER, CannotJudge, quoted, read,
                                refuse_unsafe)


def rows(text):
    """Return every body row of the 'Every requirement' table, padded to its seven columns."""
    return [cells + [""] * (7 - len(cells)) for cells in table_rows(section(text, "Every requirement")) if cells[0]]


def row_digests(text):
    """Return one short digest per body row of the 'Every requirement' table, in order, over its normalised cells."""
    return [hashlib.sha256("\x1f".join(" ".join(cell.split()) for cell in cells).encode()).hexdigest()[:10]
            for cells in rows(text)]


def results_digest(digests):
    """Return the sha256 of the ordered row digests."""
    return hashlib.sha256("\n".join(digests).encode()).hexdigest()


def results_findings(text):
    """Return why the table is not the one the loop sealed: a missing seal, or each row added, gone or changed."""
    found_at = list(STAMP_LINE.finditer(text))
    lines = [found.group(0) for found in found_at]
    if len(lines) > 1:
        numbers = ", ".join(str(text.count("\n", 0, found.start()) + 1) for found in found_at)
        return [f"verify.md has {len(lines)} stamp lines (lines {numbers}); it must carry exactly the one the loop "
                f"printed. {RESEAL}"]
    sealed = SEALED.search(lines[0]) if lines else None
    where = [lines[0].find(word) for word in STAMP_ORDER] if lines else []
    if sealed is not None and (min(where) < 0 or where != sorted(where)):
        return [f"verify.md stamp line has its fields out of order or missing. {RESEAL}"]
    if sealed is None:
        return ["verify.md carries no results seal (an older stamp, or the record was never sealed), so the table "
                f"cannot be trusted as written. {RESEAL}"]
    stamped, now = sealed.group(2).split(), row_digests(text)
    if stamped == now and sealed.group(1) == results_digest(now):
        return []
    named = [row[0] for row in rows(text)]
    found = [f"verify.md row {n} ({quoted(named[n - 1])}) is not the row that was sealed; the verifier's table was "
             f"edited. {RESEAL}" for n in range(1, min(len(now), len(stamped)) + 1) if now[n - 1] != stamped[n - 1]]
    found += [f"verify.md row {n} ({quoted(name)}) was added after the table was sealed. {RESEAL}"
              for n, name in enumerate(named[len(stamped):], len(stamped) + 1)]
    found += [f"verify.md row {n} was deleted after the table was sealed. {RESEAL}"
              for n in range(len(now) + 1, len(stamped) + 1)]
    return found or [f"verify.md results do not match their seal. {RESEAL}"]


def keep_baseline(spec_dir):
    """Keep build's baseline.md beside verify.md: a later check of the record reads it after .run/ is gone."""
    source = os.path.join(spec_dir, ".run", "handoff", "baseline.md")
    refuse_unsafe(source)
    text = read(source)
    if text is not None:
        refuse_unsafe(os.path.join(spec_dir, "baseline.md"))
        loop_paths.write_atomic(os.path.join(spec_dir, "baseline.md"), text)


def seal(spec_dir):
    """Write the results seal onto the stamp line of verify.md; CannotJudge when it has no stamp line or no rows."""
    path = os.path.join(spec_dir, "verify.md")
    refuse_unsafe(path)
    text = read(path)
    line = STAMP_LINE.search(text or "")
    digests = row_digests(text or "")
    if line is None or not digests:
        raise CannotJudge("verify.md needs its stamp line and its 'Every requirement' rows before it can be sealed")
    stamp = SEAL_FIELD.sub("", line.group(0)).rstrip()
    sealed = f"{stamp} · Results: sha256 {results_digest(digests)} rows {' '.join(digests)}"
    loop_paths.write_atomic(path, text[:line.start()] + sealed + text[line.end():])
    keep_baseline(spec_dir)
    return sealed
