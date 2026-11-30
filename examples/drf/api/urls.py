"""DRF routes for the leaky and the correct note viewsets."""

from rest_framework.routers import SimpleRouter

from .views import LeakyNoteViewSet, OwnNoteViewSet

router = SimpleRouter()
router.register("notes-leaky", LeakyNoteViewSet, basename="notes-leaky")
router.register("notes-correct", OwnNoteViewSet, basename="notes-correct")

urlpatterns = router.urls
