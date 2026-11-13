from django.contrib import admin

from core.admin import ReadOnlyModelAdmin
from reports.models import RouteReport


@admin.register(RouteReport)
class RouteReportAdmin(ReadOnlyModelAdmin):
    list_display = [
        "departure",
        "destination",
        "total_flights",
        "total_seats",
        "used_seats",
        "occupancy_rate",
        "most_used_plane_model",
        "generated_at",
    ]
    search_fields = ["departure", "destination", "most_used_plane_model"]
