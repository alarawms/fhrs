"""Evidence-bound agent review; only humans apply the resulting open proposal."""

import json
from datetime import UTC, datetime

from sqlalchemy.orm import Session

from fhrs.core.models import CurationEvent, Sample
from fhrs.curation.openai import ReviewResult
from fhrs.curation.policy import ActorKind, AllowedAction, check
from fhrs.curation.sanity import scan_sample
from fhrs.curation.service import sample_context


def build_review_context(sample: Sample) -> dict:
    deterministic = [finding.as_dict() for finding in scan_sample(sample)]
    return {
        "record": {
            "accession": sample.canonical_accession,
            "aliases": [alias.accession for alias in sample.aliases],
            "tier": sample.tier,
            "visibility": sample.visibility,
            "country_raw": sample.country_raw,
            "coordinates": {"lat": sample.lat, "lon": sample.lon},
            "collection_date": sample.collection_date,
            "scientific_name": sample.scientific_name,
            "center_name": sample.center_name,
            "study": (
                {"accession": sample.study.accession, "title": sample.study.title}
                if sample.study
                else None
            ),
            "checklist_id": sample.checklist_id,
            "content_bucket": sample.content_bucket,
            "library_strategy": sample.library_strategy,
            "evidence": sample.evidence or [],
        },
        "deterministic_findings": deterministic,
    }


def review_sample(session: Session, sample: Sample, reviewer) -> CurationEvent:
    context = build_review_context(sample)
    result: ReviewResult = reviewer.review(context)
    proposal = result.proposal
    violations = check(proposal.action, sample_context(sample), ActorKind.AGENT)
    deterministic_errors = [
        finding for finding in context["deterministic_findings"] if finding["severity"] == "error"
    ]
    if deterministic_errors and proposal.action is AllowedAction.APPROVE_GEO:
        violations.append("deterministic errors block agent geo-approval")
    supplied_fields = set(context["record"])
    cited_fields = [
        finding.field if hasattr(finding, "field") else finding.get("field", "")
        for finding in proposal.findings
    ]
    invalid_citations = [field for field in cited_fields if field not in supplied_fields]
    if invalid_citations:
        violations.append(
            "findings cite fields outside the supplied record: " + ", ".join(invalid_citations)
        )

    rejected = bool(violations)
    audit = {
        "prompt_version": result.prompt_version,
        "model": result.model,
        "response_id": result.response_id,
        "proposal": proposal.model_dump(mode="json"),
        "deterministic_findings": context["deterministic_findings"],
        "guard_violations": violations,
    }
    event = CurationEvent(
        sample_id=sample.id,
        action=proposal.action.value,
        status="rejected" if rejected else "open",
        actor=f"agent:{result.model}"[:64],
        rationale=json.dumps(audit, ensure_ascii=False),
        resolved_at=datetime.now(UTC) if rejected else None,
    )
    session.add(event)
    session.flush()
    return event
