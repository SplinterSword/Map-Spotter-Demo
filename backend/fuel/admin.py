"""Admin registration for fuel stations."""

from django.contrib import admin

from .models import FuelStation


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
