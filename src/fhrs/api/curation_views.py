"""Read-only curation queue projections for the web workbench."""

import json

from sqlalchemy import select
from sqlalchemy.orm import Session

from fhrs.api.discovery import detailed_sample_payload, get_sample, sample_payload, search_samples
from fhrs.core.models import CurationEvent, Visibility
from fhrs.curation.sanity import scan_sample


def decode_rationale(value: str) -> dict:
    try:
        decoded = json.loads(value)
    except (json.JSONDecodeError, TypeError):
        return {"legacy": value}
    return decoded if isinstance(decoded, dict) else {"value": decoded}


def event_payload(event: CurationEvent) -> dict:
    return {
        "id": event.id,
        "action": event.action,
        "status": event.status,
        "actor": event.actor,
        "rationale": decode_rationale(event.rationale),
        "created_at": event.created_at.isoformat(),
        "resolved_at": event.resolved_at.isoformat() if event.resolved_at else None,
    }


def queue_payload(session: Session, *, limit: int, offset: int) -> dict:
    total, samples = search_samples(
        session,
        visibility=Visibility.curation.value,
        limit=limit,
        offset=offset,
    )
    hits = []
    for sample in samples:
        latest = session.scalar(
            select(CurationEvent)
            .where(CurationEvent.sample_id == sample.id)
            .order_by(CurationEvent.id.desc())
            .limit(1)
        )
        hits.append(
            sample_payload(sample)
            | {
                "findings": [finding.as_dict() for finding in scan_sample(sample)],
                "latest_event": event_payload(latest) if latest else None,
            }
        )
    return {"total": total, "hits": hits}


def curation_detail_payload(session: Session, accession: str) -> dict | None:
    sample = get_sample(session, accession, visibility=Visibility.curation.value)
    if sample is None:
        return None
    events = session.scalars(
        select(CurationEvent).where(CurationEvent.sample_id == sample.id).order_by(CurationEvent.id)
    ).all()
    return detailed_sample_payload(session, sample) | {
        "findings": [finding.as_dict() for finding in scan_sample(sample)],
        "curation_events": [event_payload(event) for event in events],
    }
