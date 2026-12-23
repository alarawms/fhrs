"""Turtle export of the FHRS canonical model — two planes, never merged.

The ORIGINAL plane exports the frozen ingested state (samples, studies, source
events). The CORRECTION plane exports curation events as overlay assertions.
Effective state is computed by consumers at query time (the SPARQL pattern
ships with the gap reports), so the original plane never carries corrections.

Output is dependency-free string-templated Turtle (deterministic, chunked);
rdflib is used only in tests to validate parseability (dev extra).
"""

from __future__ import annotations

import json
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from fhrs.core.models import (
    CurationEvent,
    Sample,
    SourceEvent,
    Study,
    Visibility,
)
from fhrs.rdf.vocab import (
    CENTER_NAME,
    COLLECTION_DATE,
    CONTENT_BUCKET,
    COUNTRY_RAW,
    CURATION_ACTION,
    CURATION_ACTOR,
    CURATION_RATIONALE,
    CURATION_STATUS,
    DCT,
    INCLUSION_EVIDENCE,
    INCLUSION_TIER,
    LAT,
    LON,
    NEEDS_GEO_CURATION,
    ORIGINAL_VISIBILITY,
    PROV,
    RDFS,
    SCIENTIFIC_NAME,
    SKOS,
    STUDY,
    TAXON,
    CHECKLIST,
    VOCAB,
    WAS_OVERLAY_OF,
    XSD,
    concept_scheme_uri,
    country_concept_uri,
    curation_event_uri,
    institution_uri,
    sample_uri,
    source_event_uri,
    study_uri,
    taxon_uri,
)

_HEADER = f"""@prefix fhrs: <{VOCAB}> .
@prefix prov: <{PROV}> .
@prefix skos: <{SKOS}> .
@prefix dct: <{DCT}> .
@prefix rdfs: <{RDFS}> .
@prefix xsd: <{XSD}> .
"""


def _lit(value: object) -> str:
    """Escape a Python value as a Turtle literal. Booleans become fully-typed
    literals — bare true/false cannot carry a datatype suffix in Turtle."""
    if isinstance(value, bool):
        return f'"{str(value).lower()}"^^xsd:boolean'
    if isinstance(value, (int, float)):
        return str(value)
    text = str(value)
    text = text.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")
    return f'"{text}"'


def _sample_block(s: Sample) -> str:
    lines = [
        f"<{sample_uri(s.canonical_accession)}>",
        "    a fhrs:Sample ;",
        f"    rdfs:label {_lit(s.canonical_accession)} ;",
        f"    fhrs:inclusionTier {_lit(s.tier)} ;",
        f"    fhrs:originalVisibility {_lit(s.visibility)} ;",
        f"    fhrs:needsGeoCuration {_lit(bool(s.needs_geo_curation))} ;",
    ]
    if s.scientific_name:
        lines.append(f"    fhrs:scientificName {_lit(s.scientific_name)} ;")
        lines.append(f"    fhrs:taxon <{taxon_uri(s.scientific_name)}> ;")
    if s.center_name:
        lines.append(f"    fhrs:centerName {_lit(s.center_name)} ;")
    if s.country_raw:
        lines.append(f"    fhrs:countryRaw {_lit(s.country_raw)} ;")
    if s.collection_date:
        lines.append(f"    fhrs:collectionDate {_lit(s.collection_date)} ;")
    if s.lat is not None:
        # quoted literal + datatype: rdflib's notation3 parser rejects bare
        # numerics carrying a ^^datatype suffix
        lines.append(f'    fhrs:lat "{s.lat}"^^xsd:decimal ;')
    if s.lon is not None:
        lines.append(f'    fhrs:lon "{s.lon}"^^xsd:decimal ;')
    if s.checklist_id:
        lines.append(f"    fhrs:checklist {_lit(s.checklist_id)} ;")
    if s.content_bucket:
        lines.append(f"    fhrs:contentBucket {_lit(s.content_bucket)} ;")
    if s.study_id is not None:
        lines.append(f"    fhrs:study <{study_uri(s.study_id)}> ;")
    evidence = [
        e for e in (s.evidence or []) if isinstance(e, dict) and e.get("rule")
    ]
    if evidence:
        rules = sorted({str(e["rule"]) for e in evidence})
        lines.append(
            f"    fhrs:inclusionEvidence {_lit(json.dumps(rules))} ;"
        )
    lines[-1] = lines[-1].rstrip(" ;") + " ."
    return "\n".join(lines)


def export_samples(session: Session, out_dir: Path, *, limit: int | None = None) -> Path:
    """ORIGINAL plane: frozen ingested sample state as Turtle."""
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / "samples.ttl"
    query = select(Sample).order_by(Sample.id)
    if limit:
        query = query.limit(limit)
    samples = session.scalars(query).all()
    with path.open("w", encoding="utf-8") as fh:
        fh.write(_HEADER)
        fh.write("# ORIGINAL plane — ingested state, never corrected in place\n\n")
        for s in samples:
            fh.write(_sample_block(s) + "\n\n")
    return path


