"""RDF export (two planes): the ORIGINAL plane carries only frozen ingested
state; the CORRECTION plane carries overlay assertions referencing the original.
Generated Turtle parses with rdflib; SKOS carries the institution vocabulary;
applying an overlay never leaks a correction into the original plane."""

import pytest
import rdflib
from sqlalchemy import create_engine, select

from fhrs.core.config import Settings
from fhrs.core.db import init_schema, session_scope
from fhrs.core.models import CurationEvent, Sample
from fhrs.curation.policy import ActorKind, AllowedAction
from fhrs.curation.service import propose
from fhrs.rdf.export import (
    export_curation_overlays,
    export_samples,
    export_skos,
    export_source_events,
    export_studies,
)
from fhrs.rdf.vocab import (
    INCLUSION_TIER,
    ORIGINAL_VISIBILITY,
    PROV,
    SKOS,
    VOCAB,
    WAS_OVERLAY_OF,
    curation_event_uri,
    sample_uri,
    study_uri,
)

TIER_C_ACCESSION = "SAMEA3330001"


@pytest.fixture()
def env(tmp_path, geo, registry):
    db = tmp_path / "rdf.db"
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


def _parse(path):
    g = rdflib.Graph()
    g.parse(str(path), format="turtle")
    return g


def test_samples_plane_parses_and_carries_frozen_state(env, tmp_path):
    session, settings, geo = env
    path = export_samples(session, tmp_path / "rdf")
    g = _parse(path)
    uri = rdflib.URIRef(sample_uri(TIER_C_ACCESSION))
    assert (uri, rdflib.URIRef(INCLUSION_TIER), rdflib.Literal("C")) in g
    assert (uri, rdflib.URIRef(ORIGINAL_VISIBILITY), rdflib.Literal("curation")) in g
    # the original plane never carries correction predicates
    for _, pred, _ in g:
        assert str(pred) != WAS_OVERLAY_OF
        assert "curationAction" not in str(pred)


def test_overlays_plane_references_original_and_freezes_underneath(env, tmp_path):
    session, settings, geo = env
    sample = session.scalar(
        select(Sample).where(Sample.canonical_accession == TIER_C_ACCESSION)
    )
    propose(
        session,
        sample,
        AllowedAction.APPROVE_GEO,
        actor="geo-agent",
        actor_kind=ActorKind.AGENT,
        rationale="institution evidence matches",
        apply=True,
    )
    session.commit()
    event = session.scalar(select(CurationEvent).order_by(CurationEvent.id.desc()))
    out = tmp_path / "rdf"
    g = _parse(export_curation_overlays(session, out))
    s_uri = rdflib.URIRef(sample_uri(TIER_C_ACCESSION))
    e_uri = rdflib.URIRef(curation_event_uri(event.id))
    # the overlay asserts against the original sample
    assert (e_uri, rdflib.URIRef(WAS_OVERLAY_OF), s_uri) in g
    assert (e_uri, rdflib.URIRef(PROV + "wasRevisionOf"), s_uri) in g
    assert (e_uri, rdflib.URIRef(VOCAB + "curationAction"), rdflib.Literal("approve_geo")) in g
    # the original plane is re-exported and still frozen underneath
    g2 = _parse(export_samples(session, tmp_path / "rdf2"))
    assert (s_uri, rdflib.URIRef(ORIGINAL_VISIBILITY), rdflib.Literal("curation")) in g2


def test_skos_plane_carries_institution_vocabulary(env, tmp_path, geo):
    session, settings, _geo = env
    g = _parse(export_skos(geo, tmp_path / "rdf", "Saudi Arabia"))
    concepts = set(g.subjects(rdflib.URIRef("http://www.w3.org/1999/02/22-rdf-syntax-ns#type"), rdflib.URIRef(SKOS + "Concept")))
    assert concepts, "SKOS plane must carry institution concepts"
    # at least one institution concept has an altLabel alias
    alt = list(g.objects(None, rdflib.URIRef(SKOS + "altLabel")))
    assert alt


def test_source_events_plane_parses(env, tmp_path):
    session, settings, geo = env
    g = _parse(export_source_events(session, tmp_path / "rdf", limit=50))
    assert len(g) > 0
    assert list(g.objects(None, rdflib.URIRef(VOCAB + "payloadSha256")))


def test_studies_plane_materializes_referenced_studies(env, tmp_path):
    session, settings, geo = env
    sample = session.scalar(
        select(Sample).where(Sample.study_id.isnot(None)).order_by(Sample.id).limit(1)
    )
    assert sample is not None, "fixture corpus must contain a study-linked sample"
    g = _parse(export_studies(session, tmp_path / "rdf"))
    st_uri = rdflib.URIRef(study_uri(sample.study_id))
    rdf_type = rdflib.URIRef("http://www.w3.org/1999/02/22-rdf-syntax-ns#type")
    assert (st_uri, rdf_type, rdflib.URIRef(VOCAB + "Study")) in g
    assert list(g.objects(st_uri, rdflib.URIRef("http://purl.org/dc/terms/identifier")))
    # the sample plane's fhrs:study reference now resolves to a materialized entity
    g2 = _parse(export_samples(session, tmp_path / "rdf2"))
    s_uri = rdflib.URIRef(sample_uri(sample.canonical_accession))
    assert (s_uri, rdflib.URIRef(VOCAB + "study"), st_uri) in g2