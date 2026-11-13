"""
Route utilization report: aggregate flights per (departure, destination),
upsert the results into RouteReport and export them to Excel.

All aggregation runs inside PostgreSQL in a single query built with the ORM
(no raw SQL, no Python loop over flights):

- total_flights = COUNT(flights)
- total_seats   = SUM(seat_capacity)  -> the seat count of each flight's airplane
                                         when it flew (snapshot), so occupancy can
                                         never exceed 100% after a capacity change
- used_seats    = SUM(booked_seats)   -> the per-flight active reservation counter,
                                         maintained transactionally by the services;
                                         avoids joining the reservations table
- occupancy     = ROUND(used * 100 / total, 2), computed as NUMERIC in the database
- most used model: correlated subqueries; all tied models, alphabetical, " / "
"""

import time
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

from django.contrib.postgres.expressions import ArraySubquery
from django.db import transaction
from django.db.models import (
    Count,
    DecimalField,
    F,
    Func,
    OuterRef,
    Subquery,
    Sum,
    TextField,
    Value,
)
from django.db.models.functions import Cast, Coalesce, NullIf, Round
from django.utils import timezone
from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from flights.models import Flight
from reports.models import RouteReport

TIED_MODEL_SEPARATOR = " / "
METRIC_FIELDS = [
    "total_flights",
    "total_seats",
    "used_seats",
    "occupancy_rate",
    "most_used_plane_model",
]


@dataclass(frozen=True)
class ReportRunResult:
    rows: list[dict]
    created: int
    updated: int
    generated_at: datetime
    duration_seconds: float


# --- Aggregation ----------------------------------------------------------------


class RouteArrayToString(Func):
    """
    array_to_string() over a subquery correlated only on the route columns.

    Django adds every non-aggregate annotation to GROUP BY. For this expression
    that would force PostgreSQL to evaluate the correlated subquery once per
    flight row (before grouping) instead of once per route. The subquery only
    references departure/destination, which are already grouping columns, so it
    contributes nothing to GROUP BY.
    """

    function = "array_to_string"
    output_field = TextField()

    def get_group_by_cols(self):
        return []


def _model_usage_on_route(departure_ref, destination_ref):
    """Flights of one route grouped by airplane model, with a usage count `n`."""
    return (
        Flight.objects.filter(departure=departure_ref, destination=destination_ref)
        .order_by()  # drop Meta.ordering so it does not leak into GROUP BY
        .values("airplane__model")
        .annotate(n=Count("pk"))
    )


def _most_used_models_expression():
    """
    SQL expression returning the most frequent model(s) of the outer row's route.

    - `top_count`: highest usage count on the route. It sits two levels deep,
      hence OuterRef(OuterRef(...)) to reach the outer (route) query.
    - `tied`: every model whose count equals that maximum, alphabetically.
    - ArraySubquery collects them into an array; array_to_string joins them.
    """
    top_count = (
        _model_usage_on_route(OuterRef(OuterRef("departure")), OuterRef(OuterRef("destination")))
        .order_by("-n")
        .values("n")[:1]
    )
    tied = (
        _model_usage_on_route(OuterRef("departure"), OuterRef("destination"))
        .filter(n=Subquery(top_count))
        .order_by("airplane__model")
        .values("airplane__model")
    )
    return RouteArrayToString(ArraySubquery(tied), Value(TIED_MODEL_SEPARATOR))


def route_stats_queryset():
    """One row per route with every metric of the report, ordered alphabetically."""
    percentage = DecimalField(max_digits=12, decimal_places=4)
    return (
        Flight.objects.order_by()
        .values("departure", "destination")
        .annotate(
            total_flights=Count("pk"),
            total_seats=Sum("seat_capacity"),
            used_seats=Sum("booked_seats"),
        )
        .annotate(
            # NullIf guards against division by zero (seat_capacity >= 1 makes it
            # impossible today); Coalesce turns that NULL into 0.00.
            occupancy_rate=Coalesce(
                Round(
                    Cast(F("used_seats"), percentage) * 100 / NullIf(F("total_seats"), 0),
                    2,
                ),
                Value(Decimal("0.00")),
                output_field=percentage,
            ),
            most_used_plane_model=_most_used_models_expression(),
        )
        .order_by("departure", "destination")
    )


# --- Persist ----------------------------------------------------------------------


@transaction.atomic
def upsert_route_reports(rows: list[dict], generated_at: datetime) -> tuple[int, int]:
    """
    Insert or update one RouteReport per route in a single
    INSERT ... ON CONFLICT (departure, destination) DO UPDATE statement.

    Routes that no longer have flights are left untouched (spec: "upsert"), so
    their rows keep an older generated_at. Returns (created, updated).
    """
    existing = set(RouteReport.objects.values_list("departure", "destination"))
    reports = [
        RouteReport(
            departure=row["departure"],
            destination=row["destination"],
            total_flights=row["total_flights"],
            total_seats=row["total_seats"],
            used_seats=row["used_seats"],
            occupancy_rate=row["occupancy_rate"],
            most_used_plane_model=row["most_used_plane_model"],
            generated_at=generated_at,
        )
        for row in rows
    ]
    RouteReport.objects.bulk_create(
        reports,
        update_conflicts=True,
        unique_fields=["departure", "destination"],
        update_fields=[*METRIC_FIELDS, "generated_at"],
        batch_size=1000,
    )
    updated = sum(1 for row in rows if (row["departure"], row["destination"]) in existing)
    return len(rows) - updated, updated


