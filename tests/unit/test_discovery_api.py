"""Public sample discovery, detail, and export behavior."""

import csv
import io

import pytest

pytest_plugins = ["test_api"]


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("marine metagenome", {"SAMEA1110001"}),
        ("KAUST", {"SAMEA1110001"}),
        ("Red Sea coastal", {"SAMEA1110001", "SAMEA1110003", "SAMEA1110007"}),
        ("PRJEB1000", {"SAMEA1110001", "SAMEA1110003", "SAMEA1110007"}),
        ("SAMN2220001", {"SAMEA1110001"}),
    ],
)
def test_free_text_searches_metadata_and_aliases(client, query, expected):
    response = client.get("/api/v1/samples", params={"q": query})
    assert response.status_code == 200
    assert {row["accession"] for row in response.json()["hits"]} == expected


def test_filters_combine_and_keep_total_independent_of_pagination(client):
    response = client.get(
        "/api/v1/samples",
        params={
            "tier": "B",
            "content_bucket": "metagenome",
            "has_coords": True,
            "marine_eez": False,
            "study_linked": False,
            "limit": 1,
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 1
    assert [row["accession"] for row in body["hits"]] == ["SAMEA1110002"]


def test_sort_and_offset_have_deterministic_order(client):
    response = client.get(
        "/api/v1/samples",
        params={"sort": "accession", "order": "desc", "limit": 2, "offset": 1},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 4
    assert [row["accession"] for row in body["hits"]] == ["SAMEA1110003", "SAMEA1110002"]


@pytest.mark.parametrize("query", ["%", "_"])
def test_like_wildcards_are_literal_search_text(client, query):
    response = client.get("/api/v1/samples", params={"q": query})
    assert response.status_code == 200
    assert response.json() == {"total": 0, "hits": []}


def test_detail_accepts_alias_and_exposes_provenance(client):
    response = client.get("/api/v1/samples/SAMN2220001")
    assert response.status_code == 200
    body = response.json()
    assert body["accession"] == "SAMEA1110001"
    assert {row["accession"] for row in body["aliases"]} == {
        "SAMEA1110001",
        "SAMEA2220001",
        "SAMN2220001",
    }
    assert body["study"]["accession"] == "PRJEB1000"
    assert body["study"]["title"] == "Red Sea coastal metagenomes"
    assert len(body["source_events"]) == 2
    assert {row["source"] for row in body["source_events"]} == {"ena", "ncbi"}
    lat = next(row for row in body["attributes"] if row["key"] == "lat")
    assert lat["source"] == "ena"
    assert lat["value"] == "22.31"


def test_detail_does_not_expose_curation_or_unknown_records(client):
    assert client.get("/api/v1/samples/SAMEA3330001").status_code == 404
    assert client.get("/api/v1/samples/DOES-NOT-EXIST").status_code == 404


def test_csv_export_uses_filters_and_stable_header(client):
    response = client.get("/api/v1/samples.csv", params={"tier": "B"})
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/csv")
    rows = list(csv.reader(io.StringIO(response.text)))
    assert rows[0] == [
        "accession",
        "tier",
        "content_bucket",
        "scientific_name",
        "center_name",
        "collection_date",
        "lat",
        "lon",
        "marine_eez",
        "study_accession",
        "study_title",
        "checklist_id",
    ]
    assert len(rows) == 2
    assert rows[1][0] == "SAMEA1110002"


def test_invalid_sort_is_rejected(client):
    assert client.get("/api/v1/samples", params={"sort": "visibility"}).status_code == 422


def test_detail_includes_repeat_event_with_no_metadata_changes(
    session, corpus, geo, registry, payload_root
):
    from conftest import FIXTURES_DIR
    from sqlalchemy import select

    from fhrs.api.discovery import detailed_sample_payload
    from fhrs.core.models import Sample
    from fhrs.harvest.ingest import ingest_bytes

    original = (FIXTURES_DIR / "01-ena-tier-a.json").read_bytes()
    report = ingest_bytes(
        session,
        original + b"\n",
        "ena",
        geo=geo,
        registry=registry,
        payload_root=payload_root,
    )
    assert report.events == 1
    assert report.attributes_filled == 0
    assert report.samples_merged == 0
    sample = session.scalar(select(Sample).where(Sample.canonical_accession == "SAMEA1110001"))
    payload = detailed_sample_payload(session, sample)
    assert len(payload["source_events"]) == 3
