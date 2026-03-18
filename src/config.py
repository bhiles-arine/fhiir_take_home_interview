"""Configuration for FHIR server base URL and request options."""

import os
from typing import Optional

# Public FHIR R4 servers (no auth required for read)
# HAPI:          https://hapi.fhir.org/baseR4
# SMART Health IT: https://r4.smarthealthit.org
FHIR_BASE_URL: str = os.environ.get(
    "FHIR_BASE_URL", "https://hapi.fhir.org/baseR4"
).rstrip("/")

REQUEST_TIMEOUT_SECONDS: int = int(os.environ.get("FHIR_REQUEST_TIMEOUT", "30"))

# Max pages to follow when paginating through Bundle results (safety cap).
MAX_PAGES: int = int(os.environ.get("FHIR_MAX_PAGES", "10"))

# Default lookback windows
VITALS_LOOKBACK_DAYS: int = int(os.environ.get("FHIR_VITALS_LOOKBACK_DAYS", "30"))
ENCOUNTER_LOOKBACK_DAYS: int = int(os.environ.get("FHIR_ENCOUNTER_LOOKBACK_DAYS", "90"))

# Observation category filter.
OBSERVATION_CATEGORY: Optional[str] = os.environ.get("FHIR_OBSERVATION_CATEGORY") or None
