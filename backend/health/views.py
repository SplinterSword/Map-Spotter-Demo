"""Health-check endpoint."""

from rest_framework.decorators import api_view
from rest_framework.response import Response


@api_view(["GET"])
def health(request):
    """Report that the API process is running."""
    return Response({"status": "ok"})
