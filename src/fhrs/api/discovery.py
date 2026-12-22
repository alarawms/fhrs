"""Read-only sample discovery queries and serializers."""

from collections.abc import Callable

from sqlalchemy import Select, func, or_, select, union
from sqlalchemy.orm import Session

from fhrs.core.models import (
    MergeEvent,
    Sample,
    SampleAlias,
    SampleAttribute,
    SourceEvent,
    Study,
    Visibility,
)

SORT_COLUMNS: dict[str, Callable] = {
    "accession": Sample.canonical_accession,
    "scientific_name": Sample.scientific_name,
    "center_name": Sample.center_name,
    "collection_date": Sample.collection_date,
    "created_at": Sample.created_at,
}


def _escaped_like(value: str) -> str:
    escaped = value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def _query(
    *,
    q: str | None,
    tier: str | None,
    content_bucket: str | None,
    has_coords: bool | None,
    marine_eez: bool | None,
    study_linked: bool | None,
    visibility: str = Visibility.public.value,
) -> Select:
    stmt = select(Sample).outerjoin(Sample.study).where(Sample.visibility == visibility)
    if q and q.strip():
        pattern = _escaped_like(q.strip())
        alias_match = select(SampleAlias.id).where(
            SampleAlias.sample_id == Sample.id,
            SampleAlias.accession.ilike(pattern, escape="\\"),
        )
        stmt = stmt.where(
            or_(
                Sample.canonical_accession.ilike(pattern, escape="\\"),
                Sample.scientific_name.ilike(pattern, escape="\\"),
                Sample.center_name.ilike(pattern, escape="\\"),
                Sample.country_raw.ilike(pattern, escape="\\"),
                Sample.checklist_id.ilike(pattern, escape="\\"),
                Study.accession.ilike(pattern, escape="\\"),
                Study.title.ilike(pattern, escape="\\"),
                alias_match.exists(),
            )
        )
    if tier is not None:
        stmt = stmt.where(Sample.tier == tier)
    if content_bucket is not None:
        stmt = stmt.where(Sample.content_bucket == content_bucket)
    if has_coords is not None:
        condition = Sample.lat.is_not(None) & Sample.lon.is_not(None)
        stmt = stmt.where(condition if has_coords else ~condition)
    if marine_eez is not None:
        stmt = stmt.where(Sample.marine_eez.is_(marine_eez))
    if study_linked is not None:
        stmt = stmt.where(
            Sample.study_id.is_not(None) if study_linked else Sample.study_id.is_(None)
        )
    return stmt


def search_samples(
    session: Session,
    *,
    q: str | None = None,
    tier: str | None = None,
    content_bucket: str | None = None,
    has_coords: bool | None = None,
    marine_eez: bool | None = None,
    study_linked: bool | None = None,
    sort: str = "accession",
    order: str = "asc",
    limit: int = 20,
    offset: int = 0,
    visibility: str = Visibility.public.value,
) -> tuple[int, list[Sample]]:
    base = _query(
        q=q,
        tier=tier,
        content_bucket=content_bucket,
        has_coords=has_coords,
        marine_eez=marine_eez,
        study_linked=study_linked,
        visibility=visibility,
    )
    total = session.scalar(select(func.count()).select_from(base.subquery())) or 0
    column = SORT_COLUMNS[sort]
    ordering = column.asc() if order == "asc" else column.desc()
    rows = session.scalars(
        base.order_by(ordering, Sample.canonical_accession).limit(limit).offset(offset)
    ).all()
    return total, rows


def get_sample(session: Session, accession: str, *, visibility: str) -> Sample | None:
    alias_match = select(SampleAlias.id).where(
        SampleAlias.sample_id == Sample.id, SampleAlias.accession == accession
    )
    return session.scalar(
        select(Sample).where(
            Sample.visibility == visibility,
            or_(Sample.canonical_accession == accession, alias_match.exists()),
        )
    )


def sample_payload(sample: Sample, *, detailed: bool = False) -> dict:
    payload = {
        "accession": sample.canonical_accession,
        "tier": sample.tier,
        "content_bucket": sample.content_bucket,
        "scientific_name": sample.scientific_name,
        "center_name": sample.center_name,
        "country_raw": sample.country_raw,
        "checklist_id": sample.checklist_id,
        "library_strategy": sample.library_strategy,
        "lat": sample.lat,
        "lon": sample.lon,
        "collection_date": sample.collection_date,
        "marine_eez": sample.marine_eez,
        "study_linked": sample.study_id is not None,
        "study_accession": sample.study.accession if sample.study else None,
        "study_title": sample.study.title if sample.study else None,
    }
    if detailed:
        payload.update(
            {
                "study": (
                    {"accession": sample.study.accession, "title": sample.study.title}
                    if sample.study
                    else None
                ),
                "aliases": [
                    {"accession": alias.accession, "source": alias.source}
                    for alias in sorted(sample.aliases, key=lambda row: row.accession)
                ],
                "evidence": sample.evidence or [],
                "needs_geo_curation": sample.needs_geo_curation,
                "created_at": sample.created_at.isoformat(),
                "updated_at": sample.updated_at.isoformat(),
            }
        )
    return payload


def detailed_sample_payload(session: Session, sample: Sample) -> dict:
    payload = sample_payload(sample, detailed=True)
    event_ids = union(
        select(SampleAttribute.event_id).where(
            SampleAttribute.sample_id == sample.id, SampleAttribute.event_id.is_not(None)
        ),
        select(MergeEvent.event_id).where(
            MergeEvent.canonical_sample_id == sample.id, MergeEvent.event_id.is_not(None)
        ),
        select(SourceEvent.id).where(
            SourceEvent.accession.in_(
                select(SampleAlias.accession).where(SampleAlias.sample_id == sample.id)
            )
        ),
    )
    events = session.scalars(
        select(SourceEvent).where(SourceEvent.id.in_(event_ids)).order_by(SourceEvent.id)
    ).all()
    attributes = session.scalars(
        select(SampleAttribute)
        .where(SampleAttribute.sample_id == sample.id)
        .order_by(SampleAttribute.key)
    ).all()
    payload["source_events"] = [
        {
            "id": event.id,
            "source": event.source,
            "accession": event.accession,
            "fetched_at": event.fetched_at.isoformat(),
            "payload_sha256": event.payload_sha256,
        }
        for event in events
    ]
    payload["attributes"] = [
        {
            "key": attribute.key,
            "value": attribute.value,
            "source": attribute.source,
            "event_id": attribute.event_id,
        }
        for attribute in attributes
    ]
    return payload
