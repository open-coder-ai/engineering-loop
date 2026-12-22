"""Turn a title into a URL slug."""


def slugify(text):
    """Return the lower-case words of the title joined by hyphens."""
    return "-".join(text.lower().split())
