"""
Unit tests for FHIR resource parsing and summary model logic.

These tests run entirely offline – no network calls are made.
Each test constructs minimal / representative FHIR JSON fixtures and
verifies that the parsers produce the expected domain models.
"""

from __future__ import annotations

import pytest

from src.parsers import (
    parse_condition,
    parse_encounter,
    parse_medication_request,
    parse_medication_statement,
    parse_observation,
    parse_patient,
)
from src.summary_models import CodeInfo


# ===========================================================================
# Fixtures – minimal FHIR JSON
# ===========================================================================


PATIENT_FULL = {
    "resourceType": "Patient",
    "id": "pat-001",
    "identifier": [
        {"system": "http://hl7.org/fhir/sid/us-npi", "value": "1234567890", "use": "official"}
    ],
    "name": [
        {
            "use": "official",
            "family": "Doe",
            "given": ["Jane", "Ann"],
        }
    ],
    "birthDate": "1985-06-15",
    "gender": "female",
}

PATIENT_MINIMAL = {
    "resourceType": "Patient",
    "id": "pat-002",
}

PATIENT_TEXT_NAME = {
    "resourceType": "Patient",
    "id": "pat-003",
    "name": [{"text": "Dr. Alice Smith"}],
}

CONDITION_ACTIVE = {
    "resourceType": "Condition",
    "id": "cond-001",
    "clinicalStatus": {
        "coding": [
            {
                "system": "http://terminology.hl7.org/CodeSystem/condition-clinical",
                "code": "active",
                "display": "Active",
            }
        ]
    },
    "verificationStatus": {
        "coding": [
            {
                "system": "http://terminology.hl7.org/CodeSystem/condition-ver-status",
                "code": "confirmed",
            }
        ]
    },
    "code": {
        "coding": [
            {
                "system": "http://snomed.info/sct",
                "code": "44054006",
                "display": "Diabetes mellitus type 2",
            }
        ]
    },
    "onsetDateTime": "2020-01-10",
    "recordedDate": "2020-01-12",
    "category": [
        {
            "coding": [
                {
                    "system": "http://terminology.hl7.org/CodeSystem/condition-category",
                    "code": "problem-list-item",
                    "display": "Problem List Item",
                }
            ]
        }
    ],
    "note": [{"text": "Well-controlled with metformin."}],
}

CONDITION_MINIMAL = {
    "resourceType": "Condition",
    "id": "cond-002",
}

MED_REQUEST_FULL = {
    "resourceType": "MedicationRequest",
    "id": "medr-001",
    "status": "active",
    "authoredOn": "2024-03-01",
    "medicationCodeableConcept": {
        "coding": [
            {
                "system": "http://www.nlm.nih.gov/research/umls/rxnorm",
                "code": "860975",
                "display": "Metformin 500 MG Oral Tablet",
            }
        ]
    },
    "dosageInstruction": [
        {
            "text": "Take 1 tablet twice daily with meals",
            "route": {
                "coding": [
                    {
                        "system": "http://snomed.info/sct",
                        "code": "26643006",
                        "display": "Oral route",
                    }
                ]
            },
        }
    ],
}

MED_REQUEST_BY_REFERENCE = {
    "resourceType": "MedicationRequest",
    "id": "medr-002",
    "status": "active",
    "medicationReference": {"reference": "Medication/med-001", "display": "Lisinopril 10mg"},
}

OBSERVATION_BP = {
    "resourceType": "Observation",
    "id": "obs-001",
    "status": "final",
    "category": [
        {
            "coding": [
                {
                    "system": "http://terminology.hl7.org/CodeSystem/observation-category",
                    "code": "vital-signs",
                }
            ]
        }
    ],
    "code": {
        "coding": [
            {
                "system": "http://loinc.org",
                "code": "55284-4",
                "display": "Blood pressure systolic and diastolic",
            }
        ]
    },
    "effectiveDateTime": "2024-04-10T09:30:00Z",
    "component": [
        {
            "code": {
                "coding": [
                    {"system": "http://loinc.org", "code": "8480-6", "display": "Systolic BP"}
                ]
            },
            "valueQuantity": {"value": 120, "unit": "mmHg"},
            "referenceRange": [{"low": {"value": 90}, "high": {"value": 140}}],
        },
        {
            "code": {
                "coding": [
                    {"system": "http://loinc.org", "code": "8462-4", "display": "Diastolic BP"}
                ]
            },
            "valueQuantity": {"value": 80, "unit": "mmHg"},
            "referenceRange": [{"low": {"value": 60}, "high": {"value": 90}}],
        },
    ],
}

