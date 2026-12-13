"""Routing exceptions with safe, client-facing messages."""


class RoutingError(Exception):
    """Base class for all routing failures."""


class InvalidCoordinateError(RoutingError, ValueError):
    """A coordinate is outside the valid latitude/longitude ranges."""


class RouteNotFoundError(RoutingError):
    """OSRM found no driving route between the requested coordinates."""


class ProviderError(RoutingError):
    """The routing provider returned an error response."""


class ProviderUnavailableError(ProviderError):
    """The routing provider could not be reached after one retry."""


class InvalidResponseError(ProviderError):
    """The routing provider returned a malformed payload."""
