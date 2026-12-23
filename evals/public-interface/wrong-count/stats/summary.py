from stats.words import word_count


def summary(text):
    """Return one line that says how long text is."""
    return f"{word_count(text)} words"
