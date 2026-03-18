"""
FHIR resource parsers.

Each ``parse_*`` function accepts a raw FHIR resource dict and returns
the corresponding domain model instance.  All parsing is *defensive*:
missing keys, unexpected types, or empty lists never raise exceptions –
they produce ``None`` or empty collections instead.

Design decisions
----------------
- We pick the *first* coding entry that has a ``display`` value;
  if none has one, we fall back to the first entry regardless.
- Dates are returned as plain ISO-8601 strings; conversion to
  ``datetime`` objects is the caller's responsibility if needed.
- Contained resources (``#ref`` style) are not followed; a note is
  left in the ``medication_reference`` field.
"""

from __future__ import annotations

import logging
from typing import Any, Optional

from .summary_models import (
    CodeInfo,
    Condition,
    Demographics,
    Dosage,
    Encounter,
    Identifier,
    Medication,
    ObservationComponent,
    Period,
    Vital,
)

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _safe_str(value: Any) -> Optional[str]:
    if value is None:
        return None
    return str(value).strip() or None


def _extract_coding(codeable_concept: Optional[dict]) -> Optional[CodeInfo]:
    """
    Return the best CodeInfo from a FHIR CodeableConcept.

    Preference order:
    1. First coding entry with a non-empty ``display``.
    2. First coding entry regardless of display.
    3. ``text`` field of the concept as a fallback display with no system/code.
    """
    if not codeable_concept or not isinstance(codeable_concept, dict):
        return None

    codings: list[dict] = codeable_concept.get("coding") or []
    if not isinstance(codings, list):
        codings = []

    # Prefer a coding with display text
    chosen: Optional[dict] = None
    for c in codings:
        if isinstance(c, dict) and c.get("display"):
            chosen = c
            break
    if chosen is None and codings:
        chosen = codings[0] if isinstance(codings[0], dict) else None

    text_fallback = _safe_str(codeable_concept.get("text"))

    if chosen:
        return CodeInfo(
            system=_safe_str(chosen.get("system")),
            code=_safe_str(chosen.get("code")),
            display=_safe_str(chosen.get("display")) or text_fallback,
        )

    if text_fallback:
        return CodeInfo(display=text_fallback)

    return None


def _extract_all_codings(codeable_concept: Optional[dict]) -> list[CodeInfo]:
    """Return all codings from a CodeableConcept (used for multi-code fields)."""
    if not codeable_concept or not isinstance(codeable_concept, dict):
        return []
    codings: list[dict] = codeable_concept.get("coding") or []
    text_fallback = _safe_str(codeable_concept.get("text"))
    result: list[CodeInfo] = []
    for c in codings:
        if isinstance(c, dict):
            result.append(
                CodeInfo(
                    system=_safe_str(c.get("system")),
                    code=_safe_str(c.get("code")),
                    display=_safe_str(c.get("display")) or text_fallback,
                )
            )
    if not result and text_fallback:
        result.append(CodeInfo(display=text_fallback))
    return result


def _extract_status_code(codeable_concept: Optional[dict]) -> Optional[str]:
    """Extract the first coding code from a status CodeableConcept."""
    coding_info = _extract_coding(codeable_concept)
    if coding_info:
        return coding_info.code or coding_info.display
    return None


def _extract_reference_display(reference_dict: Optional[dict]) -> Optional[str]:
    if not reference_dict or not isinstance(reference_dict, dict):
        return None
    return _safe_str(reference_dict.get("display")) or _safe_str(reference_dict.get("reference"))


# ---------------------------------------------------------------------------
# Patient / Demographics
# ---------------------------------------------------------------------------


