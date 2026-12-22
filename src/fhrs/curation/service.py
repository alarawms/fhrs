"""Curation service: validate → persist proposal → apply transition. The guard check
(N8) runs identically for human and LLM actors; a failing proposal is rejected with
its violations, never queued.
"""

from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from fhrs.core.models import CurationEvent, Sample
from fhrs.curation.policy import (
    TRANSITIONS,
    ActorKind,
    AllowedAction,
    SampleContext,
    check,
)


class PolicyViolation(Exception):
    def __init__(self, violations: list[str]):
        self.violations = violations
        super().__init__("guard violations: " + "; ".join(violations))


def effective_state(session: Session, sample: Sample) -> tuple[str, bool]:
    """Original columns plus every applied overlay event, layered in resolution
    order.

    Corrections are overlays, never mutations of the original data (owner
    directive): the sample row keeps its ingested state forever, and applied
    curation events layer transitions on top at read time. Multiple overlays
    accumulate (approve → hide ends hidden, not public).
    """
    events = session.scalars(
        select(CurationEvent)
        .where(
            CurationEvent.sample_id == sample.id,
            CurationEvent.status == "applied",
        )
        .order_by(CurationEvent.resolved_at.asc(), CurationEvent.id.asc())
    ).all()
    visibility, needs = sample.visibility, sample.needs_geo_curation
    for event in events:
        new_visibility, new_needs = TRANSITIONS[AllowedAction(event.action)]
        if new_visibility is not None:
            visibility = new_visibility
        if new_needs is not None:
            needs = new_needs
    return visibility, needs


def _context(session: Session, sample: Sample) -> SampleContext:
    rules = frozenset(e.get("rule", "") for e in (sample.evidence or []))
    visibility, needs = effective_state(session, sample)
    return SampleContext(
        tier=sample.tier,
        visibility=visibility,
        needs_geo_curation=needs,
        evidence_rules=rules,
    )


def propose(
    session: Session,
    sample: Sample,
    action: AllowedAction,
    *,
    actor: str,
    actor_kind: ActorKind = ActorKind.HUMAN,
    rationale: str = "",
    apply: bool = True,
) -> CurationEvent:
    violations = check(action, _context(session, sample), actor_kind)
    if violations:
        raise PolicyViolation(violations)
    event = CurationEvent(
        sample_id=sample.id, action=action.value, actor=actor, rationale=rationale
    )
    session.add(event)
    session.flush()
    if apply:
        resolve(session, event, sample, approved=True)
    return event


def resolve(session: Session, event: CurationEvent, sample: Sample, *, approved: bool) -> None:
    """Record a proposal's resolution. Overlays, not mutations (owner directive):
    the sample row keeps its original ingested state forever — the event itself
    is the correction, applied at read time by effective_state(). `sample` is
    accepted for call-site compatibility and intentionally unused."""
    event.status = "applied" if approved else "rejected"
    event.resolved_at = datetime.now(UTC)
