"""Events/queue endpoints: action filter, sample-identity enrichment, decided
marker, and the validation-UI context fields (coords, evidence, study accession)."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine

from fhrs.api.main import create_app
from fhrs.core.config import Settings
from fhrs.core.db import init_schema, make_session_factory
from fhrs.core.models import Sample, Study


def _settings(tmp_path, **kw):
    return Settings(
        country_code="SA",
        database_url=f"sqlite:///{tmp_path / 'ev.db'}",
        payload_dir=tmp_path / "payloads",
        numbers_out=tmp_path / "numbers.json",
        **kw,
    )


@pytest.fixture()
def client(tmp_path):
    settings = _settings(tmp_path)
    engine = create_engine(settings.database_url)
    init_schema(engine)
    sessions = make_session_factory(engine)
    with sessions() as s:
        study = Study(accession="PRJNA9999999", title="Test study")
        s.add(study)
        s.flush()
        s.add(
            Sample(
                canonical_accession="SAMEA9999100",
                tier="C",
                visibility="curation",
                study_id=study.id,
                center_name="King Abdulaziz City for Science and Technology",
                scientific_name="Staphylococcus aureus",
                evidence=[
                    {
                        "rule": "institution",
                        "field": "center_name",
                        "value": "KACST",
                        "matched": "King Abdulaziz City for Science and Technology",
                    }
                ],
                lat=24.7,
                lon=46.7,
                collection_date="2020",
                needs_geo_curation=True,
            )
        )
        s.commit()
    with TestClient(create_app(settings)) as c:
        yield c
    engine.dispose()


def test_queue_hits_carry_validation_context(client):
    d = client.get("/api/v1/curation/queue?tier=C&limit=10").json()
    assert d["total"] == 1
    h = d["hits"][0]
    assert h["accession"] == "SAMEA9999100"
    assert h["lat"] == 24.7 and h["lon"] == 46.7
    assert h["collection_date"] == "2020"
    assert h["study_accession"] == "PRJNA9999999"
    assert h["evidence"][0]["matched"].startswith("King Abdulaziz")


def test_events_filter_and_enrichment(client):
    r = client.post(
        "/api/v1/curation/propose",
        json={
            "sample_id": 1,
            "action": "flag_for_review",
            "actor": "batch",
            "actor_kind": "agent",
            "rationale": "test flag",
            "apply": True,
        },
    )
    assert r.status_code == 200

    d = client.get(
        "/api/v1/curation/events?status=applied&action=flag_for_review"
    ).json()
    assert d["total"] == 1
    hit = d["hits"][0]
    assert hit["accession"] == "SAMEA9999100"
    assert hit["center_name"].startswith("King Abdulaziz")
    assert hit["lat"] == 24.7
    assert hit["collection_date"] == "2020"
    assert hit["study_accession"] == "PRJNA9999999"
    assert hit["evidence"][0]["rule"] == "institution"
    assert hit["decided"] is False

    # human approves the flagged sample → flag becomes superseded
    r = client.post(
        "/api/v1/curation/propose",
        json={
            "sample_id": 1,
            "action": "approve_geo",
            "actor": "owner",
            "actor_kind": "human",
            "rationale": "human review",
            "apply": True,
        },
    )
    assert r.status_code == 200

    d = client.get(
        "/api/v1/curation/events?status=applied&action=flag_for_review"
    ).json()
    assert d["hits"][0]["decided"] is True

    d = client.get("/api/v1/curation/events?action=approve_geo").json()
    assert d["total"] == 1
    assert d["hits"][0]["actor"] == "owner"

    # judgment_only excludes transient machine-failure flags (the flagged view
    # is the human review list, not the infrastructure-noise log)
    r = client.post(
        "/api/v1/curation/propose",
        json={
            "sample_id": 1,
            "action": "flag_for_review",
            "actor": "model",
            "actor_kind": "agent",
            "rationale": "llm returned empty content",
            "apply": True,
        },
    )
    assert r.status_code == 200

    d = client.get("/api/v1/curation/events?action=flag_for_review").json()
    assert d["total"] == 2
    d = client.get(
        "/api/v1/curation/events?action=flag_for_review&judgment_only=1"
    ).json()
    assert d["total"] == 1
    assert d["hits"][0]["rationale"] == "test flag"