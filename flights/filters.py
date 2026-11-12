from datetime import UTC, date, datetime, time, timedelta

import django_filters

from core.utils import normalize_airport_name
from flights.models import Flight


class FlightFilter(django_filters.FilterSet):
    """
    GET /flights/?departure=heathrow&destination=istanbul
                 &departure_date=2026-12-01&arrival_date=2026-12-01

    - departure / destination: case-insensitive partial match. The search term is
      normalized with the same function used when saving, so "İstanbul" matches
      "ISTANBUL AIRPORT".
    - departure_date / arrival_date: the UTC calendar day (YYYY-MM-DD).
    """

    departure = django_filters.CharFilter(method="filter_airport")
    destination = django_filters.CharFilter(method="filter_airport")
    departure_date = django_filters.DateFilter(method="filter_utc_day")
    arrival_date = django_filters.DateFilter(method="filter_utc_day")

    class Meta:
        model = Flight
        fields = ["departure", "destination", "departure_date", "arrival_date"]

    def filter_airport(self, queryset, name, value):
        term = normalize_airport_name(value)
        if not term:
            return queryset
        return queryset.filter(**{f"{name}__icontains": term})

    def filter_utc_day(self, queryset, name, value: date):
        # A half-open range [day 00:00, next day 00:00) instead of the `__date`
        # lookup: `__date` wraps the column in a function, which prevents
        # PostgreSQL from using the index on departure_time.
        field = "departure_time" if name == "departure_date" else "arrival_time"
        start = datetime.combine(value, time.min, tzinfo=UTC)
        return queryset.filter(
            **{f"{field}__gte": start, f"{field}__lt": start + timedelta(days=1)}
        )
