from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from reports.services import export_route_reports_to_excel, generate_route_report

DEFAULT_OUTPUT = "route_report.xlsx"


class Command(BaseCommand):
    help = (
        "Aggregate all flights per (departure, destination) route, upsert the results "
        "into the RouteReport table and export every RouteReport row to Excel."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--output",
            default=DEFAULT_OUTPUT,
            help=f"Path of the Excel file to write (default: {DEFAULT_OUTPUT}).",
        )

    def handle(self, *args, **options):
        path = Path(options["output"]).expanduser().resolve()
        # Fail before touching the database if the file cannot be written
        # (missing folder, no permission, or the file is open in Excel on Windows).
        self._ensure_writable(path)

        result = generate_route_report()

        for row in result.rows:
            self.stdout.write(self._format_route(row))

        try:
            exported = export_route_reports_to_excel(path)
        except OSError as exc:
            raise CommandError(
                f"The report was saved to the database, but writing {path} failed: {exc}"
            ) from exc

        self.stdout.write(
            self.style.SUCCESS(
                f"{len(result.rows)} routes processed ({result.created} created, "
                f"{result.updated} updated) in {result.duration_seconds:.2f}s.\n"
                f"Excel report ({exported} routes): {path}"
            )
        )

    @staticmethod
    def _ensure_writable(path: Path) -> None:
        if not path.parent.is_dir():
            raise CommandError(f"Output folder does not exist: {path.parent}")
        try:
            with path.open("ab"):
                pass
        except OSError as exc:
            raise CommandError(
                f"Cannot write to {path} ({exc.strerror}). Is the file open in another program?"
            ) from exc

    @staticmethod
    def _format_route(row: dict) -> str:
        return (
            f"{row['departure']} → {row['destination']}\n"
            f"  Flights:         {row['total_flights']}\n"
            f"  Total Seats:     {row['total_seats']}\n"
            f"  Used Seats:      {row['used_seats']}\n"
            f"  Occupancy:       {row['occupancy_rate']}%\n"
            f"  Most Used Plane: {row['most_used_plane_model']}\n"
        )
