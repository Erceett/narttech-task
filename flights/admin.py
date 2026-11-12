from django.contrib import admin

from core.admin import ReadOnlyModelAdmin
from flights.models import Flight


@admin.register(Flight)
class FlightAdmin(ReadOnlyModelAdmin):
    list_display = [
        "flight_number",
        "departure",
        "destination",
        "departure_time",
        "arrival_time",
        "airplane",
        "booked_seats",
        "seat_capacity",
    ]
    list_select_related = ["airplane"]
    list_filter = ["departure", "destination"]
    search_fields = ["flight_number", "departure", "destination"]
    date_hierarchy = "departure_time"
