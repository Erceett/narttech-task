from drf_spectacular.utils import OpenApiResponse, extend_schema, extend_schema_view
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from airplanes import services
from airplanes.models import Airplane
from airplanes.serializers import AirplaneSerializer, AirplaneWriteSerializer
from core.pagination import list_response
from flights.serializers import FlightListSerializer


@extend_schema_view(
    list=extend_schema(
        summary="List airplanes",
        description=(
            "Returns all airplanes as a JSON array. Add `?page=` and/or `?page_size=` for a "
            "paginated response."
        ),
    ),
    retrieve=extend_schema(summary="Get an airplane", description="Returns one airplane by id."),
    create=extend_schema(
        summary="Add an airplane",
        description=(
            "Adds an airplane. `tail_number` is unique and upper-cased (format like `TC-NRT`); "
            "`capacity` 1-1000; `production_year` 1950 to the current year; `status` is optional "
            "(default `true` = active)."
        ),
        request=AirplaneWriteSerializer,
        responses={
            201: AirplaneSerializer,
            400: OpenApiResponse(description="Invalid or missing fields"),
            409: OpenApiResponse(description="Tail number already exists"),
        },
    ),
    partial_update=extend_schema(
        summary="Partially update an airplane",
        description=(
            "Updates only the fields sent. A capacity change applies to upcoming flights; it is "
            "rejected if an upcoming flight already has more active reservations. An airplane "
            "with upcoming flights cannot be deactivated."
        ),
        request=AirplaneWriteSerializer,
        responses={
            200: AirplaneSerializer,
            400: OpenApiResponse(description="Invalid fields"),
            409: OpenApiResponse(
                description="Tail number taken, capacity below bookings of upcoming flights, "
                "or deactivating an airplane that has upcoming flights"
            ),
        },
    ),
    destroy=extend_schema(
        summary="Delete an airplane",
        description=(
            "Deletes an airplane that has no flights. An airplane with flights cannot be deleted; "
            "deactivate it with `status: false` instead."
        ),
        responses={
            204: None,
            409: OpenApiResponse(description="Airplane has flights; deactivate it instead"),
        },
    ),
)
class AirplaneViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    # HTTP layer only: validates input with the write serializer, delegates the
    # work to airplanes.services and renders the result. PUT is not offered.

    queryset = Airplane.objects.all()
    serializer_class = AirplaneSerializer
    http_method_names = ["get", "post", "patch", "delete", "head", "options"]

    def create(self, request):
        serializer = AirplaneWriteSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        airplane = services.create_airplane(**serializer.validated_data)
        return Response(AirplaneSerializer(airplane).data, status=status.HTTP_201_CREATED)

    def partial_update(self, request, pk=None):
        airplane = self.get_object()
        serializer = AirplaneWriteSerializer(airplane, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        airplane = services.update_airplane(airplane, serializer.validated_data)
        return Response(AirplaneSerializer(airplane).data)

    def destroy(self, request, pk=None):
        services.delete_airplane(self.get_object())
        return Response(status=status.HTTP_204_NO_CONTENT)

    @extend_schema(
        summary="List flights assigned to an airplane",
        description=(
            "Returns every flight assigned to the airplane. Supports `?page=` / `?page_size=`."
        ),
        responses=FlightListSerializer(many=True),
    )
    @action(detail=True, methods=["get"], serializer_class=FlightListSerializer)
    def flights(self, request, pk=None):
        airplane = self.get_object()
        return list_response(self, airplane.flights.all(), FlightListSerializer)
