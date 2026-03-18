"""
Service layer – orchestrates FHIR fetching and summary assembly.

This module is the single public entry point consumed by ``main.py``
and any future HTTP API.  It delegates:
  - HTTP calls to ``FHIRClient``
  - Resource parsing to ``parsers``
  - Model construction to ``summary_models``
"""

from __future__ import annotations

import logging
from datetime import date, timedelta
from typing import Optional

from .config import ENCOUNTER_LOOKBACK_DAYS, FHIR_BASE_URL, OBSERVATION_CATEGORY, VITALS_LOOKBACK_DAYS
from .fhir_client import FHIRClient, FHIRClientError
from .parsers import (
    parse_condition,
    parse_encounter,
    parse_medication_request,
    parse_medication_statement,
    parse_observation,
    parse_patient,
)
from .summary_models import (
    Condition,
    Encounter,
    Medication,
    PatientSummary,
    Vital,
)

logger = logging.getLogger(__name__)


def get_patient_summary(
    patient_id: str,
    base_url: str = FHIR_BASE_URL,
    vitals_lookback_days: int = VITALS_LOOKBACK_DAYS,
    encounter_lookback_days: int = ENCOUNTER_LOOKBACK_DAYS,
    observation_category: Optional[str] = OBSERVATION_CATEGORY,
) -> PatientSummary:
    """
    Fetch a patient and all related clinical data, then return a structured summary.

    Parameters
    ----------
    patient_id:
        The FHIR logical ID of the patient (e.g. ``"12345"``).
    base_url:
        FHIR server base URL; defaults to ``config.FHIR_BASE_URL``.
    vitals_lookback_days:
        How many days back to fetch Observation resources.
    encounter_lookback_days:
        How many days back to fetch Encounter resources.
    observation_category:
        Optional FHIR observation category filter (e.g. ``"vital-signs"``).
        Pass ``None`` to fetch all observations regardless of category.
        Defaults to ``config.OBSERVATION_CATEGORY`` (``None`` for public/synthetic servers).

    Raises
    ------
    PatientNotFoundError
        If the server returns 404 for the patient.
    FHIRClientError
        For network or server errors during the patient fetch.
        Non-patient fetch errors are collected in ``PatientSummary.errors``
        and do not raise.
    """
    client = FHIRClient(base_url=base_url)
    errors: list[str] = []

    # ------------------------------------------------------------------
    # 1. Patient (mandatory – let exceptions propagate)
    # ------------------------------------------------------------------
    patient_resource = client.get_patient(patient_id)
    demographics = parse_patient(patient_resource)

    # ------------------------------------------------------------------
    # 2. Conditions
    # ------------------------------------------------------------------
    conditions: list[Condition] = []
    try:
        raw_conditions = client.search_conditions(patient_id)
        for r in raw_conditions:
            if r.get("resourceType") == "Condition":
                try:
                    conditions.append(parse_condition(r))
                except Exception as exc:
                    logger.warning("Skipping condition %s: %s", r.get("id"), exc)
                    errors.append(f"Condition parse error ({r.get('id')}): {exc}")
    except FHIRClientError as exc:
        logger.warning("Failed to fetch conditions: %s", exc)
        errors.append(f"Conditions unavailable: {exc}")

    # ------------------------------------------------------------------
    # 3. Medications  (MedicationRequest first, fall back to Statement)
    #
    # Fallback logic:
    #   - If MedicationRequest fetch succeeds but returns 0 results → try MedicationStatement
    #   - If MedicationRequest fetch fails (server error) → also try MedicationStatement
    #     so a partial result is still returned rather than nothing
    # ------------------------------------------------------------------
    medications: list[Medication] = []
    med_request_fetch_succeeded = False
    try:
        raw_med_requests = client.search_medication_requests(patient_id)
        med_request_fetch_succeeded = True
        for r in raw_med_requests:
            if r.get("resourceType") == "MedicationRequest":
                try:
                    medications.append(parse_medication_request(r))
                except Exception as exc:
                    logger.warning("Skipping MedRequest %s: %s", r.get("id"), exc)
                    errors.append(f"MedicationRequest parse error ({r.get('id')}): {exc}")
    except FHIRClientError as exc:
        logger.warning("Failed to fetch MedicationRequests: %s", exc)
        errors.append(f"MedicationRequests unavailable: {exc}")

    # Try MedicationStatement if:
    #   (a) MedicationRequest returned no results (server supports it but patient has none), OR
    #   (b) MedicationRequest fetch failed entirely (server may not support it)
    if not medications:
        try:
            raw_med_statements = client.search_medication_statements(patient_id)
            for r in raw_med_statements:
                if r.get("resourceType") == "MedicationStatement":
                    try:
                        medications.append(parse_medication_statement(r))
                    except Exception as exc:
                        logger.warning("Skipping MedStatement %s: %s", r.get("id"), exc)
                        errors.append(f"MedicationStatement parse error ({r.get('id')}): {exc}")
        except FHIRClientError as exc:
            logger.warning("Failed to fetch MedicationStatements: %s", exc)
            # Only record as error if MedicationRequest also failed
            if not med_request_fetch_succeeded:
                errors.append(f"MedicationStatements unavailable: {exc}")

    # ------------------------------------------------------------------
    # 4. Vitals (Observations)
    # ------------------------------------------------------------------
    vitals: list[Vital] = []
    vitals_since = (date.today() - timedelta(days=vitals_lookback_days)).isoformat()
    try:
        raw_obs = client.search_observations(patient_id, date_ge=vitals_since, category=observation_category)
        for r in raw_obs:
            if r.get("resourceType") == "Observation":
                try:
                    vitals.append(parse_observation(r))
                except Exception as exc:
                    logger.warning("Skipping observation %s: %s", r.get("id"), exc)
                    errors.append(f"Observation parse error ({r.get('id')}): {exc}")
    except FHIRClientError as exc:
        logger.warning("Failed to fetch observations: %s", exc)
        errors.append(f"Observations unavailable: {exc}")

    # ------------------------------------------------------------------
    # 5. Encounters
    # ------------------------------------------------------------------
    encounters: list[Encounter] = []
    encounters_since = (date.today() - timedelta(days=encounter_lookback_days)).isoformat()
    try:
        raw_encounters = client.search_encounters(patient_id, date_ge=encounters_since)
        for r in raw_encounters:
            if r.get("resourceType") == "Encounter":
                try:
                    encounters.append(parse_encounter(r))
                except Exception as exc:
                    logger.warning("Skipping encounter %s: %s", r.get("id"), exc)
                    errors.append(f"Encounter parse error ({r.get('id')}): {exc}")
    except FHIRClientError as exc:
        logger.warning("Failed to fetch encounters: %s", exc)
        errors.append(f"Encounters unavailable: {exc}")

    # ------------------------------------------------------------------
    # 6. Assemble summary
    # ------------------------------------------------------------------
    return PatientSummary(
        demographics=demographics,
        conditions=conditions,
        medications=medications,
        vitals=vitals,
        encounters=encounters,
        errors=errors,
    )