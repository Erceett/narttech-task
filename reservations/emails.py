"""
Reservation confirmation email.

Called through `transaction.on_commit` from reservations.services, i.e. only
after the reservation is safely stored. A failing mail server must never undo
or fail a booking, so errors are logged instead of raised.
"""

import logging

from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.utils.html import format_html, format_html_join

from core.utils import format_utc
from reservations.models import Reservation

logger = logging.getLogger(__name__)


def send_reservation_confirmation(reservation_id: int) -> None:
    try:
        reservation = Reservation.objects.select_related("flight").get(pk=reservation_id)
        message = build_confirmation_email(reservation)
        message.send()
    except Exception:
        # Deliberately broad: SMTP, network and DNS errors all surface differently.
        logger.exception("Could not send confirmation email for reservation id=%s", reservation_id)
        return
    logger.info(
        "Confirmation email sent for reservation %s to %s",
        reservation.reservation_code,
        reservation.passenger_email,
    )


def build_confirmation_email(reservation: Reservation) -> EmailMultiAlternatives:
    flight = reservation.flight
    details = [
        ("Reservation code", reservation.reservation_code),
        ("Flight", flight.flight_number),
        ("Route", f"{flight.departure} -> {flight.destination}"),
        ("Departure", format_utc(flight.departure_time)),
        ("Arrival", format_utc(flight.arrival_time)),
    ]

    subject = f"Reservation confirmed - {reservation.reservation_code} ({flight.flight_number})"

    text_body = "\n".join(
        [
            f"Dear {reservation.passenger_name},",
            "",
            "Your reservation is confirmed.",
            "",
            *(f"{label:<17}: {value}" for label, value in details),
            "",
            "All times are in UTC.",
        ]
    )

    # format_html escapes every value, so passenger input cannot inject HTML.
    html_body = format_html(
        "<p>Dear {},</p>"
        "<p>Your reservation is confirmed.</p>"
        '<table cellpadding="6" style="border-collapse:collapse">{}</table>'
        "<p>All times are in UTC.</p>",
        reservation.passenger_name,
        format_html_join(
            "",
            '<tr><td style="color:#555">{}</td><td><strong>{}</strong></td></tr>',
            details,
        ),
    )

    message = EmailMultiAlternatives(
        subject=subject,
        body=text_body,
        from_email=settings.DEFAULT_FROM_EMAIL,
        to=[reservation.passenger_email],
    )
    message.attach_alternative(html_body, "text/html")
    return message