def parse_patient(resource: dict) -> Demographics:
    """Parse a FHIR Patient resource into a Demographics model."""
    patient_id = _safe_str(resource.get("id")) or "unknown"

    # Name: prefer official, then first entry
    names: list[dict] = resource.get("name") or []
    chosen_name: Optional[str] = None
    for name_entry in names:
        if not isinstance(name_entry, dict):
            continue
        if name_entry.get("use") == "official":
            chosen_name = _build_name_string(name_entry)
            break
    if chosen_name is None and names:
        first = names[0]
        if isinstance(first, dict):
            chosen_name = _build_name_string(first)

    # Identifiers
    identifiers: list[Identifier] = []
    for ident in resource.get("identifier") or []:
        if not isinstance(ident, dict):
            continue
        identifiers.append(
            Identifier(
                system=_safe_str(ident.get("system")),
                value=_safe_str(ident.get("value")),
                use=_safe_str(ident.get("use")),
            )
        )

    return Demographics(
        patient_id=patient_id,
        name=chosen_name,
        birth_date=_safe_str(resource.get("birthDate")),
        gender=_safe_str(resource.get("gender")),
        identifiers=identifiers,
    )


def _build_name_string(name_entry: dict) -> Optional[str]:
    """Construct a display name from a FHIR HumanName dict."""
    if not isinstance(name_entry, dict):
        return None
    text = _safe_str(name_entry.get("text"))
    if text:
        return text
    given: list[str] = name_entry.get("given") or []
    family: Optional[str] = _safe_str(name_entry.get("family"))
    parts = [g for g in given if g] + ([family] if family else [])
    return " ".join(parts) or None


# ---------------------------------------------------------------------------
# Conditions
# ---------------------------------------------------------------------------


def parse_condition(resource: dict) -> Condition:
    """Parse a FHIR Condition resource."""
    # Clinical status
    clinical_status = _extract_status_code(resource.get("clinicalStatus"))
    verification_status = _extract_status_code(resource.get("verificationStatus"))

    # Categories
    categories: list[CodeInfo] = []
    for cat in resource.get("category") or []:
        categories.extend(_extract_all_codings(cat))

    # Notes
    notes_list = resource.get("note") or []
    note_text: Optional[str] = None
    if notes_list and isinstance(notes_list, list):
        first_note = notes_list[0]
        if isinstance(first_note, dict):
            note_text = _safe_str(first_note.get("text"))

    # onset – handle all FHIR onset[x] variants
    onset_date: Optional[str] = None
    if resource.get("onsetDateTime"):
        onset_date = _safe_str(resource["onsetDateTime"])
    elif resource.get("onsetString"):
        onset_date = _safe_str(resource["onsetString"])
    elif resource.get("onsetAge"):
        age = resource["onsetAge"]
        if isinstance(age, dict):
            value = age.get("value")
            unit_code = _safe_str(age.get("code"))
            unit_display = _safe_str(age.get("unit"))
            # Map common UCUM age codes to readable labels
            _AGE_UNITS = {"a": "years", "mo": "months", "wk": "weeks", "d": "days"}
            unit_label = unit_display or _AGE_UNITS.get(unit_code, unit_code) or ""
            onset_date = f"{value} {unit_label}".strip() if value is not None else None
    elif resource.get("onsetPeriod"):
        period = resource["onsetPeriod"]
        if isinstance(period, dict):
            onset_date = _safe_str(period.get("start"))

    return Condition(
        resource_id=_safe_str(resource.get("id")),
        code=_extract_coding(resource.get("code")),
        clinical_status=clinical_status,
        verification_status=verification_status,
        onset_date=onset_date,
        recorded_date=_safe_str(resource.get("recordedDate")),
        severity=_extract_coding(resource.get("severity")),
        category=categories,
        note=note_text,
    )


# ---------------------------------------------------------------------------
# Medications
# ---------------------------------------------------------------------------


# Maps UCUM period units to readable labels
_PERIOD_UNIT_DISPLAY: dict[str, str] = {
    "s": "second", "min": "minute", "h": "hour",
    "d": "day", "wk": "week", "mo": "month", "a": "year",
}

