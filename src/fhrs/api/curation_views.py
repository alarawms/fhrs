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
    # Batch the latest-event lookup: one query for the whole page instead of
    # one per sample (N+1). Events are sparse, so fetching all events for the
    # page's samples and keeping the highest id per sample is cheaper than N
    # indexed lookups and identical in result (order_by id desc, limit 1).
    sample_ids = [s.id for s in samples]
    latest_by_sample: dict[int, CurationEvent] = {}
    if sample_ids:
        events = session.scalars(
            select(CurationEvent)
            .where(CurationEvent.sample_id.in_(sample_ids))
            .order_by(CurationEvent.id)
        ).all()
        for ev in events:
            latest_by_sample[ev.sample_id] = ev  # ascending id → last write wins
    hits = []
    for sample in samples:
        latest = latest_by_sample.get(sample.id)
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
