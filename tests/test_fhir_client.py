"""
Unit tests for FHIRClient.

All HTTP calls are mocked; no real network requests are made.
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from src.fhir_client import FHIRClient, FHIRClientError, FHIRServerError, PatientNotFoundError


def _mock_response(json_data: dict, status_code: int = 200) -> MagicMock:
    resp = MagicMock()
    resp.status_code = status_code
    resp.ok = status_code < 400
    resp.json.return_value = json_data
    resp.text = str(json_data)
    return resp


def _client() -> FHIRClient:
    """Return a FHIRClient with a mocked session."""
    client = FHIRClient(base_url="https://example.com/fhir")
    client._session.get = MagicMock()
    return client


class TestFHIRClientGetPatient:
    def test_returns_patient_resource(self):
        c = _client()
        c._session.get.return_value = _mock_response({"resourceType": "Patient", "id": "123"})
        result = c.get_patient("123")
        assert result["id"] == "123"
        assert result["resourceType"] == "Patient"

    def test_raises_patient_not_found_on_404(self):
        c = _client()
        c._session.get.return_value = _mock_response({}, status_code=404)
        with pytest.raises(PatientNotFoundError) as exc_info:
            c.get_patient("nonexistent")
        assert "nonexistent" in str(exc_info.value)

    def test_patient_not_found_contains_id_not_url(self):
        """Error message must show the patient ID, not the full URL."""
        c = _client()
        c._session.get.return_value = _mock_response({}, status_code=404)
        with pytest.raises(PatientNotFoundError) as exc_info:
            c.get_patient("abc-123")
        error_msg = str(exc_info.value)
        assert "abc-123" in error_msg
        assert "https://" not in error_msg, f"URL leaked into error: {error_msg}"

    def test_raises_server_error_on_500(self):
        c = _client()
        c._session.get.return_value = _mock_response({}, status_code=500)
        with pytest.raises(FHIRServerError) as exc_info:
            c.get_patient("123")
        assert exc_info.value.status_code == 500

    def test_raises_server_error_on_403(self):
        c = _client()
        c._session.get.return_value = _mock_response({}, status_code=403)
        with pytest.raises(FHIRServerError) as exc_info:
            c.get_patient("123")
        assert exc_info.value.status_code == 403

    def test_search_404_raises_server_error_not_patient_error(self):
        """A 404 on a search endpoint should raise FHIRServerError, not PatientNotFoundError."""
        c = _client()
        c._session.get.return_value = _mock_response({}, status_code=404)
        with pytest.raises(FHIRServerError):
            list(c._paginate_bundle("https://example.com/fhir/Condition"))
        # Must NOT raise PatientNotFoundError
        c._session.get.return_value = _mock_response({}, status_code=404)
        try:
            list(c._paginate_bundle("https://example.com/fhir/Condition"))
        except PatientNotFoundError:
            pytest.fail("PatientNotFoundError raised for a non-patient 404")
        except FHIRServerError:
            pass  # expected


class TestFHIRClientPagination:
    def test_follows_next_link(self):
        """Two-page bundle: second page is fetched via the next link."""
        page1 = {
            "resourceType": "Bundle",
            "entry": [{"resource": {"resourceType": "Condition", "id": "c1"}}],
            "link": [{"relation": "next", "url": "https://example.com/fhir/Condition?page=2"}],
        }
        page2 = {
            "resourceType": "Bundle",
            "entry": [{"resource": {"resourceType": "Condition", "id": "c2"}}],
            "link": [],
        }

        call_count = {"n": 0}

        def side_effect(url, params=None, timeout=None):
            call_count["n"] += 1
            if call_count["n"] == 1:
                return _mock_response(page1)
            return _mock_response(page2)

        c = FHIRClient(base_url="https://example.com/fhir")
        c._session.get = MagicMock(side_effect=side_effect)
        results = list(c._paginate_bundle("https://example.com/fhir/Condition"))
        assert len(results) == 2
        assert results[0]["id"] == "c1"
        assert results[1]["id"] == "c2"

    def test_empty_bundle_returns_empty_list(self):
        c = _client()
        c._session.get.return_value = _mock_response({"resourceType": "Bundle", "entry": [], "link": []})
        assert list(c._paginate_bundle("https://example.com/fhir/Condition")) == []

    def test_bundle_without_entry_key(self):
        c = _client()
        c._session.get.return_value = _mock_response({"resourceType": "Bundle"})
        assert list(c._paginate_bundle("https://example.com/fhir/Condition")) == []

    def test_single_page_no_next_link(self):
        bundle = {
            "resourceType": "Bundle",
            "entry": [{"resource": {"resourceType": "Condition", "id": "c1"}}],
            "link": [{"relation": "self", "url": "https://example.com/fhir/Condition"}],
        }
        c = _client()
        c._session.get.return_value = _mock_response(bundle)
        results = list(c._paginate_bundle("https://example.com/fhir/Condition"))
        assert len(results) == 1
        assert c._session.get.call_count == 1  # only one page fetched


class TestFHIRClientErrors:
    def test_connection_error_raises_client_error(self):
        import requests as req_lib
        c = _client()
        c._session.get = MagicMock(side_effect=req_lib.ConnectionError("refused"))
        with pytest.raises(FHIRClientError):
            c.get_patient("123")

    def test_timeout_raises_client_error(self):
        import requests as req_lib
        c = _client()
        c._session.get = MagicMock(side_effect=req_lib.Timeout())
        with pytest.raises(FHIRClientError):
            c.get_patient("123")

    def test_non_json_response_raises_client_error(self):
        c = _client()
        resp = MagicMock()
        resp.status_code = 200
        resp.ok = True
        resp.json.side_effect = ValueError("not JSON")
        c._session.get.return_value = resp
        with pytest.raises(FHIRClientError):
            c.get_patient("123")