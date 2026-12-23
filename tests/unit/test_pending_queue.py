"""Effective-queue anti-join: decided samples and model-judgment-flagged
samples are skipped; machine-failure-flagged samples stay retryable."""

from datetime import UTC, datetime

from sqlalchemy import create_engine

import fhrs.curation.proposer as proposer
from fhrs.core.config import Settings
from fhrs.core.db import init_schema, make_session_factory
from fhrs.core.models import CurationEvent, Sample


def _settings(tmp_path):
    return Settings(
        country_code="SA",
        database_url=f"sqlite:///{tmp_path / 'pq.db'}",
        payload_dir=tmp_path / "payloads",
        numbers_out=tmp_path / "numbers.json",
        curation_fast_path=False,
    )


def test_pending_queue_anti_join(tmp_path, geo, monkeypatch):
    # Never touch the LLM in this test: decisions are stubbed.
    monkeypatch.setattr(
        proposer,
        "verify_sample",
        lambda *a, **k: proposer.Decision(
            action=proposer.AllowedAction.FLAG_FOR_REVIEW,
            confidence=0.0,
            rationale="stub",
        ),
    )
    settings = _settings(tmp_path)
    engine = create_engine(settings.database_url)
    init_schema(engine)
    sessions = make_session_factory(engine)

    def add(acc, events):
        with sessions() as s:
            sample = Sample(
                canonical_accession=acc,
                tier="C",
                visibility="curation",
                center_name="X",
                evidence=[{"rule": "institution"}],
                lat=24.7,
                lon=46.7,
                needs_geo_curation=True,
            )
            s.add(sample)
            s.flush()
            for action, rationale in events:
                s.add(
                    CurationEvent(
                        sample_id=sample.id,
                        action=action,
                        actor="t",
                        rationale=rationale,
                        status="applied",
                        resolved_at=datetime.now(UTC),
                    )
                )
            s.commit()

    # plain pending -> selected
    add("SAMEA9999201", [])
    # decided by an applied approve_geo -> skipped
    add("SAMEA9999202", [("approve_geo", "ok")])
    # only a machine-failure flag -> selected (retryable)
    add("SAMEA9999203", [("flag_for_review", "llm returned empty content")])
    # a model-judgment flag -> skipped (human review via the UI)
    add("SAMEA9999204", [("flag_for_review", "ambiguous center name")])
    # machine flag + later judgment flag -> skipped (judgment retires it)
    add(
        "SAMEA9999205",
        [
            ("flag_for_review", "llm call failed: boom"),
            ("flag_for_review", "ambiguous center name"),
        ],
    )

    with sessions() as session:
        report = proposer.run_curate(
            session, settings, geo, "Saudi Arabia", dry_run=True, limit=100
        )
    engine.dispose()
    selected = set(report["decisions"])
    assert "SAMEA9999201" in selected
    assert "SAMEA9999203" in selected
    assert "SAMEA9999202" not in selected
    assert "SAMEA9999204" not in selected
    assert "SAMEA9999205" not in selected