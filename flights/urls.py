from rest_framework.routers import SimpleRouter

from flights.views import FlightViewSet

# SimpleRouter (not DefaultRouter): each app registers its own routes and
# DefaultRouter would add a competing API root view for every app.
router = SimpleRouter()
router.register("flights", FlightViewSet, basename="flights")

urlpatterns = router.urls
