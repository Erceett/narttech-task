from django.db import models
from django.db.models import F, Q


class RouteReport(models.Model):
    """
    One row per (departure, destination) route, produced by the
    `generate_route_report` management command.

    This is a computed summary (a read model), not source data: it is refreshed
    by upserting on every run and reflects the flights at `generated_at`.
    """

    departure = models.CharField(max_length=100)
    destination = models.CharField(max_length=100)
    total_flights = models.PositiveIntegerField()
    total_seats = models.PositiveIntegerField()
    used_seats = models.PositiveIntegerField()
    occupancy_rate = models.DecimalField(
        max_digits=5, decimal_places=2, help_text="used_seats / total_seats, as a percentage"
    )
    # Several models when they are tied, e.g. "Airbus A320 / Boeing 737".
    most_used_plane_model = models.TextField()
    generated_at = models.DateTimeField(help_text="When this row was last computed")

    class Meta:
        ordering = ["departure", "destination"]
        constraints = [
            # The upsert key: exactly one row per route.
            models.UniqueConstraint(
                fields=["departure", "destination"], name="route_report_unique_route"
            ),
            models.CheckConstraint(
                condition=Q(used_seats__lte=F("total_seats")),
                name="route_report_used_within_total",
            ),
            models.CheckConstraint(
                condition=Q(occupancy_rate__gte=0, occupancy_rate__lte=100),
                name="route_report_occupancy_range",
            ),
        ]

    def __str__(self):
        return f"{self.departure} -> {self.destination}"
