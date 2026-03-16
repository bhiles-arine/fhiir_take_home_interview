"""
Entry point for the Patient Clinical Summary.

CLI usage
---------
    python -m src.main <patient_id> [--base-url URL] [--vitals-days N] [--encounter-days N]

HTTP API (FastAPI)
------------------
    uvicorn src.main:app --reload
    GET /patient/{patient_id}

The HTTP API is *optional* and only active when FastAPI / uvicorn are
installed.  The CLI always works.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys

from .config import (
    ENCOUNTER_LOOKBACK_DAYS,
    FHIR_BASE_URL,
    OBSERVATION_CATEGORY,
    VITALS_LOOKBACK_DAYS,
)
from .fhir_client import FHIRClientError, PatientNotFoundError
from .summary_service import get_patient_summary

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------
logging.basicConfig(
    level=logging.WARNING,
    format="%(levelname)s %(name)s: %(message)s",
    stream=sys.stderr,
)
logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def _build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Fetch a FHIR Patient Clinical Summary.",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument("patient_id", help="FHIR Patient logical ID")
    parser.add_argument(
        "--base-url",
        default=FHIR_BASE_URL,
        help="FHIR R4 server base URL (no trailing slash)",
    )
    parser.add_argument(
        "--vitals-days",
        type=int,
        default=VITALS_LOOKBACK_DAYS,
        help="Lookback window (days) for vital-sign observations",
    )
    parser.add_argument(
        "--encounter-days",
        type=int,
        default=ENCOUNTER_LOOKBACK_DAYS,
        help="Lookback window (days) for encounters",
    )
    parser.add_argument(
        "--observation-category",
        default=OBSERVATION_CATEGORY,
        help="FHIR observation category filter (e.g. vital-signs). Leave empty to fetch all.",
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="Enable debug logging",
    )
    return parser


def main() -> None:
    parser = _build_arg_parser()
    args = parser.parse_args()

    if args.verbose:
        logging.getLogger().setLevel(logging.DEBUG)

    try:
        summary = get_patient_summary(
            patient_id=args.patient_id,
            base_url=args.base_url,
            vitals_lookback_days=args.vitals_days,
            encounter_lookback_days=args.encounter_days,
            observation_category=args.observation_category or None,
        )
    except PatientNotFoundError as exc:
        error_payload = {
            "error": "patient_not_found",
            "message": str(exc),
            "patient_id": args.patient_id,
        }
        print(json.dumps(error_payload, indent=2), file=sys.stdout)
        sys.exit(1)
    except FHIRClientError as exc:
        error_payload = {
            "error": "fhir_client_error",
            "message": str(exc),
        }
        print(json.dumps(error_payload, indent=2), file=sys.stdout)
        sys.exit(2)

    print(summary.model_dump_json(indent=2))


if __name__ == "__main__":
    main()


# ---------------------------------------------------------------------------
# FastAPI HTTP API
# ---------------------------------------------------------------------------

try:
    from fastapi import FastAPI, HTTPException
    from fastapi.responses import JSONResponse

    app = FastAPI(
        title="FHIR Patient Clinical Summary API",
        description="Returns a structured clinical summary for a given FHIR patient ID.",
        version="1.0.0",
    )

    @app.get(
        "/patient/{patient_id}",
        summary="Get patient clinical summary",
        response_description="Structured clinical summary",
    )
    async def patient_summary_endpoint(
        patient_id: str,
        base_url: str = FHIR_BASE_URL,
        vitals_days: int = VITALS_LOOKBACK_DAYS,
        encounter_days: int = ENCOUNTER_LOOKBACK_DAYS,
        observation_category: str = "",
    ):
        """
        Fetch and return a structured clinical summary for the given patient ID.

        - **patient_id**: FHIR logical Patient ID
        - **base_url**: Override the FHIR server base URL
        - **vitals_days**: Look-back window in days for vital observations
        - **encounter_days**: Look-back window in days for encounters
        - **observation_category**: FHIR observation category filter (e.g. `vital-signs`). Leave empty to fetch all observations.
        """
        try:
            summary = get_patient_summary(
                patient_id=patient_id,
                base_url=base_url,
                vitals_lookback_days=vitals_days,
                encounter_lookback_days=encounter_days,
                observation_category=None if observation_category.lower() in ("", "none", "null") else observation_category,
            )
        except PatientNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except FHIRClientError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc

        return JSONResponse(content=summary.model_dump(mode="json"))

    @app.get("/health", summary="Health check")
    async def health():
        return {"status": "ok"}

except ImportError:
    # FastAPI not installed – CLI-only mode, that's fine.
    pass