"""Paper/analysis dimensions of the N6 read model: FAIR-ready proxy, library strategy,
institution origin, pathogen-by-origin, study-less counts, dedup counters and
first-seen growth — all computed once in the snapshot, never ad-hoc downstream."""

from datetime import UTC, datetime

from sqlalchemy import text

from fhrs.core.models import MergeEvent, Sample, SampleAlias, Study
from fhrs.stats.build import build_snapshot


def _sample(**kw) -> Sample:
    base = {
        "tier": "A",
        "visibility": "public",
        "created_at": datetime(2026, 1, 15, tzinfo=UTC),
    }
    return Sample(**(base | kw))


def _corpus(session):
    study = Study(accession="PRJNA1", title="study")
    session.add(study)
    session.flush()
    rows = [
        # national, pathogen, fully reuse-ready, study-less, AMPLICON
        _sample(
            canonical_accession="SAMEA1",
            center_name="KAUST",
            checklist_id="ERC000011",
            content_bucket="pathogen",
            collection_date="2020-01-01",
            lat=21.5,
            lon=39.2,
            library_strategy="AMPLICON",
        ),
        # foreign submitter, sparse metadata, strategy unknown, dated later
        _sample(
            canonical_accession="SAMEA2",
            center_name="Some Foreign Lab",
            tier="B",
            study_id=study.id,
            created_at=datetime(2026, 2, 10, tzinfo=UTC),
        ),
        # second national institution, pathogen, reuse-ready, WGS
        _sample(
            canonical_accession="SAMEA3",
            center_name="KACST",
            checklist_id="ERC000011",
            content_bucket="pathogen",
            collection_date="2021-06-01",
            lat=24.7,
            lon=46.7,
            library_strategy="WGS",
            study_id=study.id,
            created_at=datetime(2026, 2, 20, tzinfo=UTC),
        ),
        # curation-tier: must be invisible to every public-scoped dimension
        _sample(
            canonical_accession="SAMEA4",
            tier="C",
            visibility="curation",
            center_name="KAUST",
            content_bucket="pathogen",
            library_strategy="WGS",
        ),
        # national, metagenome, missing date -> not FAIR-ready
        _sample(
            canonical_accession="SAMEA5",
            center_name="King Abdullah University of Science and Technology",
            checklist_id="ERC000011",
            content_bucket="metagenome",
            lat=22.0,
            lon=39.5,
            study_id=study.id,
        ),
    ]
    for row in rows:
        session.add(row)
    session.flush()
    session.add(SampleAlias(accession="SAMN0001", sample_id=rows[0].id, source="ncbi"))
    session.add(SampleAlias(accession="SAMD0001", sample_id=rows[0].id, source="ddbj"))
    session.add(
        MergeEvent(canonical_sample_id=rows[0].id, merged_accession="SAMN0001", reason="xref")
    )
    session.flush()
    return rows


def test_paper_dimensions(session, geo):
    _corpus(session)
    payload = build_snapshot(session, "SA", geo=geo)
    s = payload["samples"]
    assert s["public"] == 4
    assert s["fair_ready"] == 2  # SAMEA1 + SAMEA3: checklist + date + coordinates
    assert s["study_less"] == 1  # SAMEA1, study_id NULL (N4: no sentinel studies)
    assert s["by_library_strategy"] == {"AMPLICON": 1, "WGS": 1}

    inst = payload["institutions"]
    assert inst["national_public_samples"] == 3  # KAUST x2 + KACST
    top = {r["center_name"]: r for r in inst["top"]}
    assert top["KAUST"]["samples"] == 1 and top["KAUST"]["national"] is True
    assert top["King Abdullah University of Science and Technology"]["samples"] == 1
    assert top["Some Foreign Lab"]["national"] is False
    assert all(r["samples"] > 0 for r in inst["top"])

    pathogen = payload["pathogen"]
    assert pathogen["total"] == 2  # curation-tier SAMEA4 excluded
    assert pathogen["national"] == 2
    assert pathogen["other"] == 0

    assert payload["dedup"]["aliases"] == 2
    assert payload["dedup"]["merge_events"] == 1

    # first-seen growth is local created_at, explicitly not archive submission history
    assert payload["first_seen_growth"] == [["2026-01", 2], ["2026-02", 2]]


def test_paper_dimensions_independent_recomputation(session, geo):
    _corpus(session)
    payload = build_snapshot(session, "SA", geo=geo)
    fair = session.execute(
        text(
            "select count(*) from samples where visibility='public' "
            "and checklist_id is not null and collection_date is not null "
            "and lat is not null and lon is not null"
        )
    ).scalar()
    assert payload["samples"]["fair_ready"] == fair
    strategy = dict(
        session.execute(
            text(
                "select library_strategy, count(*) from samples where visibility='public' "
                "and library_strategy is not null group by library_strategy"
            )
        ).all()
    )
    assert payload["samples"]["by_library_strategy"] == strategy
    study_less = session.execute(
        text("select count(*) from samples where visibility='public' and study_id is null")
    ).scalar()
    assert payload["samples"]["study_less"] == study_less


def test_geo_none_keeps_dimensions_computable(session):
    _corpus(session)
    payload = build_snapshot(session, "SA")
    assert payload["samples"]["fair_ready"] == 2
    assert payload["institutions"]["national_public_samples"] == 0
    assert payload["pathogen"]["national"] == 0
    assert payload["pathogen"]["other"] == 2
