from drf_spectacular.utils import OpenApiResponse, extend_schema, extend_schema_view
from rest_framework import mixins, status, viewsets
from rest_framework.response import Response

from reservations import services
from reservations.models import Reservation
from reservations.serializers import (
    ReservationCreateSerializer,
    ReservationSerializer,
    ReservationUpdateSerializer,
)


@extend_schema_view(
    list=extend_schema(summary="List reservations"),
    retrieve=extend_schema(summary="Get a reservation"),
    create=extend_schema(
        summary="Create a reservation",
        description=(
            "Checks occupancy, generates a unique reservation code and sends a "
            "confirmation email to the passenger."
        ),
        request=ReservationCreateSerializer,
        responses={
            201: ReservationSerializer,
            400: OpenApiResponse(description="Invalid or missing fields"),
            409: OpenApiResponse(
                description="Flight fully booked, already departed, or the passenger "
                "already has an active reservation on this flight"
            ),
        },
    ),
    partial_update=extend_schema(
        summary="Update passenger details or cancel (status=false)",
        request=ReservationUpdateSerializer,
        responses={
            200: ReservationSerializer,
            400: OpenApiResponse(description="Invalid fields"),
            409: OpenApiResponse(
                description="Re-activating a cancelled reservation, or the new passenger "
                "details duplicate another active reservation"
            ),
        },
    ),
)
class ReservationViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    """
    HTTP layer only. Reservations are never deleted: they are cancelled with
    PATCH {"status": false}, so DELETE (and PUT) return 405.
    """

    queryset = Reservation.objects.all()
    serializer_class = ReservationSerializer
    http_method_names = ["get", "post", "patch", "head", "options"]

    def create(self, request):
        serializer = ReservationCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        reservation = services.create_reservation(**serializer.validated_data)
        return Response(ReservationSerializer(reservation).data, status=status.HTTP_201_CREATED)

    def partial_update(self, request, pk=None):
        reservation = self.get_object()
        serializer = ReservationUpdateSerializer(reservation, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        reservation = services.update_reservation(reservation, serializer.validated_data)
        return Response(ReservationSerializer(reservation).data)