def generate_route_report() -> ReportRunResult:
    started = time.perf_counter()
    generated_at = timezone.now()
    rows = list(route_stats_queryset())
    created, updated = upsert_route_reports(rows, generated_at)
    return ReportRunResult(
        rows=rows,
        created=created,
        updated=updated,
        generated_at=generated_at,
        duration_seconds=time.perf_counter() - started,
    )


# --- Excel export -----------------------------------------------------------------

EXCEL_COLUMNS = [
    # (header, width, RouteReport field)
    # Widths leave room for the autofilter drop-down arrow in the header cell.
    ("Departure", 32, "departure"),
    ("Destination", 32, "destination"),
    ("Total Flights", 17, "total_flights"),
    ("Total Seats", 16, "total_seats"),
    ("Used Seats", 15, "used_seats"),
    ("Occupancy", 15, "occupancy_rate"),
    ("Most Used Plane Model", 36, "most_used_plane_model"),
    ("Generated At (UTC)", 24, "generated_at"),
]
HEADER_FONT = Font(bold=True, color="FFFFFF")
HEADER_FILL = PatternFill("solid", fgColor="1F4E78")
TOTAL_FONT = Font(bold=True)
TOTAL_BORDER = Border(top=Side(style="thin"))
INTEGER_FORMAT = "#,##0"
PERCENT_FORMAT = "0.00%"
DATETIME_FORMAT = "yyyy-mm-dd hh:mm"


def export_route_reports_to_excel(path: Path) -> int:
    """
    Write every RouteReport row (spec: "export all records") to a formatted
    workbook, followed by a totals row computed in the database. Returns the
    number of route rows written.
    """
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Route Report"

    for col, (header, width, _) in enumerate(EXCEL_COLUMNS, start=1):
        cell = sheet.cell(row=1, column=col, value=header)
        cell.font = HEADER_FONT
        cell.fill = HEADER_FILL
        cell.alignment = Alignment(horizontal="center", vertical="center")
        sheet.column_dimensions[get_column_letter(col)].width = width

    fields = [field for _, _, field in EXCEL_COLUMNS]
    row_index = 1
    for row_index, values in enumerate(
        RouteReport.objects.order_by("departure", "destination").values_list(*fields), start=2
    ):
        record = dict(zip(fields, values, strict=True))
        _write_report_row(sheet, row_index, record)

    route_count = row_index - 1
    if route_count:
        sheet.auto_filter.ref = f"A1:{get_column_letter(len(EXCEL_COLUMNS))}{row_index}"
    sheet.freeze_panes = "A2"
    _write_totals_row(sheet, row_index + 1)

    workbook.save(path)
    return route_count


def _write_report_row(sheet, row_index: int, record: dict) -> None:
    for col, (_, _, field) in enumerate(EXCEL_COLUMNS, start=1):
        value = record[field]
        cell = sheet.cell(row=row_index, column=col)
        if field == "occupancy_rate":
            cell.value = float(value) / 100  # stored as 80.56 -> shown as 80.56%
            cell.number_format = PERCENT_FORMAT
        elif field == "generated_at":
            cell.value = value.astimezone(UTC).replace(tzinfo=None)  # Excel has no time zones
            cell.number_format = DATETIME_FORMAT
        else:
            cell.value = value
            if isinstance(value, int):
                cell.number_format = INTEGER_FORMAT


def _write_totals_row(sheet, row_index: int) -> None:
    totals = RouteReport.objects.aggregate(
        total_flights=Coalesce(Sum("total_flights"), 0),
        total_seats=Coalesce(Sum("total_seats"), 0),
        used_seats=Coalesce(Sum("used_seats"), 0),
    )
    overall = totals["used_seats"] / totals["total_seats"] if totals["total_seats"] else 0
    values = {
        "departure": "TOTAL",
        "total_flights": totals["total_flights"],
        "total_seats": totals["total_seats"],
        "used_seats": totals["used_seats"],
        "occupancy_rate": overall,
    }
    for col, (_, _, field) in enumerate(EXCEL_COLUMNS, start=1):
        cell = sheet.cell(row=row_index, column=col, value=values.get(field))
        cell.font = TOTAL_FONT
        cell.border = TOTAL_BORDER
        if field == "occupancy_rate":
            cell.number_format = PERCENT_FORMAT
        elif field in ("total_flights", "total_seats", "used_seats"):
            cell.number_format = INTEGER_FORMAT
