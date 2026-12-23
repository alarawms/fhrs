"""Events endpoint: action filter, sample-identity enrichment, decided marker."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine

from fhrs.api.main import create_app
from fhrs.core.config import Settings
from fhrs.core.db import init_schema, make_session_factory
from fhrs.core.models import Sample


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
        s.add(
            Sample(
                canonical_accession="SAMEA9999100",
                tier="C",
                visibility="curation",
                center_name="King Abdulaziz City for Science and Technology",
                scientific_name="Staphylococcus aureus",
                evidence=[{"rule": "institution"}],
                lat=24.7,
                lon=46.7,
                needs_geo_curation=True,
            )
        )
        s.commit()
    with TestClient(create_app(settings)) as c:
        yield c
    engine.dispose()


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