def _extract_timing_text(dosage_entry: dict) -> Optional[str]:
    """
    Extract a human-readable timing string from a FHIR Dosage entry.

    Preference order:
    1. timing.code.text          (e.g. "twice a day")
    2. timing.code coding display
    3. Derived from timing.repeat (e.g. "every 4 hours as needed")
    4. None
    """
    timing = dosage_entry.get("timing")
    if not isinstance(timing, dict):
        return None

    # 1 & 2: timing.code
    code = timing.get("code")
    if isinstance(code, dict):
        text = _safe_str(code.get("text"))
        if text:
            return text
        ci = _extract_coding(code)
        if ci and ci.display:
            return ci.display

    # 3: derive from timing.repeat
    repeat = timing.get("repeat")
    if isinstance(repeat, dict):
        parts: list[str] = []
        frequency = repeat.get("frequency")
        period = repeat.get("period")
        period_unit = _safe_str(repeat.get("periodUnit"))
        period_unit_label = _PERIOD_UNIT_DISPLAY.get(period_unit or "", period_unit or "")

        if frequency and period and period_unit_label:
            if frequency == 1 and period == 1:
                parts.append(f"every {period_unit_label}")
            elif frequency == 1:
                parts.append(f"every {period} {period_unit_label}s")
            else:
                parts.append(f"{frequency}x every {period} {period_unit_label}s")
        elif period and period_unit_label:
            parts.append(f"every {period} {period_unit_label}s")

        as_needed = dosage_entry.get("asNeededBoolean")
        if as_needed is True:
            parts.append("as needed")

        if parts:
            return " ".join(parts)

    return None


def _extract_dosages(resource: dict, key: str = "dosage") -> list[Dosage]:
    """
    Extract dosage instructions from either MedicationRequest (dosageInstruction)
    or MedicationStatement (dosage).  Both share the same FHIR Dosage structure.
    """
    dosages: list[Dosage] = []
    for d in resource.get(key) or []:
        if not isinstance(d, dict):
            continue
        # text: use explicit text, or fall back to timing description
        text = _safe_str(d.get("text")) or _extract_timing_text(d)

        # dose: extract from doseAndRate[0].doseQuantity
        dose: Optional[str] = None
        dose_and_rate = d.get("doseAndRate") or []
        if dose_and_rate and isinstance(dose_and_rate[0], dict):
            dq = dose_and_rate[0].get("doseQuantity") or {}
            if isinstance(dq, dict) and dq.get("value") is not None:
                unit = _safe_str(dq.get("unit") or dq.get("code")) or ""
                dose = f"{dq['value']} {unit}".strip()

        dosages.append(
            Dosage(
                text=text,
                timing=_extract_timing_text(d),
                dose=dose,
                route=_extract_coding(d.get("route")),
            )
        )
    return dosages


def _extract_reason_codes(resource: dict) -> list[CodeInfo]:
    """Extract reasonCode list from a medication resource."""
    reasons: list[CodeInfo] = []
    for r in resource.get("reasonCode") or []:
        ci = _extract_coding(r)
        if ci:
            reasons.append(ci)
    return reasons


def parse_medication_request(resource: dict) -> Medication:
    """Parse a FHIR MedicationRequest resource."""
    med_code, med_ref = _extract_medication(resource)

    # note: first annotation text if present
    notes = resource.get("note") or []
    note_text = _safe_str(notes[0].get("text")) if notes and isinstance(notes[0], dict) else None

    return Medication(
        resource_id=_safe_str(resource.get("id")),
        resource_type="MedicationRequest",
        medication_code=med_code,
        medication_reference=med_ref,
        status=_safe_str(resource.get("status")),
        authored_on=_safe_str(resource.get("authoredOn")),
        dosage=_extract_dosages(resource, key="dosageInstruction"),
        reason=_extract_reason_codes(resource),
        note=note_text,
    )


def parse_medication_statement(resource: dict) -> Medication:
    """Parse a FHIR MedicationStatement resource."""
    med_code, med_ref = _extract_medication(resource)

    # authored_on: prefer dateAsserted, then effectiveDateTime, then meta.lastUpdated

    authored_on = (
        _safe_str(resource.get("dateAsserted"))
        or _safe_str(resource.get("effectiveDateTime"))
        or _safe_str((resource.get("meta") or {}).get("lastUpdated"))
    )

    return Medication(
        resource_id=_safe_str(resource.get("id")),
        resource_type="MedicationStatement",
        medication_code=med_code,
        medication_reference=med_ref,
        status=_safe_str(resource.get("status")),
        authored_on=authored_on,
        # MedicationStatement uses "dosage" (not "dosageInstruction")
        dosage=_extract_dosages(resource, key="dosage"),
        reason=_extract_reason_codes(resource),
    )


