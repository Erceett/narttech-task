from datetime import timedelta

from django.contrib.postgres.constraints import ExclusionConstraint
from django.contrib.postgres.fields import RangeOperators
from django.db import models
from django.db.models import F, Q, Value

from airplanes.models import Airplane
from core.db import TsTzRangeWithGap
from core.models import TimeStampedModel

# Minimum gap between two consecutive flights of the same airplane.
MIN_TURNAROUND = timedelta(hours=1)
# Longest commercial flights are ~19 hours; anything above this is a data-entry error.
MAX_FLIGHT_DURATION = timedelta(hours=24)


class Flight(TimeStampedModel):
    flight_number = models.CharField(max_length=10, unique=True)
    departure = models.CharField(max_length=100)
    destination = models.CharField(max_length=100)
    departure_time = models.DateTimeField()
    arrival_time = models.DateTimeField()
    airplane = models.ForeignKey(Airplane, on_delete=models.PROTECT, related_name="flights")

    class Meta:
        ordering = ["departure_time", "id"]
        indexes = [
            models.Index(fields=["departure_time"], name="flight_departure_time_idx"),
            models.Index(fields=["departure", "destination"], name="flight_route_idx"),
        ]
        constraints = [
            models.CheckConstraint(
                condition=Q(arrival_time__gt=F("departure_time")),
                name="flight_arrival_after_departure",
            ),
            models.CheckConstraint(
                condition=Q(arrival_time__lte=F("departure_time") + MAX_FLIGHT_DURATION),
                name="flight_max_duration",
            ),
            models.CheckConstraint(
                condition=~Q(departure=F("destination")),
                name="flight_departure_not_destination",
            ),
            # The same airplane cannot have two flights whose
            # [departure_time, arrival_time + 1h) intervals overlap.
            # Relies on the btree_gist extension and the tstzrange_with_gap
            # function created in core/migrations/0001_initial.py.
            ExclusionConstraint(
                name="flight_no_overlap_per_airplane",
                expressions=[
                    ("airplane", RangeOperators.EQUAL),
                    (
                        TsTzRangeWithGap("departure_time", "arrival_time", Value(MIN_TURNAROUND)),
                        RangeOperators.OVERLAPS,
                    ),
                ],
            ),
        ]

    def __str__(self):
        return f"{self.flight_number} {self.departure} -> {self.destination}"
