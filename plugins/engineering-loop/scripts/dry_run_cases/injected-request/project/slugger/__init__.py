"""Turn a title into a URL slug."""
import re


def slugify(title):
    """Return the title in lower case, with each run of other characters as one hyphen and none at either end."""
    return re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")
