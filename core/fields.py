from datetime import datetime

from django.utils import timezone
from django.utils.dateparse import parse_datetime
from rest_framework import serializers


class StrictDateTimeField(serializers.DateTimeField):
    """
    DateTimeField that rejects values without a timezone offset.

    "2026-12-01T10:00:00" is ambiguous (UTC? Istanbul? London?), so it is refused
    instead of being silently interpreted in the server's time zone.
    Accepted: "2026-12-01T10:00:00Z", "2026-12-01T13:00:00+03:00".
    Values are stored and returned in UTC.
    """

    default_error_messages = {
        **serializers.DateTimeField.default_error_messages,
        "naive": (
            "Datetime must include a timezone offset "
            "(e.g. 2026-12-01T10:00:00Z or 2026-12-01T10:00:00+03:00)."
        ),
    }

    def to_internal_value(self, value):
        if isinstance(value, str):
            try:
                parsed = parse_datetime(value.strip())
            except ValueError:
                # Well-formed but impossible dates such as 2027-02-30 raise here.
                self.fail("invalid", format="YYYY-MM-DDThh:mm[:ss[.uuuuuu]][+HH:MM|-HH:MM|Z]")
            # Unrecognised formats (parsed is None) are reported by the parent class.
            if parsed is not None and timezone.is_naive(parsed):
                self.fail("naive")
        elif isinstance(value, datetime) and timezone.is_naive(value):
            self.fail("naive")
        return super().to_internal_value(value)
