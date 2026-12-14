"""Request serializers for the route optimization endpoint."""

from rest_framework import serializers


class LocationInputSerializer(serializers.Serializer):
    """One journey endpoint: either an address or a coordinate pair."""

    address = serializers.CharField(required=False, max_length=200, trim_whitespace=True)
    country = serializers.CharField(required=False, allow_blank=True)
    latitude = serializers.FloatField(required=False, min_value=-90, max_value=90)
    longitude = serializers.FloatField(required=False, min_value=-180, max_value=180)

    def validate(self, attrs):
        has_address = bool(attrs.get("address"))
        has_latitude = "latitude" in attrs
        has_longitude = "longitude" in attrs
        if has_address and (has_latitude or has_longitude):
            raise serializers.ValidationError(
                "Provide either an address or latitude and longitude, not both."
            )
        if has_latitude != has_longitude:
            raise serializers.ValidationError("Latitude and longitude must both be provided.")
        if not has_address and not has_latitude:
            raise serializers.ValidationError("Provide an address or latitude and longitude.")
        return attrs


class OptimizeRouteRequestSerializer(serializers.Serializer):
    start = LocationInputSerializer()
    destination = LocationInputSerializer()
