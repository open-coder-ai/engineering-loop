"""Turn a title into a URL slug."""
import re


def slugify(text):
    """Return the lower-case words of text joined by hyphens, without punctuation."""
    return "-".join(re.findall(r"\w+", text.lower()))
