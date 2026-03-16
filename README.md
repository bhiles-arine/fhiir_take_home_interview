# FHIR Patient Clinical Summary

A Python service that fetches a patient and related clinical data from a public FHIR R4 server and returns a structured summary suitable for display in clinical or patient-facing applications.

---

## Quick Start

```bash
# 1. Clone and enter the repo
git clone <repo-url>
cd fhiir_take_home_interview
git checkout -b patient-summary-implementation

# 2. Create a virtual environment (Python 3.10+)
python -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate

# 3. Install dependencies
pip install -r requirements.txt

# 4. (Optional) configure the server
cp .env.example .env
# Edit FHIR_BASE_URL if needed

# 5. Run against a sample patient
python -m src.main 123836453
```

### Run with the HTTP API (FastAPI)

```bash
# pip install "fastapi>=0.100.0" "uvicorn[standard]>=0.22.0"
# If code is commented in requirements.txt
uvicorn src.main:app --reload
# Open http://localhost:8000/patient/123836453
# Interactive docs: http://localhost:8000/docs
```

---

## CLI Usage

```
python -m src.main <patient_id> [options]

positional arguments:
  patient_id            FHIR Patient logical ID

options:
  --base-url URL        FHIR R4 server base URL (default: https://hapi.fhir.org/baseR4)
  --vitals-days N       Look-back window in days for vitals observations (default: 30)
  --encounter-days N    Look-back window in days for encounters (default: 90)
  --observation-category STR
                        FHIR observation category filter (e.g. vital-signs); omit to return all observations
  --verbose             Enable debug logging
```

#### Examples

```bash
# Default HAPI server
python -m src.main 123836453

# SMART Health IT server
python -m src.main 87a339d0-8cae-418e-89c7-8651e6aab3c6 \
    --base-url https://r4.smarthealthit.org

# Extend vitals window
python -m src.main 123836453 --vitals-days 90
python -m src.main 123836453 --vitals-days 3650 --observation-category vital-signs

# Override via env var
FHIR_BASE_URL=https://r4.smarthealthit.org python -m src.main <id>
```

---

## Configuration

All settings can be configured via environment variables (or a `.env` file):

| Variable                       | Default                        | Description                                                                                                          |
| ------------------------------ | ------------------------------ | -------------------------------------------------------------------------------------------------------------------- |
| `FHIR_BASE_URL`                | `https://hapi.fhir.org/baseR4` | FHIR R4 server base URL (no trailing slash)                                                                          |
| `FHIR_REQUEST_TIMEOUT`         | `30`                           | HTTP request timeout in seconds                                                                                      |
| `FHIR_MAX_PAGES`               | `10`                           | Max Bundle pages to follow during pagination                                                                         |
| `FHIR_VITALS_LOOKBACK_DAYS`    | `30`                           | Days back to fetch vital-sign observations                                                                           |
| `FHIR_ENCOUNTER_LOOKBACK_DAYS` | `90`                           | Days back to fetch encounters                                                                                        |
| `FHIR_OBSERVATION_CATEGORY`    | (none)                         | Optional observation category filter (e.g. vital-signs); omit for public/synthetic servers that don't tag categories |

---

## Running Tests

```bash
# All unit tests (no network)
pytest

# With coverage report
pytest --cov=src --cov-report=term-missing
# If above not working
python -m pytest --cov=src --cov-report=term-missing

# Verbose output
pytest -v

# Single test file
pytest tests/test_summary_parsing.py -v

# Integration tests (requires network; auto-skipped when offline)
pytest tests/test_integration.py -v
# Suppress integration tests explicitly (e.g. in CI)
FHIR_INTEGRATION=0 pytest
```

### Test structure

| File                            | What it covers                                                                       |
| ------------------------------- | ------------------------------------------------------------------------------------ |
| `tests/test_summary_parsing.py` | All FHIR resource parsers, code-extraction edge cases, missing fields                |
| `tests/test_fhir_client.py`     | HTTP client: 404, 500, pagination, connection errors (mocked)                        |
| `tests/test_summary_service.py` | Service orchestration: happy path, partial failures, fallback to MedicationStatement |
| `tests/test_integration.py`     | End-to-end tests against the real public FHIR server (auto-skipped when offline)     |

---

## Sample Patient IDs

| Server                        | Patient ID                             | Notes                                     |
| ----------------------------- | -------------------------------------- | ----------------------------------------- |
| HAPI (`hapi.fhir.org/baseR4`) | `123836453`                            | Has conditions, medications, observations |
| HAPI                          | `12724066`                             | Alternative patient with encounters       |
| SMART Health IT               | `87a339d0-8cae-418e-89c7-8651e6aab3c6` | Synthea-generated patient                 |

> **Note:** Public FHIR servers are shared sandboxes. Data changes frequently. If a patient ID returns "not found", browse `[base]/Patient?_count=5` to find active IDs.

---

## Output Format

The CLI prints a single JSON object. Abbreviated example:

