"""
Integration tests – hit the real public FHIR server.

These tests make live HTTP requests and are skipped automatically when:
  - The FHIR server is unreachable, OR
  - The env var FHIR_INTEGRATION=0 is set (e.g. in CI without network)

Run explicitly:
    pytest tests/test_integration.py -v
    pytest tests/test_integration.py -v -s

Or include in the full suite (they will self-skip if offline):
    pytest -v
"""

from __future__ import annotations

import os

import pytest
import requests

from src.fhir_client import FHIRClient, PatientNotFoundError
from src.summary_service import get_patient_summary

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

FHIR_BASE_URL = os.environ.get("FHIR_BASE_URL", "https://hapi.fhir.org/baseR4")

# Known synthetic patient on HAPI public server.
# If this ID stops working, browse:
#   https://hapi.fhir.org/baseR4/Patient?_count=5
KNOWN_PATIENT_ID = "123836453"
NONEXISTENT_PATIENT_ID = "patient-id-that-does-not-exist-xyz-999"


# ---------------------------------------------------------------------------
# Skip logic
# ---------------------------------------------------------------------------

def _server_reachable() -> bool:
    """Return True if the FHIR server responds within 5 seconds."""
    if os.environ.get("FHIR_INTEGRATION", "1") == "0":
        return False
    try:
        resp = requests.get(f"{FHIR_BASE_URL}/metadata", timeout=5)
        return resp.status_code == 200
    except Exception:
        return False


requires_fhir = pytest.mark.skipif(
    not _server_reachable(),
    reason=f"FHIR server {FHIR_BASE_URL} not reachable (set FHIR_INTEGRATION=0 to suppress)",
)


# ---------------------------------------------------------------------------
# Client-layer smoke tests
# ---------------------------------------------------------------------------


@requires_fhir
class TestFHIRClientIntegration:
    """Low-level client smoke tests against the real server."""

    def test_get_known_patient_returns_resource(self):
        client = FHIRClient(base_url=FHIR_BASE_URL)
        resource = client.get_patient(KNOWN_PATIENT_ID)
        assert resource["resourceType"] == "Patient"
        assert resource["id"] == KNOWN_PATIENT_ID

    def test_get_nonexistent_patient_raises_with_clean_id(self):
        """Error must contain the patient ID, not the full URL."""
        client = FHIRClient(base_url=FHIR_BASE_URL)
        with pytest.raises(PatientNotFoundError) as exc_info:
            client.get_patient(NONEXISTENT_PATIENT_ID)
        error_msg = str(exc_info.value)
        assert NONEXISTENT_PATIENT_ID in error_msg
        assert "https://" not in error_msg, f"URL leaked into error: {error_msg}"

    def test_search_conditions_returns_condition_resources(self):
        client = FHIRClient(base_url=FHIR_BASE_URL)
        results = client.search_conditions(KNOWN_PATIENT_ID)
        assert isinstance(results, list)
        for r in results:
            assert r.get("resourceType") == "Condition"

    def test_search_observations_returns_observation_resources(self):
        client = FHIRClient(base_url=FHIR_BASE_URL)
        results = client.search_observations(KNOWN_PATIENT_ID, date_ge="2000-01-01")
        assert isinstance(results, list)
        for r in results:
            assert r.get("resourceType") == "Observation"

    def test_search_encounters_returns_encounter_resources(self):
        client = FHIRClient(base_url=FHIR_BASE_URL)
        results = client.search_encounters(KNOWN_PATIENT_ID, date_ge="2000-01-01")
        assert isinstance(results, list)
        for r in results:
            assert r.get("resourceType") == "Encounter"

    def test_search_medication_requests_returns_list(self):
        client = FHIRClient(base_url=FHIR_BASE_URL)
        results = client.search_medication_requests(KNOWN_PATIENT_ID)
        assert isinstance(results, list)
        for r in results:
            assert r.get("resourceType") == "MedicationRequest"

    def test_search_medication_statements_returns_list(self):
        client = FHIRClient(base_url=FHIR_BASE_URL)
        results = client.search_medication_statements(KNOWN_PATIENT_ID)
        assert isinstance(results, list)
        for r in results:
            assert r.get("resourceType") == "MedicationStatement"


