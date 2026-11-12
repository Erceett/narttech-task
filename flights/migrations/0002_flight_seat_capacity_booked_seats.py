from django.db import migrations, models
from django.db.models import Count, F, OuterRef, Q, Subquery, Value
from django.db.models.functions import Coalesce


def populate_seat_fields(apps, schema_editor):
    """
    Fill the new columns for flights that already exist, in a single UPDATE
    (no Python loop): seat_capacity from the current airplane capacity,
    booked_seats from the number of active reservations.
    """
    Airplane = apps.get_model("airplanes", "Airplane")
    Flight = apps.get_model("flights", "Flight")
    Reservation = apps.get_model("reservations", "Reservation")

    capacity = Airplane.objects.filter(pk=OuterRef("airplane_id")).values("capacity")[:1]
    active_count = (
        Reservation.objects.filter(flight=OuterRef("pk"), status=True)
        .order_by()
        .values("flight")
        .annotate(total=Count("pk"))
        .values("total")
    )
    Flight.objects.update(
        seat_capacity=Subquery(capacity),
        booked_seats=Coalesce(Subquery(active_count), Value(0)),
    )


class Migration(migrations.Migration):
    dependencies = [
        ("airplanes", "0001_initial"),
        ("flights", "0001_initial"),
        ("reservations", "0001_initial"),
    ]

    operations = [
        # 1) Add the columns; seat_capacity is nullable until it is filled.
        migrations.AddField(
            model_name="flight",
            name="seat_capacity",
            field=models.PositiveSmallIntegerField(null=True),
        ),
        migrations.AddField(
            model_name="flight",
            name="booked_seats",
            field=models.PositiveSmallIntegerField(default=0),
        ),
        # 2) Backfill existing rows.
        migrations.RunPython(populate_seat_fields, migrations.RunPython.noop),
        # 3) Now that every row has a value, make it mandatory.
        migrations.AlterField(
            model_name="flight",
            name="seat_capacity",
            field=models.PositiveSmallIntegerField(),
        ),
        # 4) Constraints last, so they validate the backfilled data.
        migrations.AddConstraint(
            model_name="flight",
            constraint=models.CheckConstraint(
                condition=Q(seat_capacity__gte=1),
                name="flight_seat_capacity_positive",
            ),
        ),
        migrations.AddConstraint(
            model_name="flight",
            constraint=models.CheckConstraint(
                condition=Q(booked_seats__lte=F("seat_capacity")),
                name="flight_booked_within_capacity",
            ),
        ),
    ]
