"""
Low-level FHIR R4 HTTP client.

Responsibilities
----------------
- Construct request URLs with query parameters.
- Follow Bundle pagination (``link[rel=next]``) up to ``MAX_PAGES``.
- Surface HTTP / server errors as typed exceptions.
- Return raw ``dict`` / ``list[dict]`` payloads; no domain logic here.
"""

from __future__ import annotations

import logging
from typing import Any, Generator, Optional

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from .config import FHIR_BASE_URL, MAX_PAGES, REQUEST_TIMEOUT_SECONDS

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Exceptions
# ---------------------------------------------------------------------------


class FHIRClientError(Exception):
    """Base class for FHIR client errors."""


class PatientNotFoundError(FHIRClientError):
    """Raised when the FHIR server returns 404 for a patient."""

    def __init__(self, patient_id: str) -> None:
        self.patient_id = patient_id
        super().__init__(f"Patient '{patient_id}' not found on the FHIR server.")


class FHIRServerError(FHIRClientError):
    """Raised for unexpected HTTP error responses (5xx, unexpected 4xx)."""

    def __init__(self, status_code: int, url: str, body: str = "") -> None:
        self.status_code = status_code
        self.url = url
        super().__init__(
            f"FHIR server returned HTTP {status_code} for {url}. Body: {body[:200]}"
        )


# ---------------------------------------------------------------------------
# Session factory (with retry)
# ---------------------------------------------------------------------------


def _build_session() -> requests.Session:
    session = requests.Session()
    retry = Retry(
        total=3,
        backoff_factor=0.5,
        status_forcelist=[429, 500, 502, 503, 504],
        allowed_methods=["GET"],
    )
    adapter = HTTPAdapter(max_retries=retry)
    session.mount("https://", adapter)
    session.mount("http://", adapter)
    session.headers.update(
        {
            "Accept": "application/fhir+json",
            "Content-Type": "application/fhir+json",
        }
    )
    return session


# ---------------------------------------------------------------------------
# Client
# ---------------------------------------------------------------------------


class FHIRClient:
    """
    Thin wrapper around the FHIR REST API.

    All methods return plain Python dicts / lists (parsed JSON).
    Business / domain logic lives in the service layer.
    """

    def __init__(
        self,
        base_url: str = FHIR_BASE_URL,
        timeout: int = REQUEST_TIMEOUT_SECONDS,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self._session = _build_session()

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _get(self, url: str, params: dict[str, Any] | None = None) -> dict:
        """Execute a GET request and return parsed JSON."""
        try:
            response = self._session.get(url, params=params, timeout=self.timeout)
        except requests.ConnectionError as exc:
            raise FHIRClientError(f"Connection error reaching {url}: {exc}") from exc
        except requests.Timeout as exc:
            raise FHIRClientError(f"Request to {url} timed out after {self.timeout}s") from exc

        if response.status_code == 404:
            raise FHIRServerError(404, url, response.text)
        if not response.ok:
            raise FHIRServerError(response.status_code, url, response.text)

        try:
            return response.json()
        except ValueError as exc:
            raise FHIRClientError(f"Non-JSON response from {url}") from exc

    def _paginate_bundle(
        self, url: str, params: dict[str, Any] | None = None
    ) -> Generator[dict, None, None]:
        """
        Yield each resource entry from a Bundle, following 'next' links.

        Stops after MAX_PAGES pages to avoid runaway fetches.
        """
        pages_fetched = 0
        next_url: Optional[str] = url
        next_params: Optional[dict] = params

        while next_url and pages_fetched < MAX_PAGES:
            bundle = self._get(next_url, params=next_params)
            pages_fetched += 1
            next_params = None  # params encoded in subsequent link URLs

            resource_type = bundle.get("resourceType")
            if resource_type != "Bundle":
                # Defensive: server returned a single resource, not a bundle
                yield bundle
                break

            for entry in bundle.get("entry", []):
                resource = entry.get("resource")
                if resource:
                    yield resource

            # Locate the 'next' link (if any)
            next_url = None
            for link in bundle.get("link", []):
                if link.get("relation") == "next":
                    next_url = link.get("url")
                    break

        if next_url and pages_fetched >= MAX_PAGES:
            logger.warning(
                "Pagination cap (%d pages) reached; some results may be omitted.", MAX_PAGES
            )

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def get_patient(self, patient_id: str) -> dict:
        """
        Fetch a single Patient resource by ID.
 
        Raises
        ------
        PatientNotFoundError  – if the server returns 404.
        FHIRServerError       – for other HTTP errors.
        """
        url = f"{self.base_url}/Patient/{patient_id}"
        logger.debug("GET %s", url)
        try:
            resource = self._get(url)
        except FHIRServerError as exc:
            if exc.status_code == 404:
                raise PatientNotFoundError(patient_id) from exc
            raise
        return resource

    def search_conditions(self, patient_id: str) -> list[dict]:
        """Return active Condition resources for the given patient."""
        url = f"{self.base_url}/Condition"
        params = {
            "patient": patient_id,
            "clinical-status": "active",
            "_count": 100,
        }
        return list(self._paginate_bundle(url, params))

    def search_medication_requests(self, patient_id: str) -> list[dict]:
        """Return active MedicationRequest resources."""
        url = f"{self.base_url}/MedicationRequest"
        params = {
            "patient": patient_id,
            "status": "active",
            "_count": 100,
        }
        return list(self._paginate_bundle(url, params))

    def search_medication_statements(self, patient_id: str) -> list[dict]:
        """Return active MedicationStatement resources (fallback)."""
        url = f"{self.base_url}/MedicationStatement"
        params = {
            "patient": patient_id,
            "status": "active",
            "_count": 100,
        }
        return list(self._paginate_bundle(url, params))

    def search_observations(
        self, patient_id: str, date_ge: str, category: Optional[str] = None
    ) -> list[dict]:
        """
        Return Observation resources from ``date_ge`` onward.

        Parameters
        ----------
        date_ge:
            ISO-8601 date string, e.g. ``"2024-02-01"``.
        category:
            Optional FHIR observation category code (e.g. ``"vital-signs"``).
            Defaults to ``None`` (no category filter) because many public /
            synthetic FHIR servers store observations without category tags,
            which would cause an empty result when filtering is applied.
            Set to ``"vital-signs"`` explicitly if your server tags data correctly.
        """
        url = f"{self.base_url}/Observation"
        params: dict[str, Any] = {
            "patient": patient_id,
            "date": f"ge{date_ge}",
            "_count": 200,
        }
        if category:
            params["category"] = category
        return list(self._paginate_bundle(url, params))

    def search_encounters(self, patient_id: str, date_ge: str) -> list[dict]:
        """Return Encounter resources from ``date_ge`` onward."""
        url = f"{self.base_url}/Encounter"
        params: dict[str, Any] = {
            "patient": patient_id,
            "date": f"ge{date_ge}",
            "_count": 100,
        }
        return list(self._paginate_bundle(url, params))