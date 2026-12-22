"""URI scheme and vocabularies for the FHRS RDF export.

Two planes, never merged (owner directive — corrections are overlays):
- the ORIGINAL plane: frozen ingested state (samples, studies, source events)
- the CORRECTION plane: curation events as overlay assertions

Consumers compute effective state by layering applied overlays over the
original plane at query time (the SPARQL pattern ships with the gap reports).
"""

from __future__ import annotations

from urllib.parse import quote

# Override via Settings when a public base URL is assigned; the default keeps
# URIs stable and resolvable once the public plane goes live.
FHRS_BASE = "https://fhrs.alarawms.com/id"
VOCAB = "https://fhrs.alarawms.com/vocab#"

PROV = "http://www.w3.org/ns/prov#"
SKOS = "http://www.w3.org/2004/02/skos/core#"
DCT = "http://purl.org/dc/terms/"
RDFS = "http://www.w3.org/2000/01/rdf-schema#"
XSD = "http://www.w3.org/2001/XMLSchema#"

# fhrs: properties — ORIGINAL plane
INCLUSION_TIER = VOCAB + "inclusionTier"
INCLUSION_EVIDENCE = VOCAB + "inclusionEvidence"
NEEDS_GEO_CURATION = VOCAB + "needsGeoCuration"
ORIGINAL_VISIBILITY = VOCAB + "originalVisibility"
CENTER_NAME = VOCAB + "centerName"
SCIENTIFIC_NAME = VOCAB + "scientificName"
COUNTRY_RAW = VOCAB + "countryRaw"
COLLECTION_DATE = VOCAB + "collectionDate"
LAT = VOCAB + "lat"
LON = VOCAB + "lon"
STUDY = VOCAB + "study"
TAXON = VOCAB + "taxon"
CHECKLIST = VOCAB + "checklist"
CONTENT_BUCKET = VOCAB + "contentBucket"
# fhrs: properties — CORRECTION plane
CURATION_ACTION = VOCAB + "curationAction"
CURATION_ACTOR = VOCAB + "curationActor"
CURATION_RATIONALE = VOCAB + "curationRationale"
CURATION_STATUS = VOCAB + "curationStatus"
WAS_OVERLAY_OF = VOCAB + "wasOverlayOf"


def sample_uri(accession: str) -> str:
    return f"{FHRS_BASE}/sample/{quote(accession, safe='')}"


def study_uri(study_id: int) -> str:
    return f"{FHRS_BASE}/study/{study_id}"


def source_event_uri(source_event_id: int) -> str:
    return f"{FHRS_BASE}/source-event/{source_event_id}"


def curation_event_uri(event_id: int) -> str:
    return f"{FHRS_BASE}/curation-event/{event_id}"


def institution_uri(slug: str) -> str:
    return f"{FHRS_BASE}/institution/{quote(slug, safe='')}"


def taxon_uri(name: str) -> str:
    return f"{FHRS_BASE}/taxon/{quote(name, safe='')}"


def concept_scheme_uri() -> str:
    return f"{FHRS_BASE}/concept-scheme/fhrs"


def country_concept_uri() -> str:
    return f"{FHRS_BASE}/concept/fhrs-country"