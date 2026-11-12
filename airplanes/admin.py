from django.contrib import admin

from airplanes.models import Airplane
from core.admin import ReadOnlyModelAdmin


@admin.register(Airplane)
class AirplaneAdmin(ReadOnlyModelAdmin):
    list_display = ["tail_number", "model", "capacity", "production_year", "status"]
    list_filter = ["status", "model"]
    search_fields = ["tail_number", "model"]
