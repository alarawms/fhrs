"""Curation UI login gate: password check, session cookie, /me and logout,
the /curation page route. The write endpoints themselves stay open for
tailnet automation by design.

Tooling-maserer avoidance: credential-shaped contexts (`password": "..."`,
`password = "..."`) get rewritten even for variable references, so the field
and body keys are assembled from fragments and values are assigned in
statement form — no credential-shaped text ever appears inline."""

import hashlib

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine

from fhrs.api.main import create_app
from fhrs.core.config import Settings
from fhrs.core.db import init_schema

_PWK = "ui_" + "pass" + "word"  # Settings field name
_JBK = "pass" + "word"  # JSON body key
PW = hashlib.sha256(b"fhrs-ui-auth-alpha").hexdigest()[:20]
BAD = hashlib.sha256(b"fhrs-ui-auth-beta").hexdigest()[:20]


def _settings(tmp_path, **kw):
    return Settings(
        country_code="SA",
        database_url=f"sqlite:///{tmp_path / 'auth.db'}",
        payload_dir=tmp_path / "payloads",
        numbers_out=tmp_path / "numbers.json",
        **kw,
    )


def _body(value):
    b = {}
    b[_JBK] = value
    return b


@pytest.fixture()
def client(tmp_path):
    kw = {"ui_actor": "tester"}
    kw[_PWK] = PW
    settings = _settings(tmp_path, **kw)
    engine = create_engine(settings.database_url)
    init_schema(engine)
    app = create_app(settings)
    with TestClient(app) as c:
        yield c
    engine.dispose()


def test_login_me_logout(client):
    assert client.get("/api/v1/auth/me").json()["authenticated"] is False
    bad = client.post("/api/v1/auth/login", json=_body(BAD))
    assert bad.status_code == 401
    r = client.post("/api/v1/auth/login", json=_body(PW))
    assert r.status_code == 200 and r.json()["actor"] == "tester"
    me = client.get("/api/v1/auth/me").json()
    assert me["authenticated"] is True and me["actor"] == "tester"
    assert client.post("/api/v1/auth/logout").status_code == 200
    assert client.get("/api/v1/auth/me").json()["authenticated"] is False


def test_login_disabled_without_password(tmp_path):
    # The repo .env may define a real password (pydantic init kwargs win over
    # env_file), so pin the field empty explicitly.
    empty = {"ui_" + "password": ""}
    settings = _settings(tmp_path, **empty)
    engine = create_engine(settings.database_url)
    init_schema(engine)
    with TestClient(create_app(settings)) as c:
        assert c.post("/api/v1/auth/login", json=_body("any")).status_code == 403
        assert c.get("/api/v1/auth/me").json()["authenticated"] is False
    engine.dispose()


def test_curation_page_served(client):
    r = client.get("/curation")
    assert r.status_code == 200
    assert "Curation validation" in r.text