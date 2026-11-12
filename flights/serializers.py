import re

from rest_framework import serializers

from airplanes.models import Airplane
from airplanes.serializers import AirplaneSummarySerializer
from core.fields import StrictDateTimeField
from core.utils import normalize_airport_name
from flights.models import MAX_FLIGHT_DURATION, Flight

# IATA style: 2-character airline code + 1-4 digits + optional suffix, e.g. TK101, BA9.
FLIGHT_NUMBER_RE = re.compile(r"^[A-Z0-9]{2}\d{1,4}[A-Z]?$")

FLIGHT_FIELDS = [
    "id",
    "flight_number",
    "departure",
    "destination",
    "departure_time",
    "arrival_time",
    "airplane",
    "seat_capacity",
    "booked_seats",
    "created_at",
    "updated_at",
]


class FlightListSerializer(serializers.ModelSerializer):
    """List representation: the airplane is returned as its id."""

    class Meta:
        model = Flight
        fields = FLIGHT_FIELDS
        read_only_fields = fields


class FlightDetailSerializer(serializers.ModelSerializer):
    """Single-flight representation: the airplane summary is embedded."""

    airplane = AirplaneSummarySerializer(read_only=True)

    class Meta:
        model = Flight
        fields = FLIGHT_FIELDS
        read_only_fields = fields


class FlightWriteSerializer(serializers.Serializer):
    """
    Validates input for creating (POST) and partially updating (PATCH) a flight.

    Covers field formats and rules that only involve the submitted values
    (arrival after departure, max duration, departure != destination).
    Rules that need the current time or other rows (past dates, airplane status,
    schedule conflicts, capacity) live in flights/services.py.
    """

    flight_number = serializers.CharField(max_length=10)
    departure = serializers.CharField(max_length=100)
    destination = serializers.CharField(max_length=100)
    departure_time = StrictDateTimeField()
    arrival_time = StrictDateTimeField()
    airplane = serializers.PrimaryKeyRelatedField(queryset=Airplane.objects.all())

    def validate_flight_number(self, value):
        value = value.strip().upper()
        if not FLIGHT_NUMBER_RE.match(value):
            raise serializers.ValidationError(
                "Enter a valid flight number: 2-character airline code followed by "
                "1-4 digits (e.g. TK101)."
            )
        return value

    def validate_departure(self, value):
        return self._normalize_airport(value)

    def validate_destination(self, value):
        return self._normalize_airport(value)

    def validate(self, attrs):
        # On PATCH only the sent fields are in attrs; fill the rest from the
        # existing flight so cross-field rules are checked on the final state.
        instance = self.instance

        def final(field):
            return attrs.get(field, getattr(instance, field, None))

        departure_time = final("departure_time")
        arrival_time = final("arrival_time")
        if departure_time and arrival_time:
            if arrival_time <= departure_time:
                raise serializers.ValidationError(
                    {"arrival_time": ["Arrival time must be after departure time."]}
                )
            if arrival_time - departure_time > MAX_FLIGHT_DURATION:
                hours = int(MAX_FLIGHT_DURATION.total_seconds() // 3600)
                raise serializers.ValidationError(
                    {"arrival_time": [f"Flight duration cannot exceed {hours} hours."]}
                )

        if final("departure") and final("departure") == final("destination"):
            raise serializers.ValidationError(
                {"destination": ["Destination must be different from departure."]}
            )
        return attrs

    @staticmethod
    def _normalize_airport(value):
        value = normalize_airport_name(value)
        if not value:
            raise serializers.ValidationError("This field may not be blank.")
        # Normalization can lengthen a value (e.g. "ß" -> "SS").
        if len(value) > 100:
            raise serializers.ValidationError("Ensure this field has no more than 100 characters.")
        return value
