"""Deterministic curation sanity checks."""

from datetime import date

from fhrs.core.models import Sample
from fhrs.curation.sanity import scan_sample

TODAY = date(2026, 12, 22)


def make_sample(**overrides):
    values = {
        "canonical_accession": "SAMD3330001",
        "tier": "C",
        "visibility": "curation",
        "needs_geo_curation": True,
        "evidence": [{"rule": "institution", "matched": "King Abdulaziz University"}],
        "checklist_id": "MIMARKS.survey.soil.6.0",
        "content_bucket": "soil",
        "lat": 21.5,
        "lon": 39.2,
        "collection_date": "2024-01-30",
        "scientific_name": "soil metagenome",
        "center_name": "King Abdulaziz University",
        "study_id": 1,
    }
    values.update(overrides)
    return Sample(**values)


def test_clean_tier_c_record_has_no_warning_or_error():
    findings = scan_sample(make_sample(), today=TODAY)
    assert [finding for finding in findings if finding.severity != "info"] == []


def test_half_missing_and_out_of_range_coordinates_are_errors():
    half = scan_sample(make_sample(lat=None), today=TODAY)
    assert any(finding.field == "coordinates" and finding.severity == "error" for finding in half)
    outside = scan_sample(make_sample(lat=95), today=TODAY)
    assert any(
        finding.field == "coordinates" and finding.severity == "error" for finding in outside
    )


def test_invalid_and_future_full_dates_are_errors():
    invalid = scan_sample(make_sample(collection_date="2024-02-30"), today=TODAY)
    assert any(
        finding.field == "collection_date" and finding.severity == "error" for finding in invalid
    )
    future = scan_sample(make_sample(collection_date="2099-01-01"), today=TODAY)
    assert any(
        finding.field == "collection_date" and finding.severity == "error" for finding in future
    )


def test_tier_c_requires_institution_evidence():
    findings = scan_sample(make_sample(evidence=[]), today=TODAY)
    assert any(finding.field == "evidence" and finding.severity == "error" for finding in findings)


def test_missing_checklist_is_a_warning():
    findings = scan_sample(make_sample(checklist_id=None, content_bucket=None), today=TODAY)
    assert any(
        finding.field == "checklist_id" and finding.severity == "warning" for finding in findings
    )
