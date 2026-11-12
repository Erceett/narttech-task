from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import (
    OpenApiParameter,
    OpenApiResponse,
    extend_schema,
    extend_schema_view,
)
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response

from flights import services
from flights.filters import FlightFilter
from flights.models import Flight
from flights.serializers import (
    FlightDetailSerializer,
    FlightListSerializer,
    FlightWriteSerializer,
)
from reservations.filters import ReservationStatusFilter
from reservations.serializers import ReservationSerializer

CONFLICT_DESCRIPTION = (
    "Flight number taken, schedule conflict (< 1 hour between flights of the same airplane), "
    "inactive airplane, airplane too small for current bookings, or flight already departed"
)


@extend_schema_view(
    list=extend_schema(summary="List flights (filterable)"),
    retrieve=extend_schema(summary="Get a flight (with airplane summary)"),
    create=extend_schema(
        summary="Add a flight",
        request=FlightWriteSerializer,
        responses={
            201: FlightDetailSerializer,
            400: OpenApiResponse(description="Invalid or missing fields, departure in the past"),
            409: OpenApiResponse(description=CONFLICT_DESCRIPTION),
        },
    ),
    partial_update=extend_schema(
        summary="Partially update a flight",
        request=FlightWriteSerializer,
        responses={
            200: FlightDetailSerializer,
            400: OpenApiResponse(description="Invalid fields, departure moved to the past"),
            409: OpenApiResponse(description=CONFLICT_DESCRIPTION),
        },
    ),
    destroy=extend_schema(
        summary="Delete a flight",
        responses={
            204: None,
            409: OpenApiResponse(
                description="Flight has active reservations or has already departed"
            ),
        },
    ),
)
class FlightViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    """
    HTTP layer only: validates input with the write serializer, delegates the
    work to flights.services and renders the result. PUT is not offered.
    """

    queryset = Flight.objects.all()
    filterset_class = FlightFilter
    http_method_names = ["get", "post", "patch", "delete", "head", "options"]

    def get_queryset(self):
        queryset = super().get_queryset()
        if self.action == "retrieve":
            # The detail view embeds the airplane: fetch it in the same query.
            queryset = queryset.select_related("airplane")
        return queryset

    def get_serializer_class(self):
        if self.action == "retrieve":
            return FlightDetailSerializer
        return FlightListSerializer

    def create(self, request):
        serializer = FlightWriteSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        flight = services.create_flight(**serializer.validated_data)
        return Response(FlightDetailSerializer(flight).data, status=status.HTTP_201_CREATED)

    def partial_update(self, request, pk=None):
        flight = self.get_object()
        serializer = FlightWriteSerializer(flight, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        flight = services.update_flight(flight, serializer.validated_data)
        return Response(FlightDetailSerializer(flight).data)

    def destroy(self, request, pk=None):
        services.delete_flight(self.get_object())
        return Response(status=status.HTTP_204_NO_CONTENT)

    @extend_schema(
        summary="List reservations of a flight",
        parameters=[
            OpenApiParameter(
                "status",
                OpenApiTypes.BOOL,
                description="true = active only, false = cancelled only. Omit for all.",
            )
        ],
        responses=ReservationSerializer,
    )
    @action(
        detail=True,
        methods=["get"],
        serializer_class=ReservationSerializer,
        filterset_class=None,
    )
    def reservations(self, request, pk=None):
        flight = self.get_object()
        status_filter = ReservationStatusFilter(
            request.query_params, queryset=flight.reservations.all()
        )
        if not status_filter.is_valid():
            raise ValidationError(status_filter.errors)
        page = self.paginate_queryset(status_filter.qs)
        return self.get_paginated_response(ReservationSerializer(page, many=True).data)
