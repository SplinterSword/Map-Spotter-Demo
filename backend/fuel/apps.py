"""Fuel station application."""

from django.apps import AppConfig


class FuelConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "fuel"

    def ready(self):
        from django.db.models.signals import post_migrate

        from .coordinates import sync_on_migrate

        post_migrate.connect(
            sync_on_migrate, sender=self, dispatch_uid="fuel.sync_coordinates_on_migrate"
        )
