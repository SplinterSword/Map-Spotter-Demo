"""Admin registration for fuel stations."""

from django.contrib import admin

from .models import FuelStation, GeocodingCheckpoint


@admin.register(FuelStation)
class FuelStationAdmin(admin.ModelAdmin):
    list_display = (
        "source_station_id",
        "name",
        "city",
        "state",
        "retail_price",
        "geocoding_status",
    )
    list_filter = ("state", "geocoding_status")
    search_fields = ("source_station_id", "name", "city", "address")


@admin.register(GeocodingCheckpoint)
class GeocodingCheckpointAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "last_station_pk",
        "requests_today",
        "quota_reset_at",
        "precise_count",
        "approx_count",
        "failed_count",
    )
