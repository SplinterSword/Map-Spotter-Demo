"""Cached geocoding results for user-supplied addresses."""

from django.db import models


class GeocodedAddress(models.Model):
    query = models.CharField(max_length=200, unique=True)
    formatted = models.CharField(max_length=300)
    latitude = models.DecimalField(max_digits=9, decimal_places=6)
    longitude = models.DecimalField(max_digits=9, decimal_places=6)
    provider = models.CharField(max_length=64)
    match_type = models.CharField(max_length=64, null=True, blank=True)
    confidence = models.PositiveIntegerField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    last_used_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["query"]

    def __str__(self):
        return f"{self.query} -> ({self.latitude}, {self.longitude})"