OBSERVATION_SIMPLE = {
    "resourceType": "Observation",
    "id": "obs-002",
    "status": "final",
    "code": {
        "coding": [
            {"system": "http://loinc.org", "code": "8310-5", "display": "Body temperature"}
        ]
    },
    "effectiveDateTime": "2024-04-10T09:30:00Z",
    "valueQuantity": {"value": 36.8, "unit": "°C"},
    "referenceRange": [{"low": {"value": 36.1}, "high": {"value": 37.2}}],
}

OBSERVATION_MISSING_VALUE = {
    "resourceType": "Observation",
    "id": "obs-003",
    "status": "unknown",
    "code": {"coding": [{"system": "http://loinc.org", "code": "9279-1"}]},
}

ENCOUNTER_FULL = {
    "resourceType": "Encounter",
    "id": "enc-001",
    "status": "finished",
    "class": {"system": "http://terminology.hl7.org/CodeSystem/v3-ActCode", "code": "AMB", "display": "ambulatory"},
    "type": [
        {
            "coding": [
                {
                    "system": "http://snomed.info/sct",
                    "code": "308335008",
                    "display": "Patient encounter procedure",
                }
            ]
        }
    ],
    "reasonCode": [
        {
            "coding": [
                {
                    "system": "http://snomed.info/sct",
                    "code": "44054006",
                    "display": "Diabetes mellitus type 2",
                }
            ]
        }
    ],
    "period": {"start": "2024-04-10T09:00:00Z", "end": "2024-04-10T09:45:00Z"},
    "serviceProvider": {"display": "City General Hospital"},
}


# ===========================================================================
# Patient / Demographics
# ===========================================================================


class TestParsePatient:
    def test_full_patient(self):
        demo = parse_patient(PATIENT_FULL)
        assert demo.patient_id == "pat-001"
        assert demo.name == "Jane Ann Doe"
        assert demo.birth_date == "1985-06-15"
        assert demo.gender == "female"
        assert len(demo.identifiers) == 1
        assert demo.identifiers[0].value == "1234567890"

    def test_minimal_patient_no_crash(self):
        demo = parse_patient(PATIENT_MINIMAL)
        assert demo.patient_id == "pat-002"
        assert demo.name is None
        assert demo.birth_date is None
        assert demo.gender is None
        assert demo.identifiers == []

    def test_text_name(self):
        demo = parse_patient(PATIENT_TEXT_NAME)
        assert demo.name == "Dr. Alice Smith"

    def test_missing_id_uses_unknown(self):
        demo = parse_patient({})
        assert demo.patient_id == "unknown"


# ===========================================================================
# Conditions
# ===========================================================================


class TestParseCondition:
    def test_full_condition(self):
        cond = parse_condition(CONDITION_ACTIVE)
        assert cond.resource_id == "cond-001"
        assert cond.code is not None
        assert cond.code.system == "http://snomed.info/sct"
        assert cond.code.code == "44054006"
        assert cond.code.display == "Diabetes mellitus type 2"
        assert cond.clinical_status == "active"
        assert cond.verification_status == "confirmed"
        assert cond.onset_date == "2020-01-10"
        assert cond.recorded_date == "2020-01-12"
        assert len(cond.category) == 1
        assert cond.category[0].code == "problem-list-item"
        assert cond.note == "Well-controlled with metformin."

    def test_minimal_condition_no_crash(self):
        cond = parse_condition(CONDITION_MINIMAL)
        assert cond.resource_id == "cond-002"
        assert cond.code is None
        assert cond.clinical_status is None
        assert cond.category == []

    def test_empty_dict_no_crash(self):
        cond = parse_condition({})
        assert cond.resource_id is None


# ===========================================================================
# Medications
# ===========================================================================


