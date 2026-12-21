"""fhrs-stats build: compute every aggregate once, from canonical records only, and
store it as a StatsSnapshot plus a numbers.json artifact. The API, web UI, reports
and papers consume the snapshot — nothing else computes aggregates (N6).
"""

import json
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import case, func, literal, select
from sqlalchemy.orm import Session

from fhrs.core.models import (
    MergeEvent,
    Sample,
    SampleAlias,
    SourceEvent,
    StatsSnapshot,
    UnmappedChecklist,
    Visibility,
)
from fhrs.rules.geo import GeoContext, match_institution


def compute_payload(session: Session, country_code: str, geo: GeoContext | None = None) -> dict:
    """Aggregates over canonical samples only (dedup folds aliases into one row, N3).
    Curation-scope rows are reported separately, never mixed into public counts.
    Institution origin uses the country profile's matcher (rules.geo); without a geo
    context nothing is labelled national.
    """
    public = [Visibility.public.value]
    curation = [Visibility.curation.value]

    def count(vis: list[str]) -> int:
        return (
            session.scalar(
                select(func.count()).select_from(Sample).where(Sample.visibility.in_(vis))
            )
            or 0
        )

    by_tier = dict(
        session.execute(
            select(Sample.tier, func.count())
            .where(Sample.visibility.in_(public + curation))
            .group_by(Sample.tier)
        ).all()
    )
    by_bucket = {
        bucket: n
        for bucket, n in session.execute(
            select(
                case(
                    (Sample.content_bucket.is_not(None), Sample.content_bucket),
                    # checklist present but missing from the registry (loud queue, N5)
                    (Sample.checklist_id.is_not(None), literal("unmapped")),
                    else_=literal("no_checklist"),
                ),
                func.count(),
            )
            .where(Sample.visibility.in_(public))
            .group_by(Sample.content_bucket, Sample.checklist_id.is_not(None))
        ).all()
    }
    with_coords = (
        session.scalar(
            select(func.count())
            .select_from(Sample)
            .where(Sample.visibility.in_(public), Sample.lat.is_not(None), Sample.lon.is_not(None))
        )
        or 0
    )
    with_date = (
        session.scalar(
            select(func.count())
            .select_from(Sample)
            .where(Sample.visibility.in_(public), Sample.collection_date.is_not(None))
        )
        or 0
    )
    marine = (
        session.scalar(
            select(func.count())
            .select_from(Sample)
            .where(Sample.visibility.in_(public), Sample.marine_eez.is_(True))
        )
        or 0
    )
    studies = (
        session.scalar(
            select(func.count(func.distinct(Sample.study_id))).where(
                Sample.visibility.in_(public), Sample.study_id.is_not(None)
            )
        )
        or 0
    )
    dropped = (
        session.scalar(
            select(func.count()).select_from(SourceEvent).where(SourceEvent.tier.is_(None))
        )
        or 0
    )
    events = session.scalar(select(func.count()).select_from(SourceEvent)) or 0
    unmapped = [
        {"checklist_id": row.checklist_id, "occurrences": row.occurrences}
        for row in session.scalars(select(UnmappedChecklist)).all()
    ]

    n_public, n_curation = count(public), count(curation)

    # --- Paper/analysis dimensions (still one read model, N6) ---------------------
    fair_ready = (
        session.scalar(
            select(func.count())
            .select_from(Sample)
            .where(
                Sample.visibility.in_(public),
                Sample.checklist_id.is_not(None),
                Sample.collection_date.is_not(None),
                Sample.lat.is_not(None),
                Sample.lon.is_not(None),
            )
        )
        or 0
    )
    study_less = (
        session.scalar(
            select(func.count())
            .select_from(Sample)
            .where(Sample.visibility.in_(public), Sample.study_id.is_(None))
        )
        or 0
    )
    by_strategy = dict(
        session.execute(
            select(Sample.library_strategy, func.count())
            .where(Sample.visibility.in_(public), Sample.library_strategy.is_not(None))
            .group_by(Sample.library_strategy)
        ).all()
    )
    dedup = {
        "aliases": session.scalar(select(func.count()).select_from(SampleAlias)) or 0,
        "merge_events": session.scalar(select(func.count()).select_from(MergeEvent)) or 0,
    }

    def is_national(name: str | None) -> bool:
        return geo is not None and match_institution(name, geo) is not None

    center_rows = session.execute(
        select(Sample.center_name, func.count())
        .where(Sample.visibility.in_(public))
        .group_by(Sample.center_name)
    ).all()
    top_centers = sorted(
        ((name, n) for name, n in center_rows if name), key=lambda r: (-r[1], r[0])
    )[:10]
    institutions = {
        "top": [
            {"center_name": name, "samples": n, "national": is_national(name)}
            for name, n in top_centers
        ],
        "national_public_samples": sum(n for name, n in center_rows if is_national(name)),
    }
    path_rows = session.execute(
        select(Sample.center_name, func.count())
        .where(Sample.visibility.in_(public), Sample.content_bucket == "pathogen")
        .group_by(Sample.center_name)
    ).all()
    path_top = sorted(((name, n) for name, n in path_rows if name), key=lambda r: (-r[1], r[0]))[:5]
    pathogen = {
        "total": sum(n for _, n in path_rows),
        "national": sum(n for name, n in path_rows if is_national(name)),
        "other": sum(n for name, n in path_rows if not is_national(name)),
        "top": [
            {"center_name": name, "samples": n, "national": is_national(name)}
            for name, n in path_top
        ],
    }
    # First-seen growth: local created_at of public canonical samples, bucketed in
    # Python for SQLite/Postgres parity. This is catalogue growth, NOT archive
    # submission history (FHRS stores no per-archive source dates).
    created = session.scalars(select(Sample.created_at).where(Sample.visibility.in_(public))).all()
    first_seen_growth = [[month, n] for month, n in sorted(Counter(c.strftime("%Y-%m") for c in created).items())]

    return {
        "country_code": country_code,
        "built_at": datetime.now(UTC).isoformat(),
        "samples": {
            "total": n_public + n_curation,
            "public": n_public,
            "in_curation": n_curation,
            "by_tier": {t: by_tier.get(t, 0) for t in ("A", "B", "C")},
            "by_content_type": by_bucket,
            "with_coordinates": with_coords,
            "with_collection_date": with_date,
            "marine_eez": marine,
            "fair_ready": fair_ready,
            "study_less": study_less,
            "by_library_strategy": by_strategy,
        },
        "studies": studies,
        "source_events": events,
        "dropped_out_of_scope": dropped,
        "unmapped_checklists": sorted(unmapped, key=lambda r: -r["occurrences"]),
        "dedup": dedup,
        "institutions": institutions,
        "pathogen": pathogen,
        "first_seen_growth": first_seen_growth,
    }


def build_snapshot(
    session: Session,
    country_code: str,
    numbers_out: Path | None = None,
    geo: GeoContext | None = None,
) -> dict:
    payload = compute_payload(session, country_code, geo=geo)
    session.add(StatsSnapshot(country_code=country_code, payload=payload))
    session.flush()
    if numbers_out is not None:
        numbers_out.parent.mkdir(parents=True, exist_ok=True)
        numbers_out.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return payload


def latest_snapshot(session: Session, country_code: str) -> StatsSnapshot | None:
    return session.scalar(
        select(StatsSnapshot)
        .where(StatsSnapshot.country_code == country_code)
        .order_by(StatsSnapshot.id.desc())
        .limit(1)
    )
