"""Persistent fuel-station records imported from the supplied CSV."""

from django.db import models


class FuelStation(models.Model):
    class GeocodingStatus(models.TextChoices):
        PENDING = "pending", "Pending"
        SUCCESS = "success", "Success"
        FAILED = "failed", "Failed"
        NEEDS_REVIEW = "needs_review", "Needs review"

    source_station_id = models.CharField(max_length=32, unique=True)
    name = models.CharField(max_length=255)
    address = models.CharField(max_length=255)
    city = models.CharField(max_length=120)
    state = models.CharField(max_length=2)
    rack_id = models.CharField(max_length=32)
    retail_price = models.DecimalField(max_digits=12, decimal_places=8)

    latitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    geocoding_status = models.CharField(
        max_length=20,
        choices=GeocodingStatus.choices,
        default=GeocodingStatus.PENDING,
    )
    geocoding_provider = models.CharField(max_length=64, null=True, blank=True)
    geocoding_match_type = models.CharField(max_length=64, null=True, blank=True)
    geocoded_at = models.DateTimeField(null=True, blank=True)
    opencage_attempted_at = models.DateTimeField(null=True, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        indexes = [models.Index(fields=["state", "city"], name="fuel_station_state_city_idx")]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(retail_price__gt=0),
                name="fuel_station_positive_price",
            ),
            models.CheckConstraint(
                condition=(
                    (models.Q(latitude__gte=-90) & models.Q(latitude__lte=90))
                    | models.Q(latitude__isnull=True)
                ),
                name="fuel_station_valid_latitude",
            ),
            models.CheckConstraint(
                condition=(
                    (models.Q(longitude__gte=-180) & models.Q(longitude__lte=180))
                    | models.Q(longitude__isnull=True)
                ),
                name="fuel_station_valid_longitude",
            ),
        ]

    def __str__(self):
        return f"{self.name} ({self.source_station_id})"


class GeocodingCheckpoint(models.Model):
    """Singleton progress record for resumable OpenCage enrichment."""

    strategy = models.CharField(max_length=64, default="name_city_state")
    last_station_pk = models.PositiveBigIntegerField(default=0)
    requests_today = models.PositiveIntegerField(default=0)
    quota_reset_at = models.DateTimeField(null=True, blank=True)
    precise_count = models.PositiveIntegerField(default=0)
    approx_count = models.PositiveIntegerField(default=0)
    failed_count = models.PositiveIntegerField(default=0)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "geocoding checkpoint"
        verbose_name_plural = "geocoding checkpoints"

    def __str__(self):
        return f"Geocoding checkpoint (last station pk={self.last_station_pk})"
