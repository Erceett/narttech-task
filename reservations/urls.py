from rest_framework.routers import SimpleRouter

from reservations.views import ReservationViewSet

# SimpleRouter (not DefaultRouter): each app registers its own routes and
# DefaultRouter would add a competing API root view for every app.
router = SimpleRouter()
router.register("reservations", ReservationViewSet, basename="reservations")

urlpatterns = router.urls
