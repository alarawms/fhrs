"""HTTP curation surface (N8 over HTTP): the queue exposes curation samples only,
proposals from agent actors pass through the same code guards as humans, the audit
log records every proposal, and open proposals resolve through the service."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select

from fhrs.api.main import create_app
from fhrs.core.config import Settings
from fhrs.core.db import init_schema, session_scope
from fhrs.core.models import Sample

TIER_C_ACCESSION = "SAMEA3330001"  # fixture corpus: tier C, institution evidence
TIER_A_ACCESSION = "SAMEA1110001"  # fixture corpus: tier A, public


@pytest.fixture()
def api(tmp_path, geo, registry):
    db = tmp_path / "curation-api.db"
    payload_dir = tmp_path / "payloads"
    settings = Settings(
        country_code="SA",
        database_url=f"sqlite:///{db}",
        payload_dir=payload_dir,
        numbers_out=tmp_path / "numbers.json",
    )
    engine = create_engine(settings.database_url)
    init_schema(engine)
    with session_scope(engine) as session:
        from conftest import FIXTURE_ORDER, FIXTURES_DIR

        from fhrs.harvest.ingest import ingest_bytes

        for name, source in FIXTURE_ORDER:
            ingest_bytes(
                session,
                (FIXTURES_DIR / name).read_bytes(),
                source,
                geo=geo,
                registry=registry,
                payload_root=payload_dir,
            )
    engine.dispose()
    return TestClient(create_app(settings)), settings


def _sample_id(settings, accession: str) -> int | None:
    engine = create_engine(settings.database_url)
    with session_scope(engine) as session:
        row = session.scalar(
            select(Sample).where(Sample.canonical_accession == accession)
        )
        return row.id if row else None
    engine.dispose()


def test_queue_lists_curation_samples_only(api):
    client, _ = api
    body = client.get("/api/v1/curation/queue").json()
    accessions = {h["accession"] for h in body["hits"]}
    assert TIER_C_ACCESSION in accessions
    assert TIER_A_ACCESSION not in accessions  # public samples are not queued
    hit = next(h for h in body["hits"] if h["accession"] == TIER_C_ACCESSION)
    assert hit["tier"] == "C"
    assert "evidence_rules" in hit


def test_agent_geo_approval_applies(api):
    client, settings = api
    sid = _sample_id(settings, TIER_C_ACCESSION)
    resp = client.post(
        "/api/v1/curation/propose",
        json={
            "sample_id": sid,
            "action": "approve_geo",
            "actor": "geo-agent",
            "actor_kind": "agent",
            "rationale": "institution evidence matches a national university",
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "applied"
    assert body["actor_kind"] == "agent"
    # the sample left the queue
    queue = client.get("/api/v1/curation/queue").json()
    assert TIER_C_ACCESSION not in {h["accession"] for h in queue["hits"]}


def test_agent_cannot_hide_public_sample(api):
    client, settings = api
    sid = _sample_id(settings, TIER_A_ACCESSION)
    resp = client.post(
        "/api/v1/curation/propose",
        json={
            "sample_id": sid,
            "action": "hide",
            "actor": "geo-agent",
            "actor_kind": "agent",
        },
    )
    assert resp.status_code == 422
    assert any("human" in v for v in resp.json()["detail"]["violations"])


def test_geo_approval_rejected_for_tier_a(api):
    client, settings = api
    sid = _sample_id(settings, TIER_A_ACCESSION)
    resp = client.post(
        "/api/v1/curation/propose",
        json={
            "sample_id": sid,
            "action": "approve_geo",
            "actor": "curator",
            "actor_kind": "human",
        },
    )
    assert resp.status_code == 422
    assert resp.json()["detail"]["violations"]


def test_open_proposal_resolve_flow(api):
    client, settings = api
    sid = _sample_id(settings, TIER_C_ACCESSION)
    proposed = client.post(
        "/api/v1/curation/propose",
        json={
            "sample_id": sid,
            "action": "approve_geo",
            "actor": "geo-agent",
            "actor_kind": "agent",
            "rationale": "queued for human review",
            "apply": False,
        },
    ).json()
    assert proposed["status"] == "open"
    resolved = client.post(
        "/api/v1/curation/resolve",
        json={"event_id": proposed["event_id"], "approved": True},
    )
    assert resolved.status_code == 200
    assert resolved.json()["status"] == "applied"
    again = client.post(
        "/api/v1/curation/resolve",
        json={"event_id": proposed["event_id"], "approved": True},
    )
    assert again.status_code == 409


def test_events_audit_log(api):
    client, settings = api
    sid = _sample_id(settings, TIER_C_ACCESSION)
    client.post(
        "/api/v1/curation/propose",
        json={
            "sample_id": sid,
            "action": "flag_for_review",
            "actor": "geo-agent",
            "actor_kind": "agent",
            "rationale": "ambiguous coordinates",
        },
    )
    body = client.get("/api/v1/curation/events").json()
    assert body["total"] >= 1
    hit = body["hits"][0]
    assert hit["action"] == "flag_for_review"
    assert hit["actor"] == "geo-agent"
    assert hit["rationale"] == "ambiguous coordinates"


def test_propose_unknown_sample_404(api):
    client, _ = api
    resp = client.post(
        "/api/v1/curation/propose",
        json={
            "sample_id": 999999,
            "action": "flag_for_review",
            "actor": "geo-agent",
            "actor_kind": "agent",
        },
    )
    assert resp.status_code == 404


def test_public_listing_excludes_hide_overlay(api):
    """A human hide overlay corrects a public sample out of the public surface;
    the original row stays public underneath."""
    client, settings = api
    sid = _sample_id(settings, TIER_A_ACCESSION)
    hidden = client.post(
        "/api/v1/curation/propose",
        json={
            "sample_id": sid,
            "action": "hide",
            "actor": "curator",
            "actor_kind": "human",
            "rationale": "duplicate of a canonical record",
        },
    )
    assert hidden.status_code == 200
    listing = client.get("/api/v1/samples", params={"limit": 200}).json()
    assert TIER_A_ACCESSION not in {h["accession"] for h in listing["hits"]}
    # the original is untouched underneath the overlay
    from sqlalchemy import create_engine as _ce
    from fhrs.core.db import session_scope as _ss

    engine = _ce(settings.database_url)
    with _ss(engine) as session:
        sample = session.scalar(
            select(Sample).where(Sample.canonical_accession == TIER_A_ACCESSION)
        )
        assert sample.visibility == "public"  # original frozen
    engine.dispose()