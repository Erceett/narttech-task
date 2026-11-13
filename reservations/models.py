from django.db import models
from django.db.models import F, Q
from django.db.models.functions import Lower

from core.models import TimeStampedModel
from flights.models import Flight

RESERVATION_CODE_LENGTH = 6


class Reservation(TimeStampedModel):
    # `created_at` (required by the task) and `updated_at` come from TimeStampedModel.
    passenger_name = models.CharField(max_length=150)
    passenger_email = models.EmailField()
    reservation_code = models.CharField(
        max_length=RESERVATION_CODE_LENGTH, unique=True, editable=False
    )
    flight = models.ForeignKey(Flight, on_delete=models.PROTECT, related_name="reservations")
    status = models.BooleanField(default=True, help_text="True = active, False = cancelled")

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [
            # Occupancy checks only count active reservations of a flight.
            models.Index(
                fields=["flight"],
                condition=Q(status=True),
                name="reservation_active_flight_idx",
            ),
            # Matches Meta.ordering: the paged /reservations/ list reads the
            # first rows from the index instead of sorting the whole table.
            models.Index(fields=["-created_at", "-id"], name="reservation_created_idx"),
        ]
        constraints = [
            # A passenger (same name + email) can hold only one active
            # reservation per flight. Cancelled reservations are ignored.
            models.UniqueConstraint(
                Lower("passenger_name"),
                Lower("passenger_email"),
                F("flight"),
                condition=Q(status=True),
                name="reservation_unique_active_passenger",
            ),
            models.CheckConstraint(
                condition=Q(reservation_code__regex=rf"^[A-Z0-9]{{{RESERVATION_CODE_LENGTH}}}$"),
                name="reservation_code_format",
            ),
        ]

    def __str__(self):
        return f"{self.reservation_code} - {self.passenger_name}"
