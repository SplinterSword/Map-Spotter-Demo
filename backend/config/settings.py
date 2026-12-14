"""Django settings for the fuel route optimizer."""

import os
from pathlib import Path

from dotenv import load_dotenv

# backend/ is the Django root; the repository root holds uv and data files.
BASE_DIR = Path(__file__).resolve().parent.parent
PROJECT_ROOT = BASE_DIR.parent

load_dotenv(PROJECT_ROOT / ".env")

SECRET_KEY = os.environ.get("SECRET_KEY", "replace-me-for-local-development")
DEBUG = os.environ.get("DEBUG", "True").lower() in {"1", "true", "yes", "on"}
ALLOWED_HOSTS = [
    host.strip()
    for host in os.environ.get("ALLOWED_HOSTS", "localhost,127.0.0.1").split(",")
    if host.strip()
]

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "rest_framework",
    "health",
    "fuel",
    "routing",
    "locations",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": BASE_DIR / "db.sqlite3",
    }
}

LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"

FUEL_CSV_PATH = PROJECT_ROOT / "fuel-prices-for-be-assessment.csv"
STATION_COORDINATES_PATH = PROJECT_ROOT / "data" / "station_coordinates.json"

ROUTE_CORRIDOR_METERS = int(os.environ.get("ROUTE_CORRIDOR_METERS", "10000"))

OSRM_BASE_URL = os.environ.get("OSRM_BASE_URL", "https://router.project-osrm.org")
OSRM_TIMEOUT_SECONDS = float(os.environ.get("OSRM_TIMEOUT_SECONDS", "10"))

# OpenCage is used only by the offline enrichment command, never per request.
OPENCAGE_API_KEY = os.environ.get("OPENCAGE_API_KEY", "")
OPENCAGE_RATE_LIMIT_PER_SECOND = float(os.environ.get("OPENCAGE_RATE_LIMIT_PER_SECOND", "1"))
OPENCAGE_DAILY_LIMIT = int(os.environ.get("OPENCAGE_DAILY_LIMIT", "2500"))
OPENCAGE_SAFETY_MARGIN = int(os.environ.get("OPENCAGE_SAFETY_MARGIN", "25"))

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
