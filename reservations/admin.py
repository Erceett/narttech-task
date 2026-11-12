from django.contrib import admin

from core.admin import ReadOnlyModelAdmin
from reservations.models import Reservation


@admin.register(Reservation)
class ReservationAdmin(ReadOnlyModelAdmin):
    list_display = ["reservation_code", "passenger_name", "passenger_email", "flight", "status"]
    list_select_related = ["flight"]
    list_filter = ["status"]
    search_fields = ["reservation_code", "passenger_name", "passenger_email"]
