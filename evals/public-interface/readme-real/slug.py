"""Turn a title into a short name for a web address."""


def slugify(text):
    """Return the lower-case words of text joined by underscores."""
    return "_".join(text.lower().split())
