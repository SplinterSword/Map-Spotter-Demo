"""Clear all city-centroid coordinates.

The centroid geocoding method has been removed: OpenCage is the only
coordinate source, and failed lookups carry no coordinates. Stations whose
coordinates came from the centroid provider return to the pending state.
This data loss is intentional and irreversible.
"""

from django.db import migrations


def clear_centroid_coordinates(apps, schema_editor):
    FuelStation = apps.get_model("fuel", "FuelStation")
    FuelStation.objects.filter(geocoding_provider="geonames_cities500").update(
        latitude=None,
        longitude=None,
        geocoding_status="pending",
        geocoding_provider=None,
        geocoding_match_type=None,
        geocoded_at=None,
    )


class Migration(migrations.Migration):
    dependencies = [
        ("fuel", "0002_geocodingcheckpoint_and_more"),
    ]

    operations = [
        migrations.RunPython(clear_centroid_coordinates, migrations.RunPython.noop),
    ]
