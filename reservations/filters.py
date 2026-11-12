import django_filters

from core.filters import StrictBooleanFilter
from reservations.models import Reservation


class ReservationStatusFilter(django_filters.FilterSet):
    """
    Optional ?status=true (active only) / ?status=false (cancelled only).
    Letter case does not matter; any other value returns 400.
    """

    status = StrictBooleanFilter()

    class Meta:
        model = Reservation
        fields = ["status"]
