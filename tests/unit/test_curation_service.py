"""Curation service end to end (N8): LLM-actor proposals pass through the same code
guards as humans; the transition applies only when guards pass."""

import pytest
from sqlalchemy import select

from fhrs.core.models import Sample
from fhrs.curation.policy import ActorKind, AllowedAction
from fhrs.curation.service import PolicyViolation, effective_state, propose


def _curation_sample(session):
    return session.scalar(
        # SAMD3330001's canonical form (N3 cross-archive identity)
        select(Sample).where(Sample.canonical_accession == "SAMEA3330001")
    )


def test_agent_geo_approval_follows_the_guard(session, corpus):
    sample = _curation_sample(session)
    event = propose(
        session,
        sample,
        AllowedAction.APPROVE_GEO,
        actor="geo-agent",
        actor_kind=ActorKind.AGENT,
        rationale="institution evidence matches a national university",
    )
    assert event.status == "applied"
    # Overlays, not mutations: the original row is frozen; the correction lives
    # in the event and is computed at read time.
    assert sample.visibility == "curation"
    assert effective_state(session, sample) == ("public", False)


def test_agent_cannot_hide(session, corpus):
    sample = session.scalar(select(Sample).where(Sample.canonical_accession == "SAMEA1110001"))
    with pytest.raises(PolicyViolation) as exc:
        propose(
            session,
            sample,
            AllowedAction.HIDE,
            actor="geo-agent",
            actor_kind=ActorKind.AGENT,
        )
    assert any("human" in v for v in exc.value.violations)
    assert sample.visibility == "public"


def test_geo_approval_rejected_for_tier_a(session, corpus):
    sample = session.scalar(select(Sample).where(Sample.canonical_accession == "SAMEA1110001"))
    with pytest.raises(PolicyViolation):
        propose(
            session,
            sample,
            AllowedAction.APPROVE_GEO,
            actor="curator",
            actor_kind=ActorKind.HUMAN,
        )