# ---------------------------------------------------------------------------
# Service-layer end-to-end tests
# ---------------------------------------------------------------------------


@requires_fhir
class TestSummaryServiceIntegration:
    """End-to-end summary assembly against the real server."""

    def test_full_summary_shape(self):
        """Summary has correct patient ID and all sections are lists."""
        summary = get_patient_summary(
            patient_id=KNOWN_PATIENT_ID,
            base_url=FHIR_BASE_URL,
            vitals_lookback_days=3650,
            encounter_lookback_days=3650,
        )
        assert summary.demographics.patient_id == KNOWN_PATIENT_ID
        assert isinstance(summary.conditions, list)
        assert isinstance(summary.medications, list)
        assert isinstance(summary.vitals, list)
        assert isinstance(summary.encounters, list)
        # Non-fatal errors are allowed on public servers — log but don't fail
        if summary.errors:
            print(f"Non-fatal fetch errors: {summary.errors}")

    def test_demographics_fields(self):
        summary = get_patient_summary(
            KNOWN_PATIENT_ID,
            base_url=FHIR_BASE_URL,
            vitals_lookback_days=1,
            encounter_lookback_days=1,
        )
        demo = summary.demographics
        assert demo.patient_id == KNOWN_PATIENT_ID
        assert demo.name is not None, "Expected name for this patient"
        assert demo.birth_date is not None
        assert demo.gender is not None
        assert isinstance(demo.identifiers, list)

    def test_conditions_structure(self):
        """
        Conditions from parser.py:
          - code: CodeInfo (system, code, display)
          - clinical_status: str (e.g. "active")
          - verification_status: str
          - onset_date: str — may be a date, age string like "14 years", or None
          - severity: CodeInfo or None
          - category: list[CodeInfo]
          - note: str or None
        """
        summary = get_patient_summary(
            KNOWN_PATIENT_ID,
            base_url=FHIR_BASE_URL,
            vitals_lookback_days=1,
            encounter_lookback_days=1,
        )
        assert len(summary.conditions) > 0, "Expected at least one condition for this patient"

        for cond in summary.conditions:
            # code
            if cond.code is not None:
                assert isinstance(cond.code.system, (str, type(None)))
                assert isinstance(cond.code.code, (str, type(None)))
                assert isinstance(cond.code.display, (str, type(None)))
            # statuses
            assert cond.clinical_status is not None
            if cond.verification_status is not None:
                assert isinstance(cond.verification_status, str)
            # onset — can be ISO date, age string ("14 years"), or None
            if cond.onset_date is not None:
                assert isinstance(cond.onset_date, str)
                assert len(cond.onset_date) > 0
            # severity
            if cond.severity is not None:
                assert isinstance(cond.severity.display, (str, type(None)))
            # category
            assert isinstance(cond.category, list)
            # note
            if cond.note is not None:
                assert isinstance(cond.note, str)

    def test_medications_structure(self):
        """
        Medications from parser.py:
          - resource_type: "MedicationRequest" or "MedicationStatement"
          - medication_code: CodeInfo with system/code/display
          - status: str
          - authored_on: str or None
          - dosage: list[Dosage] where Dosage has text, timing, route, dose
          - reason: list[CodeInfo]
          - note: str or None
        """
        summary = get_patient_summary(
            KNOWN_PATIENT_ID,
            base_url=FHIR_BASE_URL,
            vitals_lookback_days=1,
            encounter_lookback_days=1,
        )
        assert len(summary.medications) > 0, "Expected at least one medication for this patient"

        for med in summary.medications:
            assert med.resource_type in ("MedicationRequest", "MedicationStatement")
            assert med.status is not None

            # medication_code
            if med.medication_code is not None:
                assert isinstance(med.medication_code.display, (str, type(None)))
                assert isinstance(med.medication_code.system, (str, type(None)))
                assert isinstance(med.medication_code.code, (str, type(None)))

            # dosage — Dosage has text, timing, route, dose per parser.py
            assert isinstance(med.dosage, list)
            for d in med.dosage:
                assert isinstance(d.text, (str, type(None)))
                # timing and dose are present in the model (parser builds them)
                assert hasattr(d, "timing")
                assert hasattr(d, "route")
                assert hasattr(d, "dose")
                if d.timing is not None:
                    assert isinstance(d.timing, str)
                if d.dose is not None:
                    assert isinstance(d.dose, str)

            # reason
            assert isinstance(med.reason, list)
            for r in med.reason:
                assert isinstance(r.display, (str, type(None)))

    def test_vitals_structure(self):
        """
        Vitals from parser.py:
          - code: CodeInfo (display falls back to CodeableConcept.text)
          - status: str
          - effective_date: ISO datetime string
          - value: float or None
          - value_string: str or None
          - unit: str or None
          - reference_range_low / high: float or None
          - components: list[ObservationComponent] for panel observations
        """
        summary = get_patient_summary(
            KNOWN_PATIENT_ID,
            base_url=FHIR_BASE_URL,
            vitals_lookback_days=3650,
            encounter_lookback_days=1,
        )
        assert len(summary.vitals) > 0, "Expected at least one vital for this patient"

        for vital in summary.vitals:
            assert vital.status is not None
            assert vital.effective_date is not None

            if vital.code is not None:
                # display should always be populated (text fallback in parser)
                assert vital.code.display is not None, (
                    f"Vital code display missing for code {vital.code.code}"
                )

            # value xor value_string (or both None for panel observations)
            if vital.value is not None:
                assert isinstance(vital.value, float)
            if vital.value_string is not None:
                assert isinstance(vital.value_string, str)

            # components (blood pressure panel etc.)
            assert isinstance(vital.components, list)
            for comp in vital.components:
                if comp.value is not None:
                    assert isinstance(comp.value, float)
                if comp.unit is not None:
                    assert isinstance(comp.unit, str)
                if comp.reference_range_low is not None:
                    assert isinstance(comp.reference_range_low, float)

    def test_encounters_structure(self):
        """
        Encounters from parser.py:
          - encounter_class: readable string (AMB -> Ambulatory) or raw code
          - type: list[CodeInfo] (may have only display from text field)
          - reason: list[CodeInfo]
          - period: Period with start/end
          - participant: practitioner display name or None
          - diagnosis: list of condition reference strings
        """
        summary = get_patient_summary(
            KNOWN_PATIENT_ID,
            base_url=FHIR_BASE_URL,
            vitals_lookback_days=1,
            encounter_lookback_days=3650,
        )
        assert len(summary.encounters) > 0, "Expected at least one encounter for this patient"

        for enc in summary.encounters:
            assert enc.status is not None
            # encounter_class comes from class.display or class.code (may be raw if not in map)
            if enc.encounter_class is not None:
                assert isinstance(enc.encounter_class, str)
                assert len(enc.encounter_class) > 0

            # type — system/code may be None when only text was present in FHIR
            assert isinstance(enc.type, list)
            for t in enc.type:
                assert isinstance(t.display, (str, type(None)))

            # reason — same as type
            assert isinstance(enc.reason, list)

            # period
            if enc.period is not None:
                assert enc.period.start is not None
                if enc.period.end is not None:
                    assert isinstance(enc.period.end, str)

            # participant — practitioner name or None
            if enc.participant is not None:
                assert isinstance(enc.participant, str)

            # diagnosis — list of reference strings like "Condition/123"
            assert isinstance(enc.diagnosis, list)
            for d in enc.diagnosis:
                assert isinstance(d, str)
                assert len(d) > 0

    def test_vitals_lookback_window_filters_results(self):
        """Narrower window should return fewer or equal vitals than wider window."""
        wide = get_patient_summary(
            KNOWN_PATIENT_ID,
            base_url=FHIR_BASE_URL,
            vitals_lookback_days=3650,
            encounter_lookback_days=1,
        )
        narrow = get_patient_summary(
            KNOWN_PATIENT_ID,
            base_url=FHIR_BASE_URL,
            vitals_lookback_days=1,
            encounter_lookback_days=1,
        )
        assert len(narrow.vitals) <= len(wide.vitals), (
            f"Narrow window returned {len(narrow.vitals)} vitals "
            f"but wide window returned {len(wide.vitals)}"
        )

    def test_nonexistent_patient_raises(self):
        with pytest.raises(PatientNotFoundError):
            get_patient_summary(NONEXISTENT_PATIENT_ID, base_url=FHIR_BASE_URL)