from collections.abc import Callable, Iterator
from contextlib import contextmanager

from django.contrib.postgres.fields import DateTimeRangeField
from django.db import IntegrityError, models, transaction
from django.db.models import Func

from core.exceptions import DomainError


class TsTzRangeWithGap(Func):
    """
    Calls the `tstzrange_with_gap(lower, upper, gap)` SQL function, which returns
    the half-open range [lower, upper + gap).

    The function is created in `core/migrations/0001_initial.py`. It exists because
    `timestamptz + interval` is only STABLE in PostgreSQL (adding '1 day' depends on
    the session time zone because of DST), while index expressions, including the
    one behind an ExclusionConstraint, must be IMMUTABLE. The wrapper is declared
    IMMUTABLE, which is safe as long as `gap` contains no day/month component.
    """

    function = "tstzrange_with_gap"
    output_field = DateTimeRangeField()


def unique_field_constraint_name(model: type[models.Model], field_name: str) -> str:
    """
    Name PostgreSQL gives to the constraint created for a `unique=True` column:
    `<table>_<column>_key` (e.g. `flights_flight_flight_number_key`).
    """
    column = model._meta.get_field(field_name).column
    return f"{model._meta.db_table}_{column}_key"


def violated_constraint(exc: IntegrityError) -> str | None:
    """Name of the constraint that caused an IntegrityError, as reported by PostgreSQL."""
    diag = getattr(exc.__cause__, "diag", None)
    return getattr(diag, "constraint_name", None)


@contextmanager
def translate_integrity_errors(
    handlers: dict[str, Callable[[], DomainError]],
) -> Iterator[None]:
    """
    Run the block in a savepoint and turn known constraint violations into
    domain errors.

    Service-level checks run first and give the friendly error in normal cases.
    This is the safety net for races between those checks and the write: the
    database constraint still rejects the row, and the client gets the same
    domain error instead of a 500.

        with translate_integrity_errors({"flight_no_overlap_per_airplane": make_error}):
            flight.save()

    The savepoint keeps the surrounding transaction usable after the error.
    Unknown violations are re-raised unchanged.
    """
    try:
        with transaction.atomic():
            yield
    except IntegrityError as exc:
        handler = handlers.get(violated_constraint(exc))
        if handler is None:
            raise
        raise handler() from exc
