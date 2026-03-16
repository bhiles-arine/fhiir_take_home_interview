"""
Pydantic models for the Patient Clinical Summary.

These models define the contract for both the CLI output (JSON) and any
future HTTP API responses.  All fields are optional where the source
FHIR data may legitimately be absent so that parsing never raises a
validation error on incomplete records.
"""

from __future__ import annotations

from typing import Optional
from pydantic import BaseModel, Field


# ---------------------------------------------------------------------------
# Shared primitives
# ---------------------------------------------------------------------------


class CodeInfo(BaseModel):
    """Represents a single FHIR coding (system + code + display)."""

    system: Optional[str] = None
    code: Optional[str] = None
    display: Optional[str] = None

    def label(self) -> str:
        """Return the best human-readable label available."""
        return self.display or self.code or "(unknown)"


# ---------------------------------------------------------------------------
# Demographics
# ---------------------------------------------------------------------------


class Identifier(BaseModel):
    system: Optional[str] = None
    value: Optional[str] = None
    use: Optional[str] = None


class Demographics(BaseModel):
    patient_id: str
    name: Optional[str] = None
    birth_date: Optional[str] = None
    gender: Optional[str] = None
    identifiers: list[Identifier] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Conditions
# ---------------------------------------------------------------------------


class Condition(BaseModel):
    resource_id: Optional[str] = None
    code: Optional[CodeInfo] = None
    clinical_status: Optional[str] = None          # active | recurrence | relapse …
    verification_status: Optional[str] = None      # confirmed | provisional …
    onset_date: Optional[str] = None
    recorded_date: Optional[str] = None
    severity: Optional[CodeInfo] = None
    category: list[CodeInfo] = Field(default_factory=list)
    note: Optional[str] = None


# ---------------------------------------------------------------------------
# Medications
# ---------------------------------------------------------------------------


class Dosage(BaseModel):
    text: Optional[str] = None          # dosage.text or derived from timing
    timing: Optional[str] = None        # human-readable timing (e.g. "twice a day")
    route: Optional[CodeInfo] = None
    dose: Optional[str] = None          # e.g. "1 tablet", "2 puffs"


class Medication(BaseModel):
    resource_id: Optional[str] = None
    resource_type: str = "MedicationRequest"       # MedicationRequest | MedicationStatement
    medication_code: Optional[CodeInfo] = None     # inline CodeableConcept (most common)
    medication_reference: Optional[str] = None     # reference string if contained/external
    status: Optional[str] = None
    authored_on: Optional[str] = None
    dosage: list[Dosage] = Field(default_factory=list)
    reason: list[CodeInfo] = Field(default_factory=list)
    note: Optional[str] = None


# ---------------------------------------------------------------------------
# Vitals / Observations
# ---------------------------------------------------------------------------


class ObservationComponent(BaseModel):
    """A component within a panel observation (e.g. systolic / diastolic)."""

    code: Optional[CodeInfo] = None
    value: Optional[float] = None
    value_string: Optional[str] = None
    unit: Optional[str] = None
    reference_range_low: Optional[float] = None
    reference_range_high: Optional[float] = None


class Vital(BaseModel):
    resource_id: Optional[str] = None
    category: Optional[str] = None          # e.g. vital-signs, laboratory
    code: Optional[CodeInfo] = None
    status: Optional[str] = None
    effective_date: Optional[str] = None
    value: Optional[float] = None
    value_string: Optional[str] = None
    unit: Optional[str] = None
    reference_range_low: Optional[float] = None
    reference_range_high: Optional[float] = None
    components: list[ObservationComponent] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Encounters
# ---------------------------------------------------------------------------


class Period(BaseModel):
    start: Optional[str] = None
    end: Optional[str] = None


class Encounter(BaseModel):
    resource_id: Optional[str] = None
    status: Optional[str] = None
    encounter_class: Optional[str] = None          # e.g. AMB, IMP, EMER
    type: list[CodeInfo] = Field(default_factory=list)
    reason: list[CodeInfo] = Field(default_factory=list)
    period: Optional[Period] = None
    participant: Optional[str] = None              # e.g. practitioner display name
    diagnosis: list[str] = Field(default_factory=list)  # condition references (e.g. "Condition/123")
    service_provider: Optional[str] = None


# ---------------------------------------------------------------------------
# Top-level summary
# ---------------------------------------------------------------------------


class PatientSummary(BaseModel):
    """
    Complete clinical summary for a single patient.

    Returned as the primary output of ``get_patient_summary()``.
    """

    demographics: Demographics
    conditions: list[Condition] = Field(default_factory=list)
    medications: list[Medication] = Field(default_factory=list)
    vitals: list[Vital] = Field(default_factory=list)
    encounters: list[Encounter] = Field(default_factory=list)
    errors: list[str] = Field(
        default_factory=list,
        description="Non-fatal warnings / notes collected during fetch.",
    )