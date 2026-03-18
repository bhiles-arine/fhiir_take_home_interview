"""
Unit tests for the summary_service layer.

The FHIRClient is fully mocked so no network calls are made.
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from src.fhir_client import FHIRClientError, PatientNotFoundError
from src.summary_service import get_patient_summary


PATIENT = {"resourceType": "Patient", "id": "p1", "name": [{"family": "Smith", "given": ["Bob"]}]}
CONDITION = {
    "resourceType": "Condition",
    "id": "c1",
    "clinicalStatus": {
        "coding": [{"code": "active", "system": "http://terminology.hl7.org/CodeSystem/condition-clinical"}]
    },
    "code": {"coding": [{"system": "http://snomed.info/sct", "code": "44054006", "display": "T2DM"}]},
}
MED_REQUEST = {
    "resourceType": "MedicationRequest",
    "id": "mr1",
    "status": "active",
    "medicationCodeableConcept": {
        "coding": [{"system": "http://rxnorm", "code": "123", "display": "Metformin"}]
    },
}
OBSERVATION = {
    "resourceType": "Observation",
    "id": "o1",
    "status": "final",
    "code": {"coding": [{"system": "http://loinc.org", "code": "8310-5", "display": "Temp"}]},
    "valueQuantity": {"value": 37.0, "unit": "C"},
}
ENCOUNTER = {
    "resourceType": "Encounter",
    "id": "e1",
    "status": "finished",
    "class": {"code": "AMB", "display": "ambulatory"},
    "period": {"start": "2024-04-01"},
}


_UNSET = object()


def _make_client(
    patient=PATIENT,
    conditions=_UNSET,
    med_requests=_UNSET,
    med_statements=_UNSET,
    observations=_UNSET,
    encounters=_UNSET,
):
    client = MagicMock()
    client.get_patient.return_value = patient
    client.search_conditions.return_value = [CONDITION] if conditions is _UNSET else conditions
    client.search_medication_requests.return_value = [MED_REQUEST] if med_requests is _UNSET else med_requests
    client.search_medication_statements.return_value = [] if med_statements is _UNSET else med_statements
    client.search_observations.return_value = [OBSERVATION] if observations is _UNSET else observations
    client.search_encounters.return_value = [ENCOUNTER] if encounters is _UNSET else encounters
    return client


class TestGetPatientSummary:
    def _run(self, client_mock, patient_id="p1"):
        with patch("src.summary_service.FHIRClient", return_value=client_mock):
            return get_patient_summary(patient_id)

    def test_happy_path_returns_full_summary(self):
        summary = self._run(_make_client())
        assert summary.demographics.patient_id == "p1"
        assert summary.demographics.name == "Bob Smith"
        assert len(summary.conditions) == 1
        assert summary.conditions[0].code.display == "T2DM"
        assert len(summary.medications) == 1
        assert summary.medications[0].medication_code.display == "Metformin"
        assert len(summary.vitals) == 1
        assert summary.vitals[0].value == 37.0
        assert len(summary.encounters) == 1
        assert summary.encounters[0].encounter_class == "ambulatory"
        assert summary.errors == []

    def test_patient_not_found_raises(self):
        client = MagicMock()
        client.get_patient.side_effect = PatientNotFoundError("999")
        with pytest.raises(PatientNotFoundError):
            self._run(client, patient_id="999")

    def test_condition_fetch_error_adds_to_errors(self):
        client = _make_client()
        client.search_conditions.side_effect = FHIRClientError("timeout")
        summary = self._run(client)
        assert summary.conditions == []
        assert any("Conditions unavailable" in e for e in summary.errors)

    def test_medication_statement_fallback(self):
        """If MedicationRequest returns empty, MedicationStatement should be tried."""
        med_statement = {
            "resourceType": "MedicationStatement",
            "id": "ms1",
            "status": "active",
            "medicationCodeableConcept": {
                "coding": [{"code": "ASP", "display": "Aspirin"}]
            },
        }
        client = _make_client(med_requests=[], med_statements=[med_statement])
        summary = self._run(client)
        assert len(summary.medications) == 1
        assert summary.medications[0].resource_type == "MedicationStatement"
        assert summary.medications[0].medication_code.display == "Aspirin"

    def test_non_matching_resource_types_skipped(self):
        """Resources with unexpected resourceType are silently skipped."""
        wrong_type = {"resourceType": "OperationOutcome", "id": "oo1"}
        client = _make_client(conditions=[wrong_type])
        summary = self._run(client)
        assert summary.conditions == []

    def test_all_sections_empty_when_all_fail(self):
        client = MagicMock()
        client.get_patient.return_value = PATIENT
        client.search_conditions.side_effect = FHIRClientError("err")
        client.search_medication_requests.side_effect = FHIRClientError("err")
        client.search_medication_statements.side_effect = FHIRClientError("err")
        client.search_observations.side_effect = FHIRClientError("err")
        client.search_encounters.side_effect = FHIRClientError("err")
        summary = self._run(client)
        assert summary.conditions == []
        assert summary.medications == []
        assert summary.vitals == []
        assert summary.encounters == []
        assert len(summary.errors) >= 4

    def test_medication_request_error_falls_back_to_statement(self):
        """If MedicationRequest fetch raises, MedicationStatement should be tried."""
        med_statement = {
            "resourceType": "MedicationStatement",
            "id": "ms-fallback",
            "status": "active",
            "medicationCodeableConcept": {
                "coding": [{"code": "IBU", "display": "Ibuprofen"}]
            },
        }
        client = _make_client(med_statements=[med_statement])
        client.search_medication_requests.side_effect = FHIRClientError("503")
        summary = self._run(client)
        # Fallback should have produced a result
        assert len(summary.medications) == 1
        assert summary.medications[0].resource_type == "MedicationStatement"
        assert summary.medications[0].medication_code.display == "Ibuprofen"
        # MedicationRequests unavailable is recorded (informational) but
        # MedicationStatements unavailable must NOT appear — the fallback succeeded
        assert not any("MedicationStatements unavailable" in e for e in summary.errors)

    def test_medication_error_recorded_only_when_both_fail(self):
        """Error should only appear in summary.errors if both request AND statement fail."""
        client = _make_client()
        client.search_medication_requests.side_effect = FHIRClientError("err")
        client.search_medication_statements.side_effect = FHIRClientError("err")
        summary = self._run(client)
        assert summary.medications == []
        assert any("MedicationRequests unavailable" in e or "MedicationStatements unavailable" in e for e in summary.errors)

    def test_medication_statement_error_not_recorded_when_request_succeeds(self):
        """MedicationStatement is only tried as fallback; its error should not surface
        when MedicationRequest already returned results."""
        client = _make_client()
        # MedicationRequest succeeds with data; statement should never be called
        summary = self._run(client)
        assert len(summary.medications) == 1
        assert not any("unavailable" in e.lower() for e in summary.errors)
        # Statement should not have been called at all
        client.search_medication_statements.assert_not_called()

    def test_vitals_lookback_days_passed_to_client(self):
        """vitals_lookback_days should influence the date passed to search_observations."""
        client = _make_client()
        with patch("src.summary_service.FHIRClient", return_value=client):
            get_patient_summary("p1", vitals_lookback_days=7)
        call_kwargs = client.search_observations.call_args
        date_ge = call_kwargs[1].get("date_ge") or call_kwargs[0][1]
        # With 7-day lookback the date should be recent (within last 8 days)
        from datetime import date, timedelta
        cutoff = (date.today() - timedelta(days=8)).isoformat()
        assert date_ge >= cutoff, f"Expected recent date_ge, got {date_ge}"

    def test_encounter_lookback_days_passed_to_client(self):
        """encounter_lookback_days should influence the date passed to search_encounters."""
        client = _make_client()
        with patch("src.summary_service.FHIRClient", return_value=client):
            get_patient_summary("p1", encounter_lookback_days=7)
        call_kwargs = client.search_encounters.call_args
        date_ge = call_kwargs[1].get("date_ge") or call_kwargs[0][1]
        from datetime import date, timedelta
        cutoff = (date.today() - timedelta(days=8)).isoformat()
        assert date_ge >= cutoff, f"Expected recent date_ge, got {date_ge}"

    def test_observation_category_passed_to_client(self):
        """observation_category param should be forwarded to search_observations."""
        client = _make_client()
        with patch("src.summary_service.FHIRClient", return_value=client):
            get_patient_summary("p1", observation_category="vital-signs")
        call_kwargs = client.search_observations.call_args
        category = call_kwargs[1].get("category") or (
            call_kwargs[0][2] if len(call_kwargs[0]) > 2 else None
        )
        assert category == "vital-signs"

    def test_observation_category_none_by_default(self):
        """Default observation_category should be None (no filter)."""
        client = _make_client()
        with patch("src.summary_service.FHIRClient", return_value=client):
            get_patient_summary("p1")
        call_kwargs = client.search_observations.call_args
        category = call_kwargs[1].get("category") or (
            call_kwargs[0][2] if len(call_kwargs[0]) > 2 else None
        )
        assert category is None

    def test_mixed_valid_invalid_resources(self):
        """Valid resources should parse even when invalid ones are present in the same list."""
        wrong_type = {"resourceType": "OperationOutcome", "id": "oo1"}
        client = _make_client(conditions=[CONDITION, wrong_type])
        summary = self._run(client)
        # Only the valid Condition should appear
        assert len(summary.conditions) == 1
        assert summary.conditions[0].code.display == "T2DM"

    def test_base_url_forwarded_to_client(self):
        """Custom base_url should be passed to FHIRClient constructor."""
        client = _make_client()
        with patch("src.summary_service.FHIRClient", return_value=client) as mock_cls:
            get_patient_summary("p1", base_url="https://custom.fhir.org/r4")
        mock_cls.assert_called_once()
        assert mock_cls.call_args[1].get("base_url") == "https://custom.fhir.org/r4" or                mock_cls.call_args[0][0] == "https://custom.fhir.org/r4"