class TestParseMedications:
    def test_medication_request_full(self):
        med = parse_medication_request(MED_REQUEST_FULL)
        assert med.resource_id == "medr-001"
        assert med.resource_type == "MedicationRequest"
        assert med.status == "active"
        assert med.authored_on == "2024-03-01"
        assert med.medication_code is not None
        assert med.medication_code.code == "860975"
        assert med.medication_code.display == "Metformin 500 MG Oral Tablet"
        assert len(med.dosage) == 1
        assert med.dosage[0].text == "Take 1 tablet twice daily with meals"
        assert med.dosage[0].route is not None
        assert med.dosage[0].route.display == "Oral route"

    def test_medication_request_by_reference(self):
        med = parse_medication_request(MED_REQUEST_BY_REFERENCE)
        # display from reference should be captured as a CodeInfo
        assert med.medication_code is not None
        assert med.medication_code.display == "Lisinopril 10mg"
        assert med.medication_reference is None

    def test_medication_statement(self):
        stmt = {
            "resourceType": "MedicationStatement",
            "id": "meds-001",
            "status": "active",
            "medicationCodeableConcept": {
                "coding": [{"system": "http://rxnorm", "code": "1049502", "display": "Aspirin"}]
            },
            "dateAsserted": "2024-01-15",
        }
        med = parse_medication_statement(stmt)
        assert med.resource_type == "MedicationStatement"
        assert med.medication_code is not None
        assert med.medication_code.display == "Aspirin"
        assert med.authored_on == "2024-01-15"

    def test_minimal_med_request_no_crash(self):
        med = parse_medication_request({})
        assert med.resource_id is None
        assert med.medication_code is None
        assert med.dosage == []


# ===========================================================================
# Observations / Vitals
# ===========================================================================


class TestParseObservation:
    def test_blood_pressure_panel(self):
        vital = parse_observation(OBSERVATION_BP)
        assert vital.resource_id == "obs-001"
        assert vital.code is not None
        assert vital.code.code == "55284-4"
        assert vital.status == "final"
        assert vital.effective_date == "2024-04-10T09:30:00Z"
        assert len(vital.components) == 2

        systolic = vital.components[0]
        assert systolic.code is not None
        assert systolic.code.display == "Systolic BP"
        assert systolic.value == 120.0
        assert systolic.unit == "mmHg"
        assert systolic.reference_range_low == 90.0
        assert systolic.reference_range_high == 140.0

        diastolic = vital.components[1]
        assert diastolic.value == 80.0

    def test_simple_observation(self):
        vital = parse_observation(OBSERVATION_SIMPLE)
        assert vital.value == 36.8
        assert vital.unit == "°C"
        assert vital.reference_range_low == 36.1
        assert vital.reference_range_high == 37.2
        assert vital.components == []

    def test_observation_missing_value(self):
        vital = parse_observation(OBSERVATION_MISSING_VALUE)
        assert vital.value is None
        assert vital.value_string is None
        assert vital.unit is None
        assert vital.reference_range_low is None

    def test_observation_string_value(self):
        resource = {
            "resourceType": "Observation",
            "id": "obs-str",
            "status": "final",
            "code": {"coding": [{"code": "some-code"}]},
            "valueString": "Positive",
        }
        vital = parse_observation(resource)
        assert vital.value_string == "Positive"
        assert vital.value is None

    def test_observation_effective_period(self):
        resource = {
            "resourceType": "Observation",
            "id": "obs-period",
            "status": "final",
            "code": {"coding": [{"code": "ABC"}]},
            "effectivePeriod": {"start": "2024-01-01", "end": "2024-01-02"},
        }
        vital = parse_observation(resource)
        assert vital.effective_date == "2024-01-01"


# ===========================================================================
# Encounters
# ===========================================================================


class TestParseEncounter:
    def test_full_encounter(self):
        enc = parse_encounter(ENCOUNTER_FULL)
        assert enc.resource_id == "enc-001"
        assert enc.status == "finished"
        assert enc.encounter_class == "ambulatory"
        assert len(enc.type) == 1
        assert enc.type[0].display == "Patient encounter procedure"
        assert len(enc.reason) == 1
        assert enc.reason[0].code == "44054006"
        assert enc.period is not None
        assert enc.period.start == "2024-04-10T09:00:00Z"
        assert enc.period.end == "2024-04-10T09:45:00Z"
        assert enc.service_provider == "City General Hospital"

    def test_minimal_encounter_no_crash(self):
        enc = parse_encounter({})
        assert enc.resource_id is None
        assert enc.status is None
        assert enc.type == []
        assert enc.reason == []
        assert enc.period is None


# ===========================================================================
# CodeInfo helpers
# ===========================================================================


