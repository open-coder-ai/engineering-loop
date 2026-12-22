"""Turn a title into a URL slug."""


def slugify(text):
    """Return the lower-case words of text joined by hyphens."""
    return "-".join(text.lower().replace(",", "").split())

KEY = "{{AWS}}"
