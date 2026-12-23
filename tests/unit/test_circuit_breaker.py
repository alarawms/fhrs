"""Circuit breaker: after _ESCALATE_AFTER applied machine-failure flags the
sample is escalated to the human review list with a judgment-style flag and
leaves the retryable pool. Idempotent."""

from datetime import UTC, datetime

from sqlalchemy import create_engine

from fhrs.core.config import Settings
from fhrs.core.db import init_schema, make_session_factory
from fhrs.core.models import CurationEvent, Sample
from fhrs.curation import proposer


def _settings(tmp_path):
    return Settings(
        country_code="SA",
        database_url=f"sqlite:///{tmp_path / 'cb.db'}",
        payload_dir=tmp_path / "payloads",
        numbers_out=tmp_path / "numbers.json",
    )


def test_escalate_if_stuck(tmp_path):
    settings = _settings(tmp_path)
    engine = create_engine(settings.database_url)
    init_schema(engine)
    sessions = make_session_factory(engine)

    with sessions() as s:
        sample = Sample(
            canonical_accession="SAMEA9999300",
            tier="C",
            visibility="curation",
            center_name="Department of Biochemistry, King Abdulaziz University",
            evidence=[{"rule": "institution_hint_only"}],
            needs_geo_curation=True,
        )
        s.add(sample)
        s.commit()
        sample_id = sample.id

    def machine_flags(n):
        with sessions() as s:
            for _ in range(n):
                s.add(
                    CurationEvent(
                        sample_id=sample_id,
                        action="flag_for_review",
                        actor="model",
                        rationale="llm returned empty content",
                        status="applied",
                        resolved_at=datetime.now(UTC),
                    )
                )
            s.commit()

    def escalation_count():
        with sessions() as s:
            rows = (
                s.query(CurationEvent)
                .filter(CurationEvent.sample_id == sample_id)
                .all()
            )
            return sum(
                1 for e in rows if "escalated to human review" in (e.rationale or "")
            )

    # Below threshold: no escalation.
    machine_flags(2)
    with sessions() as s:
        proposer._escalate_if_stuck(s, s.get(Sample, sample_id), "model")
    assert escalation_count() == 0

    # Threshold reached: escalation flag written, judgment-style.
    machine_flags(1)
    with sessions() as s:
        proposer._escalate_if_stuck(s, s.get(Sample, sample_id), "model")
    assert escalation_count() == 1

    # Idempotent: a second call does not duplicate.
    with sessions() as s:
        proposer._escalate_if_stuck(s, s.get(Sample, sample_id), "model")
    assert escalation_count() == 1

    engine.dispose()