"""
Generate a large, realistic, reproducible data set (default 10,000 flights) for
trying the API and measuring the route report at scale.

- Only touches its own records, marked with the "SD" prefix (tail numbers
  "SD-#####", flight numbers "SD####[A-Z]"). Data entered through the API is
  never modified or deleted.
- Writes through the ORM with bulk_create, not through the API services: it is
  an administrative bulk import, so API-only rules (no past departures, no
  changes to departed flights) do not apply. Database constraints still do:
  schedules respect the 1-hour turnaround (exclusion constraint) and every
  flight's booked_seats equals its number of active reservations.
- Deterministic: the same --seed always produces the same data.
"""

import random
import time
from datetime import timedelta

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from airplanes.models import Airplane
from core.utils import normalize_airport_name
from flights.models import MAX_FLIGHT_DURATION, MIN_TURNAROUND, Flight
from reservations.models import Reservation
from reservations.services import RESERVATION_CODE_ALPHABET

SEED_PREFIX = "SD"
AIRPORTS = [
    "Istanbul Airport",
    "Sabiha Gökçen Airport",
    "Ankara Esenboğa Airport",
    "İzmir Adnan Menderes Airport",
    "Antalya Airport",
    "London Heathrow Airport",
    "Paris Charles de Gaulle Airport",
    "Frankfurt Airport",
    "Amsterdam Schiphol Airport",
    "Dubai International Airport",
    "New York JFK Airport",
    "Tokyo Haneda Airport",
]
AIRPLANE_MODELS = [
    ("Airbus A320", 180),
    ("Airbus A321", 220),
    ("Boeing 737-800", 189),
    ("Embraer E190", 100),
    ("ATR 72-600", 70),
    ("Airbus A330-300", 300),
    ("Boeing 787-9", 290),
    ("Airbus A350-900", 325),
]
HISTORY = timedelta(days=365)
FUTURE = timedelta(days=90)
CANCELLED_SHARE = 0.10
FLIGHTS_PER_BATCH = 500  # reservations are generated and written per batch of flights
BULK_BATCH_SIZE = 5000


