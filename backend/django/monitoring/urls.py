from django.urls import path
from rest_framework.routers import DefaultRouter

from .internal import finalize_session
from .views import SessionViewSet

router = DefaultRouter()
router.register("sessions", SessionViewSet, basename="session")

# One signed server-to-server callback, alongside the browser-facing router.
urlpatterns = [
    path(
        "internal/sessions/<uuid:session_id>/finalize/",
        finalize_session,
        name="internal-session-finalize",
    ),
    *router.urls,
]