def _resolve_contained_medication(resource: dict, ref_id: str) -> Optional[CodeInfo]:
    """
    Look up a contained Medication resource by its local ID (e.g. '#med1')
    and return its code as a CodeInfo.

    Contained resources live in resource['contained'] and are referenced
    by '#<id>' convention in FHIR R4.
    """
    local_id = ref_id.lstrip("#")
    for contained in resource.get("contained") or []:
        if not isinstance(contained, dict):
            continue
        if contained.get("resourceType") == "Medication" and contained.get("id") == local_id:
            return _extract_coding(contained.get("code"))
    return None


def _extract_medication(resource: dict) -> tuple[Optional[CodeInfo], Optional[str]]:
    """
    Extract medication code or reference from either resource type.

    Resolution order:
    1. medicationCodeableConcept  – inline code, most complete
    2. medicationReference '#id'  – contained resource, resolve to full coding
    3. medicationReference display – external reference with display only
    4. medicationReference ref str – external reference, no display available
    """
    # 1. Inline CodeableConcept
    inline_concept = resource.get("medicationCodeableConcept")
    if inline_concept:
        return _extract_coding(inline_concept), None

    ref_dict = resource.get("medicationReference")
    if ref_dict and isinstance(ref_dict, dict):
        ref_str = _safe_str(ref_dict.get("reference")) or ""
        display = _safe_str(ref_dict.get("display"))

        # 2. Contained resource reference (starts with '#')
        if ref_str.startswith("#"):
            contained_code = _resolve_contained_medication(resource, ref_str)
            if contained_code:
                # Prefer contained coding; fall back to reference display
                if not contained_code.display and display:
                    contained_code = CodeInfo(
                        system=contained_code.system,
                        code=contained_code.code,
                        display=display,
                    )
                return contained_code, None
            # Contained not found – use display at minimum
            if display:
                return CodeInfo(display=display), None

        # 3. External reference with display
        if display:
            return CodeInfo(display=display), None

        # 4. External reference only
        if ref_str:
            return None, ref_str

    return None, None


# ---------------------------------------------------------------------------
# Observations / Vitals
# ---------------------------------------------------------------------------


