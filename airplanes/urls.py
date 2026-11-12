from rest_framework.routers import SimpleRouter

from airplanes.views import AirplaneViewSet

# SimpleRouter (not DefaultRouter): each app registers its own routes and
# DefaultRouter would add a competing API root view for every app.
router = SimpleRouter()
router.register("airplanes", AirplaneViewSet, basename="airplanes")

urlpatterns = router.urls
