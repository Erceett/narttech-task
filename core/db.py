from django.contrib.postgres.fields import DateTimeRangeField
from django.db.models import Func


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
