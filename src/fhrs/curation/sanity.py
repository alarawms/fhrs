"""Deterministic metadata findings; model review never replaces these checks."""

from dataclasses import asdict, dataclass
from datetime import date, datetime
from typing import Literal

from fhrs.core.models import Sample

Severity = Literal["info", "warning", "error"]


@dataclass(frozen=True)
class SanityFinding:
    field: str
    severity: Severity
    message: str

    def as_dict(self) -> dict:
        return asdict(self)


def scan_sample(sample: Sample, *, today: date | None = None) -> list[SanityFinding]:
    today = today or date.today()
    findings: list[SanityFinding] = []

    if (sample.lat is None) != (sample.lon is None):
        findings.append(
            SanityFinding("coordinates", "error", "Latitude and longitude must both be present.")
        )
    elif sample.lat is None:
        findings.append(SanityFinding("coordinates", "warning", "Coordinates are missing."))
    elif not (-90 <= sample.lat <= 90 and -180 <= sample.lon <= 180):
        findings.append(
            SanityFinding("coordinates", "error", "Coordinates are outside WGS84 ranges.")
        )

    if not sample.collection_date:
        findings.append(SanityFinding("collection_date", "warning", "Collection date is missing."))
    else:
        try:
            collected = datetime.strptime(sample.collection_date, "%Y-%m-%d").date()
            if collected > today:
                findings.append(
                    SanityFinding("collection_date", "error", "Collection date is in the future.")
                )
        except ValueError:
            if len(sample.collection_date) == 10:
                findings.append(
                    SanityFinding("collection_date", "error", "Full collection date is invalid.")
                )

    if not sample.scientific_name:
        findings.append(SanityFinding("scientific_name", "warning", "Scientific name is missing."))
    if not sample.center_name:
        findings.append(SanityFinding("center_name", "warning", "Center name is missing."))
    if not sample.checklist_id:
        findings.append(SanityFinding("checklist_id", "warning", "Checklist is missing."))
    elif not sample.content_bucket:
        findings.append(
            SanityFinding("content_bucket", "warning", "Checklist has no registry content bucket.")
        )

    if sample.tier == "C":
        rules = {item.get("rule") for item in (sample.evidence or [])}
        if not rules.intersection({"institution", "institution_hint_only"}):
            findings.append(
                SanityFinding("evidence", "error", "Tier C requires national institution evidence.")
            )
    if sample.study_id is None:
        findings.append(SanityFinding("study", "info", "No study is linked to this sample."))
    return findings
