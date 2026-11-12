import unicodedata
from datetime import UTC, datetime


def format_utc(value: datetime) -> str:
    """Human-readable UTC timestamp for error messages and emails."""
    return value.astimezone(UTC).strftime("%Y-%m-%d %H:%M UTC")


def collapse_whitespace(value: str) -> str:
    """Trim the value and replace any run of whitespace with a single space."""
    return " ".join(value.split())


def normalize_airport_name(value: str) -> str:
    """
    Canonical form for airport names, used both when saving and when filtering,
    so that differently typed variants map to the same value:

        " İstanbul  havalimanı " -> "ISTANBUL HAVALIMANI"

    Steps: decompose characters (NFKD), drop combining accent marks
    (İ->I, Ş->S, Ü->U ...), collapse whitespace, upper-case.
    """
    decomposed = unicodedata.normalize("NFKD", value)
    without_accents = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return collapse_whitespace(without_accents).upper()