def parse_observation(resource: dict) -> Vital:
    """Parse a FHIR Observation resource into a Vital model."""
    value: Optional[float] = None
    value_string: Optional[str] = None
    unit: Optional[str] = None
    ref_low: Optional[float] = None
    ref_high: Optional[float] = None

    # valueQuantity
    value_qty = resource.get("valueQuantity")
    if isinstance(value_qty, dict):
        raw_val = value_qty.get("value")
        try:
            value = float(raw_val) if raw_val is not None else None
        except (TypeError, ValueError):
            value_string = _safe_str(raw_val)
        unit = _safe_str(value_qty.get("unit") or value_qty.get("code"))

    # valueCodeableConcept
    elif resource.get("valueCodeableConcept"):
        coding = _extract_coding(resource["valueCodeableConcept"])
        value_string = coding.label() if coding else None

    # valueString
    elif resource.get("valueString"):
        value_string = _safe_str(resource["valueString"])

    # referenceRange
    ref_ranges = resource.get("referenceRange") or []
    if ref_ranges and isinstance(ref_ranges, list):
        rr = ref_ranges[0]
        if isinstance(rr, dict):
            low = rr.get("low") or {}
            high = rr.get("high") or {}
            try:
                ref_low = float(low["value"]) if "value" in low else None
            except (TypeError, ValueError):
                pass
            try:
                ref_high = float(high["value"]) if "value" in high else None
            except (TypeError, ValueError):
                pass

    # components (e.g. blood pressure panel)
    components: list[ObservationComponent] = []
    for comp in resource.get("component") or []:
        if not isinstance(comp, dict):
            continue
        comp_value: Optional[float] = None
        comp_value_string: Optional[str] = None
        comp_unit: Optional[str] = None
        comp_ref_low: Optional[float] = None
        comp_ref_high: Optional[float] = None

        cqty = comp.get("valueQuantity")
        if isinstance(cqty, dict):
            raw_v = cqty.get("value")
            try:
                comp_value = float(raw_v) if raw_v is not None else None
            except (TypeError, ValueError):
                comp_value_string = _safe_str(raw_v)
            comp_unit = _safe_str(cqty.get("unit") or cqty.get("code"))
        elif comp.get("valueString"):
            comp_value_string = _safe_str(comp["valueString"])

        comp_rrs = comp.get("referenceRange") or []
        if comp_rrs and isinstance(comp_rrs, list):
            crr = comp_rrs[0]
            if isinstance(crr, dict):
                cl = crr.get("low") or {}
                ch = crr.get("high") or {}
                try:
                    comp_ref_low = float(cl["value"]) if "value" in cl else None
                except (TypeError, ValueError):
                    pass
                try:
                    comp_ref_high = float(ch["value"]) if "value" in ch else None
                except (TypeError, ValueError):
                    pass

        components.append(
            ObservationComponent(
                code=_extract_coding(comp.get("code")),
                value=comp_value,
                value_string=comp_value_string,
                unit=comp_unit,
                reference_range_low=comp_ref_low,
                reference_range_high=comp_ref_high,
            )
        )

    # effectiveDateTime or effectivePeriod.start
    effective_date = _safe_str(resource.get("effectiveDateTime"))
    if not effective_date:
        eff_period = resource.get("effectivePeriod")
        if isinstance(eff_period, dict):
            effective_date = _safe_str(eff_period.get("start"))

    return Vital(
        resource_id=_safe_str(resource.get("id")),
        code=_extract_coding(resource.get("code")),
        status=_safe_str(resource.get("status")),
        effective_date=effective_date,
        value=value,
        value_string=value_string,
        unit=unit,
        reference_range_low=ref_low,
        reference_range_high=ref_high,
        components=components,
    )


# ---------------------------------------------------------------------------
# Encounters
# ---------------------------------------------------------------------------


def parse_encounter(resource: dict) -> Encounter:
    """Parse a FHIR Encounter resource."""
    # encounter class (R4: Coding, not CodeableConcept)
    enc_class_raw = resource.get("class")
    enc_class: Optional[str] = None
    if isinstance(enc_class_raw, dict):
        enc_class = _safe_str(
            enc_class_raw.get("display")
            or enc_class_raw.get("code")
        )

    # type (list of CodeableConcept)
    types: list[CodeInfo] = []
    for t in resource.get("type") or []:
        ci = _extract_coding(t)
        if ci:
            types.append(ci)

    # reasonCode (list of CodeableConcept)
    reasons: list[CodeInfo] = []
    for r in resource.get("reasonCode") or []:
        ci = _extract_coding(r)
        if ci:
            reasons.append(ci)

    # period
    period_raw = resource.get("period")
    period: Optional[Period] = None
    if isinstance(period_raw, dict):
        period = Period(
            start=_safe_str(period_raw.get("start")),
            end=_safe_str(period_raw.get("end")),
        )

    # participant – first individual display name (e.g. practitioner)
    participant: Optional[str] = None
    for p in resource.get("participant") or []:
        if isinstance(p, dict):
            display = _extract_reference_display(p.get("individual"))
            if display:
                participant = display
                break
            
    # diagnosis – collect condition references
    diagnosis: list[str] = []
    for diag in resource.get("diagnosis") or []:
        if not isinstance(diag, dict):
            continue
        ref = diag.get("condition") or {}
        if isinstance(ref, dict):
            ref_str = _safe_str(ref.get("reference"))
            display = _safe_str(ref.get("display"))
            if display:
                diagnosis.append(display)
            elif ref_str:
                diagnosis.append(ref_str)

    return Encounter(
        resource_id=_safe_str(resource.get("id")),
        status=_safe_str(resource.get("status")),
        encounter_class=enc_class,
        type=types,
        reason=reasons,
        period=period,
        participant=participant,
        diagnosis=diagnosis,
        service_provider=_extract_reference_display(resource.get("serviceProvider")),
    )