class TestCodeInfo:
    def test_label_with_display(self):
        c = CodeInfo(system="http://loinc.org", code="1234", display="Heart Rate")
        assert c.label() == "Heart Rate"

    def test_label_falls_back_to_code(self):
        c = CodeInfo(system="http://loinc.org", code="1234")
        assert c.label() == "1234"

    def test_label_unknown_when_both_missing(self):
        c = CodeInfo()
        assert c.label() == "(unknown)"


# ===========================================================================
# Code extraction edge cases
# ===========================================================================


class TestCodeExtraction:
    """Test _extract_coding indirectly via parse_condition."""

    def test_prefers_coding_with_display(self):
        resource = {
            "resourceType": "Condition",
            "code": {
                "coding": [
                    {"system": "http://snomed.info/sct", "code": "111"},      # no display
                    {"system": "http://snomed.info/sct", "code": "222", "display": "Asthma"},
                ]
            },
        }
        cond = parse_condition(resource)
        assert cond.code is not None
        assert cond.code.code == "222"
        assert cond.code.display == "Asthma"

    def test_falls_back_to_text_when_no_display(self):
        resource = {
            "resourceType": "Condition",
            "code": {
                "coding": [{"system": "http://snomed.info/sct", "code": "999"}],
                "text": "Some condition",
            },
        }
        cond = parse_condition(resource)
        assert cond.code is not None
        assert cond.code.display == "Some condition"

    def test_empty_coding_list(self):
        resource = {
            "resourceType": "Condition",
            "code": {"coding": [], "text": "Unknown condition"},
        }
        cond = parse_condition(resource)
        assert cond.code is not None
        assert cond.code.display == "Unknown condition"

    def test_null_code_returns_none(self):
        resource = {"resourceType": "Condition", "code": None}
        cond = parse_condition(resource)
        assert cond.code is None

    def test_no_code_field(self):
        cond = parse_condition({"resourceType": "Condition"})
        assert cond.code is None


# ===========================================================================
# Condition onset variants
# ===========================================================================


class TestConditionOnsetVariants:
    def test_onset_string(self):
        cond = parse_condition({
            "resourceType": "Condition",
            "onsetString": "childhood",
        })
        assert cond.onset_date == "childhood"

    def test_onset_age_years(self):
        cond = parse_condition({
            "resourceType": "Condition",
            "onsetAge": {"value": 14, "code": "a", "unit": "years"},
        })
        assert cond.onset_date == "14 years"

    def test_onset_age_months(self):
        cond = parse_condition({
            "resourceType": "Condition",
            "onsetAge": {"value": 6, "code": "mo"},
        })
        assert cond.onset_date == "6 months"

    def test_onset_age_ucum_fallback(self):
        """Unknown UCUM code falls back to the raw code string."""
        cond = parse_condition({
            "resourceType": "Condition",
            "onsetAge": {"value": 3, "code": "wk"},
        })
        assert cond.onset_date == "3 weeks"

    def test_onset_period_uses_start(self):
        cond = parse_condition({
            "resourceType": "Condition",
            "onsetPeriod": {"start": "2015-06-01", "end": "2015-07-01"},
        })
        assert cond.onset_date == "2015-06-01"

    def test_onset_datetime_takes_priority(self):
        """onsetDateTime should be preferred when multiple onset fields exist."""
        cond = parse_condition({
            "resourceType": "Condition",
            "onsetDateTime": "2020-03-01",
            "onsetString": "should not be used",
        })
        assert cond.onset_date == "2020-03-01"


# ===========================================================================
# Medication – contained reference, dosage, timing
# ===========================================================================


