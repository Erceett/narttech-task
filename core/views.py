import logging

from django.db import DatabaseError, connection
from drf_spectacular.utils import extend_schema, inline_serializer
from rest_framework import serializers, status
from rest_framework.response import Response
from rest_framework.views import APIView

logger = logging.getLogger(__name__)


class HealthCheckView(APIView):
    # Liveness check that also verifies the database connection.

    @extend_schema(
        summary="Health check",
        description=(
            'Returns `{"status": "ok"}` when the API and its database respond, '
            "or 503 when the database is unreachable."
        ),
        responses={
            200: inline_serializer("HealthCheck", {"status": serializers.CharField()}),
            503: inline_serializer("HealthCheckFailed", {"status": serializers.CharField()}),
        },
    )
    def get(self, request):
        try:
            with connection.cursor() as cursor:
                cursor.execute("SELECT 1")
        except DatabaseError:
            logger.exception("Health check failed: database is unreachable")
            return Response({"status": "unavailable"}, status=status.HTTP_503_SERVICE_UNAVAILABLE)
        return Response({"status": "ok"})
