"""Request serializers for the route optimization endpoint."""

from rest_framework import serializers


class CoordinateSerializer(serializers.Serializer):
    latitude = serializers.FloatField(min_value=-90, max_value=90)
    longitude = serializers.FloatField(min_value=-180, max_value=180)


class OptimizeRouteRequestSerializer(serializers.Serializer):
    start = CoordinateSerializer()
    destination = CoordinateSerializer()
