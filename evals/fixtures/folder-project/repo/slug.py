"""Turn a title into a slug."""


def slug(title):
    """Return the title lower-cased with spaces as hyphens."""
    return title.lower().replace(" ", "-")
