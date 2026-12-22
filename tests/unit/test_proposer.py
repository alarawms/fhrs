"""Tier-C LLM proposer (N8 fail-safe): verdicts parse to guard-checked proposals;
malformed or failed LLM output never approves — it flags for review; dry-run
submits nothing; guard violations are logged, never applied."""

import pytest
import httpx
from sqlalchemy import create_engine, select

from fhrs.core.config import Settings
from fhrs.core.db import init_schema, session_scope
from fhrs.core.models import CurationEvent, Sample
from fhrs.curation import proposer
from fhrs.curation.policy import AllowedAction
from fhrs.curation.proposer import parse_decision, run_curate

TIER_C_ACCESSION = "SAMEA3330001"


def _json(action: str, rationale: str = "test rationale") -> str:
    return (
        '{"action": "%s", "confidence": 0.9, "rationale": "%s"}' % (action, rationale)
    )


@pytest.fixture()
def env(tmp_path, geo, registry):
    db = tmp_path / "proposer.db"
    settings = Settings(
        country_code="SA",
        database_url=f"sqlite:///{db}",
        payload_dir=tmp_path / "payloads",
        numbers_out=tmp_path / "numbers.json",
    )
    engine = create_engine(settings.database_url)
    init_schema(engine)
    from conftest import FIXTURE_ORDER, FIXTURES_DIR

    from fhrs.harvest.ingest import ingest_bytes

    with session_scope(engine) as session:
        for name, source in FIXTURE_ORDER:
            ingest_bytes(
                session,
                (FIXTURES_DIR / name).read_bytes(),
                source,
                geo=geo,
                registry=registry,
                payload_root=tmp_path / "payloads",
            )
        yield session, settings, geo
    engine.dispose()


def test_parse_decision_fails_safe():
    assert parse_decision("I cannot decide").malformed
    assert parse_decision('{"action": "hide"}').malformed  # LLM may not hide
    d = parse_decision(_json("approve_geo"))
    assert d.action is AllowedAction.APPROVE_GEO and not d.malformed


def test_approve_decision_applies(env, monkeypatch):
    session, settings, geo = env
    monkeypatch.setattr(
        proposer, "chat", lambda s, m, **k: _json("approve_geo", "KAUST center match")
    )
    report = run_curate(session, settings, geo, "Saudi Arabia", limit=5)
    assert report["requested"] >= 1
    sample = session.scalar(
        select(Sample).where(Sample.canonical_accession == TIER_C_ACCESSION)
    )
    assert sample.visibility == "public"
    assert report["decisions"][TIER_C_ACCESSION]["status"] == "applied"


def test_reject_decision_hides(env, monkeypatch):
    session, settings, geo = env
    monkeypatch.setattr(
        proposer, "chat", lambda s, m, **k: _json("reject", "clearly foreign center")
    )
    run_curate(session, settings, geo, "Saudi Arabia", limit=5)
    sample = session.scalar(
        select(Sample).where(Sample.canonical_accession == TIER_C_ACCESSION)
    )
    assert sample.visibility == "hidden"


def test_malformed_output_fails_safe_to_flag(env, monkeypatch):
    session, settings, geo = env
    monkeypatch.setattr(
        proposer, "chat", lambda s, m, **k: "Sorry, I am unsure what to do."
    )
    report = run_curate(session, settings, geo, "Saudi Arabia", limit=5)
    assert report["llm_failures"] >= 1
    sample = session.scalar(
        select(Sample).where(Sample.canonical_accession == TIER_C_ACCESSION)
    )
    # flagged, still in the curation queue — never auto-approved
    assert sample.visibility == "curation"
    events = session.scalars(
        select(CurationEvent).where(CurationEvent.sample_id == sample.id)
    ).all()
    assert any(e.action == "flag_for_review" for e in events)


def test_llm_failure_fails_safe(env, monkeypatch):
    session, settings, geo = env

    def _boom(s, m, **k):
        raise httpx.ConnectError("connection refused")

    monkeypatch.setattr(proposer, "chat", _boom)
    report = run_curate(session, settings, geo, "Saudi Arabia", limit=5)
    assert report["llm_failures"] >= 1
    sample = session.scalar(
        select(Sample).where(Sample.canonical_accession == TIER_C_ACCESSION)
    )
    assert sample.visibility == "curation"


def test_dry_run_submits_nothing(env, monkeypatch):
    session, settings, geo = env
    monkeypatch.setattr(
        proposer, "chat", lambda s, m, **k: _json("approve_geo", "would approve")
    )
    report = run_curate(
        session, settings, geo, "Saudi Arabia", limit=5, dry_run=True
    )
    assert report["dry_run"] is True
    assert report["decisions"][TIER_C_ACCESSION]["action"] == "approve_geo"
    sample = session.scalar(
        select(Sample).where(Sample.canonical_accession == TIER_C_ACCESSION)
    )
    assert sample.visibility == "curation"  # untouched
    events = session.scalars(select(CurationEvent)).all()
    assert not any(e.action == "approve_geo" for e in events)


def test_guard_violation_logged_not_applied(env, monkeypatch):
    session, settings, geo = env
    sample = session.scalar(
        select(Sample).where(Sample.canonical_accession == TIER_C_ACCESSION)
    )
    sample.evidence = []  # strip institution evidence → APPROVE_GEO guard fails
    session.commit()
    monkeypatch.setattr(
        proposer, "chat", lambda s, m, **k: _json("approve_geo", "claims KAUST")
    )
    report = run_curate(session, settings, geo, "Saudi Arabia", limit=5)
    assert report["guard_violations"], "guard must reject evidence-free approval"
    assert any(
        v["accession"] == TIER_C_ACCESSION for v in report["guard_violations"]
    )
    assert sample.visibility == "curation"