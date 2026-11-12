import logging

from django.db import IntegrityError
from django.db.models import ProtectedError
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import exception_handler as drf_exception_handler

from core.exceptions import DomainError

logger = logging.getLogger(__name__)


def custom_exception_handler(exc, context):
    """
    Extend DRF's handler so domain and database errors become proper HTTP responses
    instead of 500s. Response shapes follow DRF conventions:
    field errors -> {"field": ["message"]}, other errors -> {"detail": "message"}.
    """
    if isinstance(exc, DomainError):
        body = {exc.field: [exc.message]} if exc.field else {"detail": exc.message}
        return Response(body, status=exc.status_code)

    # Safety nets: services translate these into specific messages themselves.
    # Reaching this point means a code path did not, so it is logged for follow-up.
    if isinstance(exc, ProtectedError):
        logger.warning("Unhandled ProtectedError in %s", context.get("view"))
        return Response(
            {"detail": "This record cannot be deleted because other records depend on it."},
            status=status.HTTP_409_CONFLICT,
        )

    if isinstance(exc, IntegrityError):
        logger.warning("Unhandled IntegrityError in %s: %s", context.get("view"), exc)
        return Response(
            {"detail": "The request conflicts with existing data."},
            status=status.HTTP_409_CONFLICT,
        )

    return drf_exception_handler(exc, context)
