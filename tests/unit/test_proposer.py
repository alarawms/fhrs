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
from fhrs.curation.service import effective_state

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
        curation_fast_path=False,  # LLM-path tests; fast path has its own below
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
    assert sample.visibility == "curation"  # original frozen
    assert effective_state(session, sample) == ("public", False)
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
    assert sample.visibility == "curation"  # original frozen
    assert effective_state(session, sample) == ("hidden", False)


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


def test_overlays_accumulate_and_guards_see_effective(env):
    """Correction chains layer in resolution order; guards evaluate the EFFECTIVE
    state, so an approved sample can be hidden by a human afterwards."""
    from fhrs.curation.policy import ActorKind, AllowedAction
    from fhrs.curation.service import propose

    session, settings, geo = env
    sample = session.scalar(
        select(Sample).where(Sample.canonical_accession == TIER_C_ACCESSION)
    )
    propose(
        session,
        sample,
        AllowedAction.APPROVE_GEO,
        actor="agent",
        actor_kind=ActorKind.AGENT,
        rationale="ok",
        apply=True,
    )
    session.commit()
    assert effective_state(session, sample) == ("public", False)
    propose(
        session,
        sample,
        AllowedAction.HIDE,
        actor="human",
        actor_kind=ActorKind.HUMAN,
        rationale="withdrawn",
        apply=True,
    )
    session.commit()
    assert effective_state(session, sample) == ("hidden", False)
    assert sample.visibility == "curation"  # original never mutated


def test_fast_path_resolves_without_llm(env, monkeypatch):
    """Unambiguous strong institution evidence resolves deterministically; the
    LLM is never called for those samples."""
    session, settings, geo = env
    settings = settings.model_copy(update={"curation_fast_path": True})
    strong_inst = next(i for i in geo.institutions if not i.country_check)
    alias = strong_inst.aliases[0]
    calls: list = []

    def _llm(s, m, **k):
        calls.append(m)
        return _json("flag_for_review", "llm fallback")

    monkeypatch.setattr(proposer, "chat", _llm)
    fp = Sample(
        canonical_accession="SAMEA9999001",
        tier="C",
        visibility="curation",
        center_name=alias,
        evidence=[{"rule": "institution"}],
        lat=24.7,
        lon=46.7,
        needs_geo_curation=True,
    )
    session.add(fp)
    session.flush()
    report = run_curate(session, settings, geo, "Saudi Arabia", limit=500)
    assert report["fast_path"] >= 1
    # exactly the non-fast-path samples reached the LLM
    assert len(calls) == report["requested"] - report["fast_path"]
    ev = session.scalar(
        select(CurationEvent)
        .where(CurationEvent.sample_id == fp.id)
        .order_by(CurationEvent.id.desc())
    )
    assert ev is not None and ev.rationale.startswith("fast-path:")
    assert fp.visibility == "curation"  # original frozen


def test_fast_path_gates(env):
    """Gates: strong unique match fires; hint-only rules, hint-grade
    institutions, no match, empty center, and evidence-free samples do not."""
    session, settings, geo = env
    from fhrs.curation.policy import AllowedAction as AA
    from fhrs.curation.proposer import fast_path_decision

    hint_inst = next(i for i in geo.institutions if i.country_check)
    strong_inst = next(i for i in geo.institutions if not i.country_check)
    alias = strong_inst.aliases[0]

    strong = Sample(canonical_accession="X1", center_name=alias,
                    evidence=[{"rule": "institution"}])
    assert fast_path_decision(strong, geo).action is AA.APPROVE_GEO

    hint = Sample(canonical_accession="X2", center_name=hint_inst.aliases[0],
                  evidence=[{"rule": "institution"}])
    assert fast_path_decision(hint, geo) is None  # hint-grade institution

    hint_rule = Sample(canonical_accession="X3", center_name=alias,
                       evidence=[{"rule": "institution_hint_only"}])
    assert fast_path_decision(hint_rule, geo) is None

    no_match = Sample(canonical_accession="X4", center_name="zzz no match 98765",
                      evidence=[{"rule": "institution"}])
    assert fast_path_decision(no_match, geo) is None

    empty = Sample(canonical_accession="X5", center_name="  ",
                   evidence=[{"rule": "institution"}])
    assert fast_path_decision(empty, geo) is None

    no_evidence = Sample(canonical_accession="X6", center_name=alias, evidence=[])
    assert fast_path_decision(no_evidence, geo) is None


def test_resolve_model_follows_the_endpoint(monkeypatch, tmp_path):
    """The proposer uses whatever model the endpoint serves; a configured model
    wins when set."""
    monkeypatch.setattr(proposer, "list_models", lambda s: ["served-model", "other"])
    settings = Settings(
        country_code="SA",
        database_url="sqlite://",
        payload_dir=tmp_path / "p",
        numbers_out=tmp_path / "n.json",
    )
    assert proposer.resolve_model(settings) == "served-model"
    pinned = settings.model_copy(update={"llm_model": "pinned-model"})
    assert proposer.resolve_model(pinned) == "pinned-model"