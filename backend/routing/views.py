"""API views for route optimization."""

from fuel.geospatial import InvalidRouteGeometryError
from locations.providers.opencage import (
    AmbiguousLocation,
    GeocodingUnavailableError,
    LocationNotFoundError,
    LocationOutsideUS,
)
from locations.services import resolve_location
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from routing.exceptions import (
    ProviderError,
    ProviderUnavailableError,
    RouteNotFoundError,
)
from routing.providers.osrm import Coordinate
from routing.serializers import OptimizeRouteRequestSerializer
from routing.services import (
    FuelDataUnavailableError,
    NoFeasibleFuelPlanError,
    optimize_route,
)


def _error(code: str, message: str, status: int, **extra) -> Response:
    return Response({"code": code, "message": message, **extra}, status=status)


class OptimizeRouteView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]

    def post(self, request):
        serializer = OptimizeRouteRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            start = resolve_location(serializer.validated_data["start"])
            destination = resolve_location(serializer.validated_data["destination"])
        except LocationNotFoundError as exc:
            return _error("location_not_found", str(exc), 400)
        except LocationOutsideUS as exc:
            return _error("location_outside_us", str(exc), 400)
        except AmbiguousLocation as exc:
            return _error("ambiguous_location", str(exc), 400)
        except GeocodingUnavailableError:
            return _error(
                "geocoding_unavailable",
                "The geocoding service is currently unavailable.",
                502,
            )

        try:
            payload = optimize_route(
                Coordinate(latitude=start.latitude, longitude=start.longitude),
                Coordinate(latitude=destination.latitude, longitude=destination.longitude),
            )
        except FuelDataUnavailableError:
            return _error(
                "fuel_data_unavailable",
                "No geocoded fuel stations are available.",
                503,
            )
        except NoFeasibleFuelPlanError as exc:
            return _error(
                "no_feasible_fuel_plan",
                "No feasible refueling sequence exists within the "
                "vehicle range using the available stations.",
                422,
                route_distance_miles=round(exc.route_distance_miles, 4),
            )
        except RouteNotFoundError:
            return _error(
                "route_not_found",
                "No driving route exists between the requested locations.",
                404,
            )
        except ProviderUnavailableError:
            return _error(
                "routing_unavailable",
                "The routing service is currently unavailable.",
                502,
            )
        except InvalidRouteGeometryError:
            return _error(
                "routing_provider_error",
                "The routing service returned an invalid route.",
                502,
            )
        except ProviderError:
            return _error(
                "routing_provider_error",
                "The routing service returned an error.",
                502,
            )
        payload["locations"] = {
            "start": {
                "source": start.source,
                "query": start.query,
                "formatted": start.formatted,
                "cached": start.cached,
                "latitude": start.latitude,
                "longitude": start.longitude,
            },
            "destination": {
                "source": destination.source,
                "query": destination.query,
                "formatted": destination.formatted,
                "cached": destination.cached,
                "latitude": destination.latitude,
                "longitude": destination.longitude,
            },
        }
        return Response(payload)