class Command(BaseCommand):
    help = "Generate reproducible seed data (airplanes, flights, reservations) with the SD prefix."

    def add_arguments(self, parser):
        parser.add_argument("--flights", type=int, default=10_000)
        parser.add_argument("--airplanes", type=int, default=60)
        parser.add_argument("--seed", type=int, default=42, help="Random seed (default 42).")
        parser.add_argument(
            "--clear", action="store_true", help="Delete existing SD seed data first."
        )

    def handle(self, *args, **options):
        flights, airplanes = options["flights"], options["airplanes"]
        if flights < 1 or airplanes < 1:
            raise CommandError("--flights and --airplanes must be at least 1.")
        if flights > 9999 * 27:
            raise CommandError("--flights cannot exceed 269,973 (flight number space).")

        started = time.perf_counter()
        rng = random.Random(options["seed"])

        with transaction.atomic():
            if options["clear"]:
                self._clear()
            elif Airplane.objects.filter(tail_number__startswith=f"{SEED_PREFIX}-").exists():
                raise CommandError("Seed data already exists. Run with --clear to recreate it.")

            planes = self._create_airplanes(rng, airplanes)
            flight_plans = self._plan_flights(rng, planes, flights)
            flight_objs = self._create_flights(flight_plans)
            reservation_count = self._create_reservations(rng, flight_objs, flight_plans)

        self.stdout.write(
            self.style.SUCCESS(
                f"Seeded {len(planes)} airplanes, {len(flight_objs)} flights and "
                f"{reservation_count} reservations in {time.perf_counter() - started:.1f}s "
                f"(seed={options['seed']}). Next: python manage.py generate_route_report"
            )
        )

    # --- steps ------------------------------------------------------------------

    def _clear(self):
        flights = Flight.objects.filter(flight_number__startswith=SEED_PREFIX)
        deleted_res, _ = Reservation.objects.filter(flight__in=flights).delete()
        deleted_flights, _ = flights.delete()
        deleted_planes, _ = Airplane.objects.filter(
            tail_number__startswith=f"{SEED_PREFIX}-"
        ).delete()
        self.stdout.write(
            f"Cleared seed data: {deleted_planes} airplanes, {deleted_flights} flights, "
            f"{deleted_res} reservations."
        )

    def _create_airplanes(self, rng, count):
        planes = []
        for i in range(count):
            model, capacity = rng.choice(AIRPLANE_MODELS)
            planes.append(
                Airplane(
                    tail_number=f"{SEED_PREFIX}-{i + 1:05d}",
                    model=model,
                    capacity=capacity,
                    production_year=rng.randint(2000, 2023),
                )
            )
        return Airplane.objects.bulk_create(planes)

    def _plan_flights(self, rng, planes, total):
        """
        Each airplane flies a chain of flights (next departure = previous
        destination) spread evenly over the time window.

        The window is cut into equal slots, one per flight of the airplane. A
        flight starts at a random point of its slot and is scheduled to end at
        least one turnaround before the slot ends, so consecutive flights are
        always >= 1 hour apart and the exclusion constraint holds.
        """
        airports = [normalize_airport_name(name) for name in AIRPORTS]
        window_start = timezone.now().replace(second=0, microsecond=0) - HISTORY
        window = HISTORY + FUTURE
        max_hours = int(MAX_FLIGHT_DURATION.total_seconds() // 3600)

        plans = []
        per_plane, extra = divmod(total, len(planes))
        for index, plane in enumerate(planes):
            count = per_plane + (1 if index < extra else 0)
            if not count:
                continue
            slot = timedelta(minutes=int(window.total_seconds() // 60 // count))  # whole minutes
            location = rng.choice(airports)
            for k in range(count):
                longest = min(
                    max_hours, max(1, int((slot - MIN_TURNAROUND).total_seconds() // 3600))
                )
                duration = timedelta(minutes=rng.randint(60, longest * 60))
                free = slot - duration - MIN_TURNAROUND
                departure_time = (
                    window_start
                    + k * slot
                    + timedelta(minutes=rng.randint(0, max(0, int(free.total_seconds() // 60))))
                )
                destination = rng.choice([a for a in airports if a != location])
                fill = rng.random()
                booked_total = round(fill * plane.capacity)
                statuses = [rng.random() >= CANCELLED_SHARE for _ in range(booked_total)]
                plans.append(
                    {
                        "airplane": plane,
                        "departure": location,
                        "destination": destination,
                        "departure_time": departure_time,
                        "arrival_time": departure_time + duration,
                        "statuses": statuses,
                    }
                )
                location = destination
        return plans

    def _create_flights(self, plans):
        flights = [
            Flight(
                flight_number=self._flight_number(i),
                departure=p["departure"],
                destination=p["destination"],
                departure_time=p["departure_time"],
                arrival_time=p["arrival_time"],
                airplane=p["airplane"],
                seat_capacity=p["airplane"].capacity,
                booked_seats=sum(p["statuses"]),
            )
            for i, p in enumerate(plans)
        ]
        created = Flight.objects.bulk_create(flights, batch_size=BULK_BATCH_SIZE)
        self.stdout.write(f"Created {len(created)} flights.")
        return created

    def _create_reservations(self, rng, flights, plans):
        used_codes = set(Reservation.objects.values_list("reservation_code", flat=True))
        total = 0
        for start in range(0, len(flights), FLIGHTS_PER_BATCH):
            batch = []
            for offset, flight in enumerate(flights[start : start + FLIGHTS_PER_BATCH]):
                flight_index = start + offset
                for seat, active in enumerate(plans[flight_index]["statuses"]):
                    batch.append(
                        Reservation(
                            reservation_code=self._unique_code(rng, used_codes),
                            passenger_name=f"Seed Passenger {flight_index}-{seat}",
                            passenger_email=f"passenger{flight_index}.{seat}@seed.example",
                            flight=flight,
                            status=active,
                        )
                    )
            Reservation.objects.bulk_create(batch, batch_size=BULK_BATCH_SIZE)
            total += len(batch)
            done = min(start + FLIGHTS_PER_BATCH, len(flights))
            self.stdout.write(f"  reservations: {total} (flights {done}/{len(flights)})")
        return total

    # --- helpers ----------------------------------------------------------------

    @staticmethod
    def _flight_number(index: int) -> str:
        # SD1..SD9999, then SD1A..SD9999A, SD1B... (fits the IATA-style validator)
        number, round_ = index % 9999 + 1, index // 9999
        suffix = "" if round_ == 0 else chr(ord("A") + round_ - 1)
        return f"{SEED_PREFIX}{number}{suffix}"

    @staticmethod
    def _unique_code(rng, used: set) -> str:
        # Seeded `random` is fine for test data (reproducible); real codes use `secrets`.
        while True:
            code = "".join(rng.choice(RESERVATION_CODE_ALPHABET) for _ in range(6))
            if code not in used:
                used.add(code)
                return code
