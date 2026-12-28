"""Read-only curation workbench API."""

import base64

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine

from fhrs.api.main import create_app
from fhrs.core.config import Settings
from fhrs.core.db import init_schema, session_scope
from fhrs.core.models import CurationEvent, Sample
from fhrs.stats.build import build_snapshot

pytest_plugins = ["test_api"]

CURATE_TEST_PASSWORD = "test-curation-pass"


def _basic_auth(password: str) -> dict:
    token = base64.b64encode(f"curator:{password}".encode()).decode()
    return {"Authorization": f"Basic {token}"}


@pytest.fixture(autouse=True)
def _curation_auth_env(monkeypatch):
    """require_curation_auth reads os.environ per request, so setting it here
    covers every test in this module regardless of fixture ordering."""
    monkeypatch.setenv("FHRS_CURATION_PASSWORD", CURATE_TEST_PASSWORD)


def test_queue_lists_curation_samples_with_sanity_and_latest_event(client):
    response = client.get("/api/v1/curation", headers=_basic_auth(CURATE_TEST_PASSWORD))
    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 1
    assert len(body["hits"]) == 1
    row = body["hits"][0]
    assert row["accession"] == "SAMEA3330001"
    assert row["tier"] == "C"
    assert isinstance(row["findings"], list)
    assert row["latest_event"]["action"] == "flag_for_review"
    assert row["latest_event"]["actor"] == "system"


def test_curation_detail_is_chronological_and_excludes_public_records(client):
    response = client.get(
        "/api/v1/curation/SAMEA3330001", headers=_basic_auth(CURATE_TEST_PASSWORD)
    )
    assert response.status_code == 200
    body = response.json()
    assert body["accession"] == "SAMEA3330001"
    assert body["study"]["accession"] == "PRJDB9000"
    assert len(body["curation_events"]) == 1
    assert body["curation_events"][0]["action"] == "flag_for_review"
    assert (
        client.get(
            "/api/v1/curation/SAMEA1110001", headers=_basic_auth(CURATE_TEST_PASSWORD)
        ).status_code
        == 404
    )


def test_agent_configuration_is_boolean_without_secret_exposure(tmp_path):
    settings = Settings(
        country_code="SA",
        database_url=f"sqlite:///{tmp_path / 'config.db'}",
        openai_api_key="secret-test-key",
        openai_model="gpt-test",
    )
    engine = create_engine(settings.database_url)
    init_schema(engine)
    client = TestClient(create_app(settings))
    response = client.get("/config")
    assert response.json()["features"] == {"agent_curation_configured": True}
    assert "secret-test-key" not in response.text
    assert "gpt-test" not in response.text
    assert "openai_base_url" not in response.text


def test_default_agent_configuration_is_false(client):
    response = client.get("/config")
    assert response.json()["features"] == {"agent_curation_configured": False}


def test_malformed_legacy_rationale_is_preserved(tmp_path, geo, registry):
    from conftest import FIXTURE_ORDER, FIXTURES_DIR

    from fhrs.harvest.ingest import ingest_bytes

    settings = Settings(
        country_code="SA",
        database_url=f"sqlite:///{tmp_path / 'legacy.db'}",
        payload_dir=tmp_path / "payloads",
    )
    engine = create_engine(settings.database_url)
    init_schema(engine)
    with session_scope(engine) as session:
        for name, source in FIXTURE_ORDER:
            ingest_bytes(
                session,
                (FIXTURES_DIR / name).read_bytes(),
                source,
                geo=geo,
                registry=registry,
                payload_root=settings.payload_dir,
            )
        build_snapshot(session, "SA")
        sample = session.query(Sample).filter_by(canonical_accession="SAMEA3330001").one()
        session.add(
            CurationEvent(
                sample_id=sample.id,
                action="flag_for_review",
                actor="curator",
                rationale="plain legacy rationale",
            )
        )
    client = TestClient(create_app(settings))
    row = client.get(
        "/api/v1/curation", headers=_basic_auth(CURATE_TEST_PASSWORD)
    ).json()["hits"][0]
    assert row["latest_event"]["actor"] == "curator"
    assert row["latest_event"]["rationale"] == {"legacy": "plain legacy rationale"}


def test_curation_gate_rejects_missing_and_wrong_credentials(client):
    assert client.get("/api/v1/curation").status_code == 401
    assert (
        client.get("/api/v1/curation", headers=_basic_auth("wrong-pass")).status_code
        == 401
    )
    assert (
        client.get(
            "/api/v1/curation", headers=_basic_auth(CURATE_TEST_PASSWORD)
        ).status_code
        == 200
    )


def test_curation_gate_fails_closed_without_configuration(client, monkeypatch):
    monkeypatch.delenv("FHRS_CURATION_PASSWORD", raising=False)
    assert client.get("/api/v1/curation").status_code == 503
    assert client.get("/api/v1/curation/SAMEA3330001").status_code == 503
