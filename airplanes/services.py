"""
Business logic for airplanes.

Every write runs in its own transaction. Locks are always taken in the order
Airplane -> Flight -> Reservation, which prevents deadlocks between services.
"""

import logging

from django.db import transaction
from django.utils import timezone

from airplanes.models import Airplane
from core.db import translate_integrity_errors, unique_field_constraint_name
from core.exceptions import BusinessConflict
from flights.models import Flight

logger = logging.getLogger(__name__)

TAIL_NUMBER_UNIQUE = unique_field_constraint_name(Airplane, "tail_number")
CAPACITY_CONSTRAINT = "flight_booked_within_capacity"
# Upper bound for how many offending flights are listed in an error message.
MAX_LISTED_FLIGHTS = 5


def create_airplane(
    *, tail_number: str, model: str, capacity: int, production_year: int, status: bool = True
) -> Airplane:
    with transaction.atomic():
        _ensure_tail_number_available(tail_number)
        with translate_integrity_errors({TAIL_NUMBER_UNIQUE: lambda: _tail_taken(tail_number)}):
            airplane = Airplane.objects.create(
                tail_number=tail_number,
                model=model,
                capacity=capacity,
                production_year=production_year,
                status=status,
            )
    logger.info("Airplane %s created (id=%s)", airplane.tail_number, airplane.pk)
    return airplane


@transaction.atomic
def update_airplane(airplane: Airplane, data: dict) -> Airplane:
    """
    Apply a partial update. The airplane row is locked first, so flights cannot
    be scheduled on it or moved to it while its capacity or status changes.

    A capacity change is copied to the upcoming flights' `seat_capacity`
    snapshot; past flights keep the seat count they actually flew with.
    """
    airplane = Airplane.objects.select_for_update().get(pk=airplane.pk)

    new_tail = data.get("tail_number")
    if new_tail is not None and new_tail != airplane.tail_number:
        _ensure_tail_number_available(new_tail, exclude_id=airplane.pk)

    if data.get("status") is False and airplane.status:
        _ensure_no_future_flights(airplane)

    new_capacity = data.get("capacity")
    capacity_changed = new_capacity is not None and new_capacity != airplane.capacity
    if capacity_changed:
        # Lock the upcoming flights (Airplane -> Flight order) so that no
        # reservation can be added to them between the check and the update.
        upcoming = _upcoming_flights(airplane).select_for_update().order_by("pk")
        list(upcoming.values_list("pk", flat=True))
        if new_capacity < airplane.capacity:
            _ensure_capacity_fits_bookings(airplane, new_capacity)

    for field, value in data.items():
        setattr(airplane, field, value)
    with translate_integrity_errors(
        {
            TAIL_NUMBER_UNIQUE: lambda: _tail_taken(new_tail),
            CAPACITY_CONSTRAINT: lambda: _capacity_too_low(new_capacity, []),
        }
    ):
        airplane.save()
        if capacity_changed:
            _upcoming_flights(airplane).update(seat_capacity=new_capacity)
    logger.info("Airplane %s updated: %s", airplane.tail_number, sorted(data))
    return airplane


@transaction.atomic
def delete_airplane(airplane: Airplane) -> None:
    airplane = Airplane.objects.select_for_update().get(pk=airplane.pk)
    # Flight creation locks the airplane too, so this count cannot go stale
    # before the delete below.
    flight_count = airplane.flights.count()
    if flight_count:
        raise BusinessConflict(
            f"Airplane {airplane.tail_number} has {flight_count} flight(s) and cannot be "
            "deleted. Deactivate it instead (status=false)."
        )
    airplane.delete()
    logger.info("Airplane %s deleted", airplane.tail_number)


# --- Rules -------------------------------------------------------------------


def _ensure_tail_number_available(tail_number: str, exclude_id: int | None = None) -> None:
    taken = Airplane.objects.filter(tail_number=tail_number).exclude(pk=exclude_id).exists()
    if taken:
        raise _tail_taken(tail_number)


def _tail_taken(tail_number: str) -> BusinessConflict:
    return BusinessConflict(f"Airplane with tail_number '{tail_number}' already exists.")


def _upcoming_flights(airplane: Airplane):
    return Flight.objects.filter(airplane=airplane, departure_time__gt=timezone.now())


def _ensure_capacity_fits_bookings(airplane: Airplane, new_capacity: int) -> None:
    """A capacity cut must not leave any upcoming flight overbooked."""
    overbooked = list(
        _upcoming_flights(airplane)
        .filter(booked_seats__gt=new_capacity)
        .order_by("departure_time")
        .values_list("flight_number", "booked_seats")[:MAX_LISTED_FLIGHTS]
    )
    if overbooked:
        raise _capacity_too_low(new_capacity, overbooked)


def _capacity_too_low(new_capacity: int, overbooked: list[tuple[str, int]]) -> BusinessConflict:
    details = ", ".join(f"{number} ({count} active)" for number, count in overbooked)
    return BusinessConflict(
        f"Capacity cannot be reduced to {new_capacity}: upcoming flights already have "
        f"more active reservations{': ' + details if details else ''}."
    )


def _ensure_no_future_flights(airplane: Airplane) -> None:
    """An airplane with upcoming flights cannot be deactivated."""
    future_count = _upcoming_flights(airplane).count()
    if future_count:
        raise BusinessConflict(
            f"Airplane {airplane.tail_number} has {future_count} upcoming flight(s). "
            "Reassign them to another airplane before deactivating it."
        )
