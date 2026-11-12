"""
Business logic for reservations.

Every write runs in its own transaction. Locks are always taken in the order
Airplane -> Flight -> Reservation, which prevents deadlocks between services.

Occupancy: each flight stores its own seat count (`seat_capacity`) and the
number of active reservations (`booked_seats`). A reservation locks the flight
row, checks the counter and increments it. Under PostgreSQL's default READ
COMMITTED isolation two concurrent requests could otherwise both see 179/180
and both insert; with the lock the second request waits, then sees 180/180.
The `flight_booked_within_capacity` CheckConstraint is the final guarantee.
"""

import logging
import secrets

from django.db import IntegrityError, transaction
from django.db.models import F
from django.utils import timezone

from core.db import translate_integrity_errors, unique_field_constraint_name, violated_constraint
from core.exceptions import BusinessConflict
from flights.models import Flight
from reservations.emails import send_reservation_confirmation
from reservations.models import RESERVATION_CODE_LENGTH, Reservation

logger = logging.getLogger(__name__)

# Uppercase letters and digits without look-alikes (0/O, 1/I/L): 31 characters,
# 31^6 ≈ 887 million possible codes.
RESERVATION_CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
MAX_CODE_ATTEMPTS = 5

CODE_UNIQUE = unique_field_constraint_name(Reservation, "reservation_code")
PASSENGER_UNIQUE = "reservation_unique_active_passenger"
CAPACITY_CONSTRAINT = "flight_booked_within_capacity"


def generate_reservation_code() -> str:
    # `secrets` is cryptographically secure; `random` codes would be predictable.
    return "".join(
        secrets.choice(RESERVATION_CODE_ALPHABET) for _ in range(RESERVATION_CODE_LENGTH)
    )


def create_reservation(*, flight: Flight, passenger_name: str, passenger_email: str) -> Reservation:
    with transaction.atomic():
        flight = Flight.objects.select_for_update().get(pk=flight.pk)

        if flight.departure_time <= timezone.now():
            raise BusinessConflict(
                f"Flight {flight.flight_number} has already departed; reservations are closed."
            )
        if _has_active_duplicate(flight.pk, passenger_name, passenger_email):
            raise _duplicate_passenger(passenger_name, flight)
        if flight.booked_seats >= flight.seat_capacity:
            raise _fully_booked(flight)

        with translate_integrity_errors({CAPACITY_CONSTRAINT: lambda: _fully_booked(flight)}):
            Flight.objects.filter(pk=flight.pk).update(booked_seats=F("booked_seats") + 1)
        reservation = _insert_with_unique_code(
            flight=flight, passenger_name=passenger_name, passenger_email=passenger_email
        )
        # Sent only after a successful commit: a rolled-back booking never gets an
        # email, and the flight lock is not held while talking to the mail server.
        transaction.on_commit(lambda: send_reservation_confirmation(reservation.pk))
    logger.info(
        "Reservation %s created on flight %s", reservation.reservation_code, flight.flight_number
    )
    return reservation


@transaction.atomic
def update_reservation(reservation: Reservation, data: dict) -> Reservation:
    """
    Correct passenger details and/or cancel. Cancellation is final: a cancelled
    reservation cannot be re-activated (the client creates a new one instead),
    which also closes any way of exceeding capacity through PATCH.
    """
    # A reservation never changes flight, so its flight id is safe to use for
    # taking the locks in the global order: flight first, then the reservation.
    flight = Flight.objects.select_for_update().get(pk=reservation.flight_id)
    reservation = Reservation.objects.select_for_update().get(pk=reservation.pk)

    changed = {field for field, value in data.items() if getattr(reservation, field) != value}
    if not changed:
        return reservation

    # A departed flight is history: its reservations (and therefore its
    # booked_seats and the route report) must not change any more.
    if flight.departure_time <= timezone.now():
        raise BusinessConflict(
            f"Flight {flight.flight_number} has already departed; its reservations "
            "can no longer be modified."
        )

    if data.get("status") is True and not reservation.status:
        raise BusinessConflict(
            f"Reservation {reservation.reservation_code} is cancelled and cannot be "
            "re-activated. Create a new reservation instead."
        )

    cancelling = reservation.status and data.get("status") is False
    new_name = data.get("passenger_name", reservation.passenger_name)
    new_email = data.get("passenger_email", reservation.passenger_email)
    if reservation.status and not cancelling:
        if _has_active_duplicate(flight.pk, new_name, new_email, exclude_id=reservation.pk):
            raise _duplicate_passenger(new_name, flight)

    for field, value in data.items():
        setattr(reservation, field, value)
    with translate_integrity_errors(
        {PASSENGER_UNIQUE: lambda: _duplicate_passenger(new_name, flight)}
    ):
        reservation.save()

    if cancelling:
        Flight.objects.filter(pk=flight.pk).update(booked_seats=F("booked_seats") - 1)
        logger.info("Reservation %s cancelled", reservation.reservation_code)
    return reservation


# --- Helpers -----------------------------------------------------------------


def _has_active_duplicate(
    flight_id: int, passenger_name: str, passenger_email: str, exclude_id: int | None = None
) -> bool:
    return (
        Reservation.objects.filter(
            flight_id=flight_id,
            status=True,
            passenger_name__iexact=passenger_name,
            passenger_email__iexact=passenger_email,
        )
        .exclude(pk=exclude_id)
        .exists()
    )


def _insert_with_unique_code(
    *, flight: Flight, passenger_name: str, passenger_email: str
) -> Reservation:
    """
    Uniqueness of the code is guaranteed by the database, not by a prior lookup
    (check-then-insert would race). On the rare collision the insert is retried
    with a new code inside a savepoint, so the outer transaction stays usable.
    """
    for _ in range(MAX_CODE_ATTEMPTS):
        code = generate_reservation_code()
        try:
            with transaction.atomic():
                return Reservation.objects.create(
                    reservation_code=code,
                    flight=flight,
                    passenger_name=passenger_name,
                    passenger_email=passenger_email,
                )
        except IntegrityError as exc:
            constraint = violated_constraint(exc)
            if constraint == PASSENGER_UNIQUE:
                raise _duplicate_passenger(passenger_name, flight) from exc
            if constraint != CODE_UNIQUE:
                raise
            logger.warning("Reservation code collision on %s, retrying", code)
    raise RuntimeError(f"Could not generate a unique reservation code in {MAX_CODE_ATTEMPTS} tries")


def _fully_booked(flight: Flight) -> BusinessConflict:
    return BusinessConflict(
        f"Flight {flight.flight_number} is fully booked "
        f"({flight.booked_seats}/{flight.seat_capacity})."
    )


def _duplicate_passenger(passenger_name: str, flight: Flight) -> BusinessConflict:
    return BusinessConflict(
        f"Passenger '{passenger_name}' already has an active reservation on flight "
        f"{flight.flight_number}."
    )