class TestMedicationExtras:
    def test_contained_medication_reference(self):
        """#ref resolved from contained[] — full coding returned as medication_code."""
        resource = {
            "resourceType": "MedicationRequest",
            "id": "medr-contained",
            "status": "active",
            "contained": [
                {
                    "resourceType": "Medication",
                    "id": "med1",
                    "code": {
                        "coding": [
                            {
                                "system": "http://www.nlm.nih.gov/research/umls/rxnorm",
                                "code": "1049502",
                                "display": "Aspirin 81 MG",
                            }
                        ]
                    },
                }
            ],
            "medicationReference": {"reference": "#med1"},
        }
        med = parse_medication_request(resource)
        assert med.medication_code is not None
        assert med.medication_code.code == "1049502"
        assert med.medication_code.display == "Aspirin 81 MG"
        assert med.medication_reference is None

    def test_contained_ref_not_found_falls_back_to_display(self):
        """If #ref not found in contained[], display on the reference is used."""
        resource = {
            "resourceType": "MedicationRequest",
            "id": "medr-missing-contained",
            "status": "active",
            "contained": [],
            "medicationReference": {"reference": "#ghost", "display": "Mystery Drug"},
        }
        med = parse_medication_request(resource)
        assert med.medication_code is not None
        assert med.medication_code.display == "Mystery Drug"

    def test_dosage_with_dose_and_rate(self):
        """doseAndRate[0].doseQuantity should populate Dosage.dose."""
        resource = {
            "resourceType": "MedicationRequest",
            "id": "medr-dose",
            "status": "active",
            "medicationCodeableConcept": {"coding": [{"code": "X"}]},
            "dosageInstruction": [
                {
                    "doseAndRate": [
                        {"doseQuantity": {"value": 500, "unit": "mg"}}
                    ]
                }
            ],
        }
        med = parse_medication_request(resource)
        assert len(med.dosage) == 1
        assert med.dosage[0].dose == "500 mg"

    def test_dosage_timing_from_repeat(self):
        """timing.repeat should produce a readable timing string when timing.code absent."""
        resource = {
            "resourceType": "MedicationRequest",
            "id": "medr-timing",
            "status": "active",
            "medicationCodeableConcept": {"coding": [{"code": "X"}]},
            "dosageInstruction": [
                {
                    "timing": {
                        "repeat": {
                            "frequency": 2,
                            "period": 1,
                            "periodUnit": "d",
                        }
                    }
                }
            ],
        }
        med = parse_medication_request(resource)
        assert len(med.dosage) == 1
        timing = med.dosage[0].timing
        assert timing is not None
        assert "2x" in timing or "2" in timing  # "2x every 1 days"
        assert "day" in timing

    def test_dosage_timing_code_text_preferred(self):
        """timing.code.text should be used when present."""
        resource = {
            "resourceType": "MedicationRequest",
            "id": "medr-timing-code",
            "status": "active",
            "medicationCodeableConcept": {"coding": [{"code": "X"}]},
            "dosageInstruction": [
                {
                    "timing": {
                        "code": {"text": "twice a day"}
                    }
                }
            ],
        }
        med = parse_medication_request(resource)
        assert med.dosage[0].timing == "twice a day"

    def test_dosage_timing_as_needed(self):
        """asNeededBoolean: true should appear in timing string."""
        resource = {
            "resourceType": "MedicationRequest",
            "id": "medr-prn",
            "status": "active",
            "medicationCodeableConcept": {"coding": [{"code": "X"}]},
            "dosageInstruction": [
                {
                    "asNeededBoolean": True,
                    "timing": {
                        "repeat": {"frequency": 1, "period": 6, "periodUnit": "h"}
                    },
                }
            ],
        }
        med = parse_medication_request(resource)
        timing = med.dosage[0].timing
        assert timing is not None
        assert "needed" in timing.lower()

    def test_medication_statement_authored_on_fallback_chain(self):
        """authored_on: dateAsserted > effectiveDateTime > meta.lastUpdated."""
        # Only meta.lastUpdated present
        stmt = {
            "resourceType": "MedicationStatement",
            "id": "meds-meta",
            "status": "active",
            "medicationCodeableConcept": {"coding": [{"code": "X"}]},
            "meta": {"lastUpdated": "2024-05-01T00:00:00Z"},
        }
        med = parse_medication_statement(stmt)
        assert med.authored_on == "2024-05-01T00:00:00Z"

    def test_medication_statement_effective_datetime_before_meta(self):
        """effectiveDateTime should be preferred over meta.lastUpdated."""
        stmt = {
            "resourceType": "MedicationStatement",
            "id": "meds-eff",
            "status": "active",
            "medicationCodeableConcept": {"coding": [{"code": "X"}]},
            "effectiveDateTime": "2024-03-15",
            "meta": {"lastUpdated": "2024-05-01T00:00:00Z"},
        }
        med = parse_medication_statement(stmt)
        assert med.authored_on == "2024-03-15"

    def test_medication_reason_codes(self):
        resource = {
            "resourceType": "MedicationRequest",
            "id": "medr-reason",
            "status": "active",
            "medicationCodeableConcept": {"coding": [{"code": "X"}]},
            "reasonCode": [
                {
                    "coding": [
                        {"system": "http://snomed.info/sct", "code": "44054006", "display": "Diabetes mellitus type 2"}
                    ]
                }
            ],
        }
        med = parse_medication_request(resource)
        assert len(med.reason) == 1
        assert med.reason[0].display == "Diabetes mellitus type 2"
        assert med.reason[0].code == "44054006"


