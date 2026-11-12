import re

from django.utils import timezone
from rest_framework import serializers

from airplanes.models import MAX_CAPACITY, MIN_CAPACITY, MIN_PRODUCTION_YEAR, Airplane
from core.utils import collapse_whitespace

# Country prefix + dash + registration, e.g. TC-NRT, G-EUPT, D-AIMA.
TAIL_NUMBER_RE = re.compile(r"^[A-Z0-9]{1,2}-[A-Z0-9]{1,5}$")


class AirplaneSerializer(serializers.ModelSerializer):
    """Output representation of an airplane."""

    class Meta:
        model = Airplane
        fields = [
            "id",
            "tail_number",
            "model",
            "capacity",
            "production_year",
            "status",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields


class AirplaneSummarySerializer(serializers.ModelSerializer):
    """Compact airplane representation nested inside flight details."""

    class Meta:
        model = Airplane
        fields = ["id", "tail_number", "model", "capacity"]
        read_only_fields = fields


class AirplaneWriteSerializer(serializers.Serializer):
    """
    Validates input for creating (POST) and partially updating (PATCH) an airplane.

    Only checks the format and range of each field. Rules that depend on other
    data (uniqueness, future flights, active reservations) live in
    airplanes/services.py. This serializer never saves anything itself.
    """

    tail_number = serializers.CharField(max_length=10)
    model = serializers.CharField(max_length=100)
    capacity = serializers.IntegerField(min_value=MIN_CAPACITY, max_value=MAX_CAPACITY)
    production_year = serializers.IntegerField(min_value=MIN_PRODUCTION_YEAR)
    status = serializers.BooleanField(required=False, default=True)

    def validate_tail_number(self, value):
        value = value.strip().upper()
        if not TAIL_NUMBER_RE.match(value):
            raise serializers.ValidationError(
                "Enter a valid tail number: country prefix, dash and registration (e.g. TC-NRT)."
            )
        return value

    def validate_model(self, value):
        return collapse_whitespace(value)

    def validate_production_year(self, value):
        current_year = timezone.now().year
        if value > current_year:
            raise serializers.ValidationError(
                f"Production year cannot be in the future (max {current_year})."
            )
        return value
