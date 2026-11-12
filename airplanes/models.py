from django.db import models
from django.db.models import Q

from core.models import TimeStampedModel

MIN_CAPACITY = 1
MAX_CAPACITY = 1000  # largest passenger aircraft (A380) seats ~850
MIN_PRODUCTION_YEAR = 1950  # start of the commercial jet age


class Airplane(TimeStampedModel):
    tail_number = models.CharField(max_length=10, unique=True)
    model = models.CharField(max_length=100)
    capacity = models.PositiveSmallIntegerField()
    production_year = models.PositiveSmallIntegerField()
    status = models.BooleanField(default=True, help_text="True = active, False = inactive")

    class Meta:
        ordering = ["id"]
        constraints = [
            models.CheckConstraint(
                condition=Q(capacity__gte=MIN_CAPACITY, capacity__lte=MAX_CAPACITY),
                name="airplane_capacity_range",
            ),
            # The upper bound (current year) changes every year, so it is only
            # enforced in the serializer, not as a database constraint.
            models.CheckConstraint(
                condition=Q(production_year__gte=MIN_PRODUCTION_YEAR),
                name="airplane_production_year_min",
            ),
        ]

    def __str__(self):
        return f"{self.tail_number} ({self.model})"
