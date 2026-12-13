"""Routing API routes."""

from django.urls import path

from .views import OptimizeRouteView

app_name = "routing"

urlpatterns = [
    path("routes/optimize/", OptimizeRouteView.as_view(), name="optimize-route"),
]