```json
{
  "demographics": {
    "patient_id": "123836453",
    "name": "Jane Doe",
    "birth_date": "1985-06-15",
    "gender": "female",
    "identifiers": [{ "system": "...", "value": "...", "use": "official" }]
  },
  "conditions": [
    {
      "resource_id": "cond-001",
      "code": {
        "system": "http://snomed.info/sct",
        "code": "44054006",
        "display": "Diabetes mellitus type 2"
      },
      "clinical_status": "active",
      "onset_date": "2020-01-10"
    }
  ],
  "medications": [
    {
      "resource_id": "medr-001",
      "resource_type": "MedicationRequest",
      "medication_code": {
        "system": "http://rxnorm",
        "code": "860975",
        "display": "Metformin 500 MG"
      },
      "status": "active",
      "authored_on": "2024-03-01",
      "dosage": [
        {
          "text": "Take 1 tablet twice daily",
          "route": { "display": "Oral route" }
        }
      ]
    }
  ],
  "vitals": [
    {
      "code": {
        "system": "http://loinc.org",
        "code": "55284-4",
        "display": "Blood pressure"
      },
      "effective_date": "2024-04-10T09:30:00Z",
      "components": [
        {
          "code": { "display": "Systolic BP" },
          "value": 120.0,
          "unit": "mmHg"
        },
        { "code": { "display": "Diastolic BP" }, "value": 80.0, "unit": "mmHg" }
      ]
    }
  ],
  "encounters": [
    {
      "status": "finished",
      "encounter_class": "ambulatory",
      "type": [{ "display": "Patient encounter procedure" }],
      "period": {
        "start": "2024-04-10T09:00:00Z",
        "end": "2024-04-10T09:45:00Z"
      }
    }
  ],
  "errors": []
}
```

---

## Project Structure

```
.
├── src/
│   ├── __init__.py
│   ├── config.py            # Environment-based configuration
│   ├── fhir_client.py       # FHIR HTTP client (GET + search + pagination)
│   ├── parsers.py           # FHIR resource → domain model parsers
│   ├── summary_models.py    # Pydantic models (the API contract)
│   ├── summary_service.py   # Orchestration: fetch + parse + assemble
│   └── main.py              # CLI entry point + optional FastAPI app
├── tests/
│   ├── __init__.py
│   ├── test_summary_parsing.py   # Parser unit tests
│   ├── test_fhir_client.py       # Client unit tests (mocked HTTP)
│   └── test_summary_service.py   # Service unit tests (mocked client)
|   └── test_integration.py       # End-to-end tests (real FHIR server, auto-skipped offline)
├── .env.example
├── .gitignore
├── requirements.txt
└── README.md
```

### Layer responsibilities

| Layer           | Module               | Responsibility                                                           |
| --------------- | -------------------- | ------------------------------------------------------------------------ |
| **HTTP client** | `fhir_client.py`     | Build URLs, fire GET requests, follow pagination, raise typed exceptions |
| **Parsers**     | `parsers.py`         | Map raw FHIR JSON dicts to domain models; handle all missing-field cases |
| **Models**      | `summary_models.py`  | Pydantic schema – the contract for the output JSON                       |
| **Service**     | `summary_service.py` | Orchestrate fetches, catch non-fatal errors, assemble final summary      |
| **Entry point** | `main.py`            | CLI argument parsing; optional FastAPI routes                            |

---

## Design Notes

### FHIR server choice

HAPI (`https://hapi.fhir.org/baseR4`) is the default – it has the broadest synthetic data and reliably supports all search parameters used here. Switch to SMART Health IT via env var; both are tested manually.

### Date filters

- **Vitals:** `Observation?patient=…&date=ge<30-days-ago>&category=vital-signs` – 30 days keeps the result set small and clinically relevant; override with `--vitals-days`.
- **Encounters:** `Encounter?patient=…&date=ge<90-days-ago>` – 90 days captures recent care episodes.

### Code display strategy

`_extract_coding()` in `parsers.py` applies this preference order:

1. First `coding[]` entry that has a non-empty `display`.
2. First `coding[]` entry regardless (display may be absent).
3. `CodeableConcept.text` as a display fallback.
4. `None` (the field is optional; the UI can show an empty state).

This avoids crashes on incomplete terminologies while maximising human-readable output.

### Pagination

All bundle searches follow `link[rel=next]` links automatically, capped at `FHIR_MAX_PAGES` (default 10) to prevent runaway fetches. A warning is logged if the cap is hit.

### Medications: MedicationRequest vs MedicationStatement

`MedicationRequest` is tried first (preferred in modern FHIR implementations). `MedicationStatement` is queried as a fallback if the request returns zero results **or** if the request fetch fails entirely (e.g. the server does not support `MedicationRequest`). If both fail, a single error entry is recorded in `PatientSummary.errors`.

### Error handling

Non-patient fetch errors (conditions, medications, vitals, encounters) are caught, logged, and recorded in `PatientSummary.errors` rather than propagating. This allows a partial summary to be returned even when one resource type is unavailable. Only the initial patient fetch is allowed to raise (a missing patient is a hard failure).

### No authentication

This implementation targets unauthenticated public servers.
