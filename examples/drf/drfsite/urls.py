"""Root URLconf for the example DRF project."""

from django.urls import include, path

urlpatterns = [path("api/", include("api.urls"))]
