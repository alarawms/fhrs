"""Agent proposals are audited and never applied without human resolution."""

import json

from sqlalchemy import select

from fhrs.core.models import Sample
from fhrs.curation.agent import review_sample
from fhrs.curation.openai import AgentFinding, AgentProposal, ReviewResult
from fhrs.curation.policy import AllowedAction
from fhrs.curation.service import resolve


def proposal(action=AllowedAction.APPROVE_GEO):
    values = {
        "action": action,
        "confidence": 0.9,
        "assessment": "pass",
        "rationale": "Institution evidence supports the proposal.",
        "findings": [
            {"field": "center_name", "severity": "info", "message": "Institution present."}
        ],
    }
    if action is AllowedAction.HIDE:
        values["findings"] = [AgentFinding(**values["findings"][0])]
        return AgentProposal.model_construct(**values)
    return AgentProposal(**values)


class FakeReviewer:
    def __init__(self, action=AllowedAction.APPROVE_GEO):
        self.action = action

    def review(self, context):
        return ReviewResult(proposal(self.action), "resp_fake", "gpt-test", "fhrs-curation-v1")


def curation_sample(session):
    return session.scalar(select(Sample).where(Sample.canonical_accession == "SAMEA3330001"))


def test_valid_review_stays_open_until_human_resolution(session, corpus):
    sample = curation_sample(session)
    event = review_sample(session, sample, FakeReviewer())
    assert event.status == "open"
    assert event.actor == "agent:gpt-test"
    assert sample.visibility == "curation"
    audit = json.loads(event.rationale)
    assert audit["response_id"] == "resp_fake"
    assert audit["guard_violations"] == []
    assert audit["proposal"]["action"] == "approve_geo"

    resolve(session, event, sample, approved=True)
    assert sample.visibility == "public"
    assert event.status == "applied"


def test_deterministic_error_blocks_agent_approval(session, corpus):
    sample = curation_sample(session)
    sample.lat = 21.5
    sample.lon = None
    event = review_sample(session, sample, FakeReviewer())
    assert event.status == "rejected"
    assert sample.visibility == "curation"
    assert any(
        "deterministic" in violation
        for violation in json.loads(event.rationale)["guard_violations"]
    )


def test_tier_a_cannot_be_geo_approved(session, corpus):
    sample = session.scalar(select(Sample).where(Sample.canonical_accession == "SAMEA1110001"))
    event = review_sample(session, sample, FakeReviewer())
    assert event.status == "rejected"
    assert sample.visibility == "public"
    assert json.loads(event.rationale)["guard_violations"]


def test_malformed_reviewer_cannot_make_agent_hide(session, corpus):
    sample = session.scalar(select(Sample).where(Sample.canonical_accession == "SAMEA1110001"))
    event = review_sample(session, sample, FakeReviewer(AllowedAction.HIDE))
    assert event.status == "rejected"
    assert sample.visibility == "public"
    assert any("human" in item for item in json.loads(event.rationale)["guard_violations"])


def test_human_resolution_rechecks_guards_after_sample_state_changes(session, corpus):
    import pytest

    from fhrs.curation.service import PolicyViolation

    sample = curation_sample(session)
    event = review_sample(session, sample, FakeReviewer())
    sample.visibility = "public"
    with pytest.raises(PolicyViolation):
        resolve(session, event, sample, approved=True)
    assert event.status == "open"
