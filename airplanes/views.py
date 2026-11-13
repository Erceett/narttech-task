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
    list=extend_schema(summary="List airplanes"),
    retrieve=extend_schema(summary="Get an airplane"),
    create=extend_schema(
        summary="Add an airplane",
        request=AirplaneWriteSerializer,
        responses={
            201: AirplaneSerializer,
            400: OpenApiResponse(description="Invalid or missing fields"),
            409: OpenApiResponse(description="Tail number already exists"),
        },
    ),
    partial_update=extend_schema(
        summary="Partially update an airplane",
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
        responses={
            204: None,
            409: OpenApiResponse(description="Airplane has flights; deactivate it instead"),
        },
    ),
)
class AirplaneViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    """
    HTTP layer only: validates input with the write serializer, delegates the
    work to airplanes.services and renders the result. PUT is not offered.
    """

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
        responses=FlightListSerializer(many=True),
    )
    @action(detail=True, methods=["get"], serializer_class=FlightListSerializer)
    def flights(self, request, pk=None):
        airplane = self.get_object()
        return list_response(self, airplane.flights.all(), FlightListSerializer)
