"""
Business logic for flights.

Every write runs in its own transaction. Locks are always taken in the order
Airplane -> Flight -> Reservation, which prevents deadlocks between services.

Schedule conflicts are checked twice: here, to return a descriptive error, and
by the `flight_no_overlap_per_airplane` ExclusionConstraint in the database,
which also covers writes that bypass this module and concurrent requests.
"""

import logging
from datetime import datetime

from django.db import transaction
from django.utils import timezone

from airplanes.models import Airplane
from core.db import translate_integrity_errors, unique_field_constraint_name
from core.exceptions import BusinessConflict, DomainValidationError
from core.utils import format_utc
from flights.models import MIN_TURNAROUND, Flight

logger = logging.getLogger(__name__)

FLIGHT_NUMBER_UNIQUE = unique_field_constraint_name(Flight, "flight_number")
NO_OVERLAP_CONSTRAINT = "flight_no_overlap_per_airplane"
CAPACITY_CONSTRAINT = "flight_booked_within_capacity"
SCHEDULE_FIELDS = ("departure_time", "arrival_time", "airplane")
TURNAROUND_MINUTES = int(MIN_TURNAROUND.total_seconds() // 60)


def create_flight(
    *,
    flight_number: str,
    departure: str,
    destination: str,
    departure_time: datetime,
    arrival_time: datetime,
    airplane: Airplane,
) -> Flight:
    with transaction.atomic():
        _ensure_departure_in_future(departure_time)
        _ensure_flight_number_available(flight_number)

        # Lock the airplane: serializes scheduling for this airplane, so two
        # concurrent requests cannot both pass the conflict check.
        airplane = Airplane.objects.select_for_update().get(pk=airplane.pk)
        _ensure_airplane_active(airplane)
        _ensure_no_schedule_conflict(airplane, departure_time, arrival_time)

        with translate_integrity_errors(
            {
                FLIGHT_NUMBER_UNIQUE: lambda: _flight_number_taken(flight_number),
                NO_OVERLAP_CONSTRAINT: lambda: _generic_overlap(airplane),
            }
        ):
            flight = Flight.objects.create(
                flight_number=flight_number,
                departure=departure,
                destination=destination,
                departure_time=departure_time,
                arrival_time=arrival_time,
                airplane=airplane,
                seat_capacity=airplane.capacity,  # snapshot at scheduling time
            )
    logger.info("Flight %s created (id=%s)", flight.flight_number, flight.pk)
    return flight


@transaction.atomic
def update_flight(flight: Flight, data: dict) -> Flight:
    """Apply a partial update, re-running every rule affected by the changed fields."""
    new_airplane = data.get("airplane")
    flight, airplanes = _lock_flight_and_airplanes(flight.pk, new_airplane)
    target_airplane_id = new_airplane.pk if new_airplane else flight.airplane_id

    changed = {
        field
        for field, value in data.items()
        if (value.pk if field == "airplane" else value)
        != (flight.airplane_id if field == "airplane" else getattr(flight, field))
    }
    if not changed:
        return flight

    # A departed flight is history: changing any field would rewrite past data
    # (and the route report built from it).
    if flight.departure_time <= timezone.now():
        raise BusinessConflict(
            f"Flight {flight.flight_number} has already departed and can no longer be modified."
        )

    schedule_changed = changed & set(SCHEDULE_FIELDS)
    if "departure_time" in changed:
        _ensure_departure_in_future(data["departure_time"])
    if "flight_number" in changed:
        _ensure_flight_number_available(data["flight_number"], exclude_id=flight.pk)

    airplane = airplanes[target_airplane_id]
    if "airplane" in changed:
        _ensure_airplane_active(airplane)
        _ensure_airplane_can_seat_bookings(flight, airplane)
    if schedule_changed:
        _ensure_no_schedule_conflict(
            airplane,
            data.get("departure_time", flight.departure_time),
            data.get("arrival_time", flight.arrival_time),
            exclude_id=flight.pk,
        )

    for field in changed:
        setattr(flight, field, data[field])
    if "airplane" in changed:
        # The flight now uses the new airplane's seat count.
        flight.seat_capacity = airplane.capacity
    with translate_integrity_errors(
        {
            FLIGHT_NUMBER_UNIQUE: lambda: _flight_number_taken(flight.flight_number),
            NO_OVERLAP_CONSTRAINT: lambda: _generic_overlap(airplane),
            CAPACITY_CONSTRAINT: lambda: _too_small(flight, airplane),
        }
    ):
        flight.save()
    logger.info("Flight %s updated: %s", flight.flight_number, sorted(changed))
    return flight


@transaction.atomic
def delete_flight(flight: Flight) -> None:
    """
    Delete an upcoming flight that has no active reservations.

    Cancelled reservations would block the delete (on_delete=PROTECT), so they
    are removed first, in the same transaction: either both go or neither does.
    Locking the flight stops new reservations from being created meanwhile.
    """
    flight = Flight.objects.select_for_update().get(pk=flight.pk)

    if flight.departure_time <= timezone.now():
        raise BusinessConflict(
            f"Flight {flight.flight_number} has already departed and cannot be deleted."
        )

    if flight.booked_seats:
        raise BusinessConflict(
            f"Flight {flight.flight_number} has {flight.booked_seats} active reservation(s). "
            "Cancel them before deleting the flight."
        )

    cancelled_deleted, _ = flight.reservations.filter(status=False).delete()
    flight.delete()
    logger.info(
        "Flight %s deleted (with %s cancelled reservation(s))",
        flight.flight_number,
        cancelled_deleted,
    )


# --- Locking -----------------------------------------------------------------


MAX_LOCK_ATTEMPTS = 5


class _StaleAirplaneRead(Exception):
    """The flight moved to another airplane between our unlocked read and the locks."""


def _lock_flight_and_airplanes(
    flight_id: int, new_airplane: Airplane | None
) -> tuple[Flight, dict[int, Airplane]]:
    """
    Lock the flight's current airplane (and the new one, if it is changing),
    then the flight, following the global Airplane -> Flight order.

    The airplanes are locked lowest id first, so two updates moving flights
    between the same airplanes in opposite directions cannot deadlock.

    The current airplane id has to be read without a lock first. If the flight
    was moved to an airplane we did not lock in the meantime, the attempt is
    rolled back to its savepoint, which in PostgreSQL also releases the row
    locks taken inside it. Retrying while still holding the flight lock would
    take an airplane lock after a flight lock, i.e. the reverse order, which
    deadlocks against update_airplane (found by a concurrency stress test).
    """
    for _ in range(MAX_LOCK_ATTEMPTS):
        try:
            with transaction.atomic():  # savepoint: rolled back (locks freed) on retry
                current_id = Flight.objects.values_list("airplane_id", flat=True).get(pk=flight_id)
                ids = {current_id, new_airplane.pk if new_airplane else current_id}
                airplanes = {
                    a.pk: a
                    for a in Airplane.objects.select_for_update().filter(pk__in=ids).order_by("pk")
                }
                flight = Flight.objects.select_for_update().get(pk=flight_id)
                if flight.airplane_id not in airplanes:
                    raise _StaleAirplaneRead
                return flight, airplanes
        except _StaleAirplaneRead:
            continue
    raise BusinessConflict("The flight is being modified by other requests. Please retry.")


# --- Rules -------------------------------------------------------------------


def _ensure_departure_in_future(departure_time: datetime) -> None:
    if departure_time <= timezone.now():
        raise DomainValidationError("Departure time must be in the future.", field="departure_time")


def _ensure_flight_number_available(flight_number: str, exclude_id: int | None = None) -> None:
    taken = Flight.objects.filter(flight_number=flight_number).exclude(pk=exclude_id).exists()
    if taken:
        raise _flight_number_taken(flight_number)


def _flight_number_taken(flight_number: str) -> BusinessConflict:
    return BusinessConflict(f"Flight with flight_number '{flight_number}' already exists.")


def _ensure_airplane_active(airplane: Airplane) -> None:
    if not airplane.status:
        raise BusinessConflict(
            f"Airplane {airplane.tail_number} is inactive and cannot be assigned to flights."
        )


def _ensure_airplane_can_seat_bookings(flight: Flight, airplane: Airplane) -> None:
    if flight.booked_seats > airplane.capacity:
        raise _too_small(flight, airplane)


def _too_small(flight: Flight, airplane: Airplane) -> BusinessConflict:
    return BusinessConflict(
        f"Airplane {airplane.tail_number} has {airplane.capacity} seats but flight "
        f"{flight.flight_number} already has {flight.booked_seats} active reservations."
    )


def _ensure_no_schedule_conflict(
    airplane: Airplane,
    departure_time: datetime,
    arrival_time: datetime,
    exclude_id: int | None = None,
) -> None:
    """
    Two flights of the same airplane conflict when their [departure, arrival + 1h)
    intervals overlap, i.e. when
        other.departure < new.arrival + 1h  AND  other.arrival + 1h > new.departure
    """
    conflict = (
        Flight.objects.filter(
            airplane=airplane,
            departure_time__lt=arrival_time + MIN_TURNAROUND,
            arrival_time__gt=departure_time - MIN_TURNAROUND,
        )
        .exclude(pk=exclude_id)
        .order_by("departure_time")
        .first()
    )
    if conflict:
        raise BusinessConflict(
            f"Schedule conflict: airplane {airplane.tail_number} is assigned to flight "
            f"{conflict.flight_number} ({format_utc(conflict.departure_time)} - "
            f"{format_utc(conflict.arrival_time)}). Consecutive flights of the same airplane "
            f"need at least {TURNAROUND_MINUTES} minutes between arrival and the next departure."
        )


def _generic_overlap(airplane: Airplane) -> BusinessConflict:
    return BusinessConflict(
        f"Schedule conflict: airplane {airplane.tail_number} already has an overlapping flight "
        f"(at least {TURNAROUND_MINUTES} minutes are required between flights)."
    )