def export_studies(session: Session, out_dir: Path) -> Path:
    """Materialized Study entities — resolves the fhrs:study references the
    sample plane emits (accession + title from the canonical studies table)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / "studies.ttl"
    sub = (
        select(Sample.study_id)
        .where(Sample.study_id.isnot(None))
        .distinct()
        .subquery()
    )
    studies = session.scalars(
        select(Study).where(Study.id.in_(sub)).order_by(Study.id)
    ).all()
    with path.open("w", encoding="utf-8") as fh:
        fh.write(_HEADER)
        fh.write("# Studies — materialized entities resolving sample fhrs:study refs\n\n")
        for st in studies:
            lines = [
                f"<{study_uri(st.id)}>",
                "    a fhrs:Study ;",
                f"    rdfs:label {_lit(st.title or st.accession)} ;",
                f"    dct:identifier {_lit(st.accession)} ;",
                f"    fhrs:originalVisibility {_lit(st.visibility)} .",
            ]
            fh.write("\n".join(lines) + "\n\n")
    return path


def export_curation_overlays(session: Session, out_dir: Path) -> Path:
    """CORRECTION plane: curation events as overlay assertions (prov:Revision
    of the original sample). Applied events assert the transition; open events
    are queue markers (status carried, no transition asserted)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / "curation-overlays.ttl"
    events = session.scalars(
        select(CurationEvent).order_by(CurationEvent.id)
    ).all()
    with path.open("w", encoding="utf-8") as fh:
        fh.write(_HEADER)
        fh.write("# CORRECTION plane — overlays over the original plane\n\n")
        for e in events:
            lines = [
                f"<{curation_event_uri(e.id)}>",
                "    a prov:Entity, fhrs:CurationEvent ;",
                f"    fhrs:wasOverlayOf <{sample_uri(_accession(session, e.sample_id))}> ;",
                f"    prov:wasRevisionOf <{sample_uri(_accession(session, e.sample_id))}> ;",
                f"    fhrs:curationAction {_lit(e.action)} ;",
                f"    fhrs:curationStatus {_lit(e.status)} ;",
                f"    fhrs:curationActor {_lit(e.actor)} ;",
            ]
            if e.rationale:
                lines.append(f"    fhrs:curationRationale {_lit(e.rationale)} ;")
            if e.resolved_at is not None:
                lines.append(
                    f"    prov:atTime {_lit(e.resolved_at.isoformat())}^^xsd:dateTime ;"
                )
            lines[-1] = lines[-1].rstrip(" ;") + " ."
            fh.write("\n".join(lines) + "\n\n")
    return path


def _accession(session: Session, sample_id: int) -> str:
    s = session.get(Sample, sample_id)
    return s.canonical_accession if s else f"unknown-{sample_id}"


def export_skos(geo, out_dir: Path, country_name: str) -> Path:
    """SKOS from the country profile: institutions as concepts (prefLabel +
    altLabel aliases), the country as the top concept."""
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / "skos.ttl"
    with path.open("w", encoding="utf-8") as fh:
        fh.write(_HEADER)
        fh.write("# SKOS — country aliases and institution vocabulary\n\n")
        fh.write(f"<{concept_scheme_uri()}> a skos:ConceptScheme ;\n")
        fh.write(f"    dct:title {_lit(country_name + ' FHRS vocabulary')} .\n\n")
        fh.write(f"<{country_concept_uri()}> a skos:Concept ;\n")
        fh.write(f"    skos:prefLabel {_lit(country_name)} ;\n")
        fh.write(f"    skos:inScheme <{concept_scheme_uri()}> .\n\n")
        for inst in geo.institutions:
            slug = inst.name.lower().replace(" ", "-")
            lines = [
                f"<{institution_uri(slug)}>",
                "    a skos:Concept ;",
                f"    skos:prefLabel {_lit(inst.name)} ;",
                f"    skos:inScheme <{concept_scheme_uri()}> ;",
                f"    skos:broader <{country_concept_uri()}> ;",
            ]
            if inst.aliases:
                # cap raised 10→25 (2026-12-22): KAUST alone carries 12+ aliases
                aliases = "; ".join(f"skos:altLabel {_lit(a)}" for a in inst.aliases[:25])
                lines.append(f"    {aliases} ;")
            if inst.ror:
                lines.append(f"    skos:exactMatch <{inst.ror}> ;")
            lines[-1] = lines[-1].rstrip(" ;") + " ."
            fh.write("\n".join(lines) + "\n\n")
        for alias in sorted(geo.country_aliases)[:200]:
            fh.write(
                f"<{country_concept_uri()}> skos:altLabel {_lit(alias)} .\n"
            )
    return path


def export_source_events(session: Session, out_dir: Path, *, limit: int = 5000) -> Path:
    """PROV plane: source events as provenance entities (fetch record + payload
    digest + tier verdict)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / "source-events.ttl"
    events = session.scalars(
        select(SourceEvent).order_by(SourceEvent.id).limit(limit)
    ).all()
    with path.open("w", encoding="utf-8") as fh:
        fh.write(_HEADER)
        fh.write("# PROV — ingest provenance (fetch record, payload digest, verdict)\n\n")
        for e in events:
            lines = [
                f"<{source_event_uri(e.id)}>",
                "    a prov:Entity, fhrs:SourceEvent ;",
                f"    prov:atTime {_lit(e.fetched_at.isoformat())}^^xsd:dateTime ;",
                f"    fhrs:source {_lit(e.source)} ;",
                f"    fhrs:accession {_lit(e.accession)} ;",
            ]
            if e.tier:
                lines.append(f"    fhrs:inclusionTier {_lit(e.tier)} ;")
            lines.append(f"    fhrs:payloadSha256 {_lit(e.payload_sha256)} ;")
            lines[-1] = lines[-1].rstrip(" ;") + " ."
            fh.write("\n".join(lines) + "\n\n")
    return path