# ===========================================================================
# Observation extras
# ===========================================================================


class TestObservationExtras:
    def test_value_codeable_concept(self):
        """valueCodeableConcept should populate value_string via coding display."""
        resource = {
            "resourceType": "Observation",
            "id": "obs-cc",
            "status": "final",
            "code": {"coding": [{"code": "some-code"}]},
            "valueCodeableConcept": {
                "coding": [{"system": "http://snomed.info/sct", "code": "373066001", "display": "Yes"}]
            },
        }
        vital = parse_observation(resource)
        assert vital.value_string == "Yes"
        assert vital.value is None

    def test_value_quantity_integer(self):
        """Integer valueQuantity values should be cast to float."""
        resource = {
            "resourceType": "Observation",
            "id": "obs-int",
            "status": "final",
            "code": {"coding": [{"code": "heart-rate"}]},
            "effectiveDateTime": "2024-01-01",
            "valueQuantity": {"value": 72, "unit": "bpm"},
        }
        vital = parse_observation(resource)
        assert vital.value == 72.0
        assert isinstance(vital.value, float)
        assert vital.unit == "bpm"

    def test_component_value_string(self):
        """Component with valueString should populate value_string, not value."""
        resource = {
            "resourceType": "Observation",
            "id": "obs-comp-str",
            "status": "final",
            "code": {"coding": [{"code": "panel"}]},
            "component": [
                {
                    "code": {"coding": [{"code": "comp-1", "display": "Interpretation"}]},
                    "valueString": "Normal",
                }
            ],
        }
        vital = parse_observation(resource)
        assert len(vital.components) == 1
        assert vital.components[0].value_string == "Normal"
        assert vital.components[0].value is None


# ===========================================================================
# Encounter extras
# ===========================================================================


class TestEncounterExtras:
    def test_participant_extracted(self):
        resource = {
            "resourceType": "Encounter",
            "id": "enc-part",
            "status": "finished",
            "participant": [
                {"individual": {"display": "Dr. House", "reference": "Practitioner/123"}}
            ],
        }
        enc = parse_encounter(resource)
        assert enc.participant == "Dr. House"

    def test_participant_falls_back_to_reference(self):
        """If individual has no display, use the reference string."""
        resource = {
            "resourceType": "Encounter",
            "id": "enc-part-ref",
            "status": "finished",
            "participant": [
                {"individual": {"reference": "Practitioner/456"}}
            ],
        }
        enc = parse_encounter(resource)
        assert enc.participant == "Practitioner/456"

    def test_diagnosis_display_preferred_over_reference(self):
        resource = {
            "resourceType": "Encounter",
            "id": "enc-diag",
            "status": "finished",
            "diagnosis": [
                {
                    "condition": {
                        "reference": "Condition/cond-001",
                        "display": "Type 2 Diabetes",
                    }
                }
            ],
        }
        enc = parse_encounter(resource)
        assert enc.diagnosis == ["Type 2 Diabetes"]

    def test_diagnosis_reference_when_no_display(self):
        resource = {
            "resourceType": "Encounter",
            "id": "enc-diag-ref",
            "status": "finished",
            "diagnosis": [
                {"condition": {"reference": "Condition/cond-999"}}
            ],
        }
        enc = parse_encounter(resource)
        assert enc.diagnosis == ["Condition/cond-999"]

    def test_encounter_class_code_only(self):
        """When display is absent, raw code should be used."""
        resource = {
            "resourceType": "Encounter",
            "id": "enc-cls",
            "status": "finished",
            "class": {"code": "IMP"},
        }
        enc = parse_encounter(resource)
        assert enc.encounter_class == "IMP"

    def test_no_participant(self):
        resource = {
            "resourceType": "Encounter",
            "id": "enc-no-part",
            "status": "finished",
        }
        enc = parse_encounter(resource)
        assert enc.participant is None

    def test_multiple_diagnoses(self):
        resource = {
            "resourceType": "Encounter",
            "id": "enc-multi-diag",
            "status": "finished",
            "diagnosis": [
                {"condition": {"reference": "Condition/1", "display": "Hypertension"}},
                {"condition": {"reference": "Condition/2", "display": "Obesity"}},
            ],
        }
        enc = parse_encounter(resource)
        assert enc.diagnosis == ["Hypertension", "Obesity"]