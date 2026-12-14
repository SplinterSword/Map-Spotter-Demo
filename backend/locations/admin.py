"""Admin registration for cached geocoding results."""

from django.contrib import admin

from .models import GeocodedAddress


@admin.register(GeocodedAddress)
class GeocodedAddressAdmin(admin.ModelAdmin):
    list_display = ("query", "formatted", "latitude", "longitude", "last_used_at")
    search_fields = ("query", "formatted")
