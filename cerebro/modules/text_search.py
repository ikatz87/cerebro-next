"""Unicode keys for human-text discovery, separate from identity and writes."""

import unicodedata


_SERBIAN_LATIN = str.maketrans({"č": "c", "ć": "c", "š": "s", "ž": "z", "đ": "dj"})


def exact_text(value):
    if value is None:
        return None
    if value.isascii():
        return value.lower()
    return unicodedata.normalize("NFC", unicodedata.normalize("NFC", value).casefold())


def tolerant_text(value):
    folded = exact_text(value)
    return None if folded is None else folded.translate(_SERBIAN_LATIN)


def text_rank(query, *values):
    """Return 0 for an exact substring, 1 for Serbian transliteration, or NULL."""
    exact = exact_text(query)
    if not exact:
        return None
    texts = tuple(exact_text(value) for value in values if value is not None)
    if any(exact in value for value in texts):
        return 0
    tolerant = exact.translate(_SERBIAN_LATIN)
    if any(tolerant in value.translate(_SERBIAN_LATIN) for value in texts):
        return 1
    return None


def register_text_rank(db):
    db.create_function("human_text_rank", -1, text_rank, deterministic=True)


def bind_text_rank(parameters, query, *columns):
    """Append the query argument and return a SQL expression for trusted columns."""
    parameters.append(query)
    return f"human_text_rank(?, {', '.join(columns)})"
