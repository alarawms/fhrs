# FHRS — a national lens on public genomics

FHRS harvests public INSDC records (ENA / NCBI / DDBJ), keeps the records that belong
to **one country**, and serves a trustworthy catalogue of that country's genomic
footprint — built to stay correct when metadata is scarce, inconsistent, or wrong.

The country is a single switch: `FHRS_COUNTRY_CODE` in the root `.env`. Geography,
gazetteer, institution aliases, branding, and languages all follow from
`countries/<code>/`.

## Why

Public archives are global; the questions a country asks of its data are not. National
institutions submit under many names, coordinates arrive in every format INSDC has ever
permitted, and a third of records lack the fields a naive filter needs. FHRS treats
those as first-class engineering constraints (see `PROMPT.md`, non-negotiables N1–N9,
each learned from a production failure in the predecessor system).

## Quick start

```bash
docker compose up -d --build        # db + api + scheduler; web UI and API on :8081
# or locally:
python3 -m venv .venv && .venv/bin/pip install -e '.[dev]'
.venv/bin/pytest tests/unit tests/property -q
.venv/bin/python scripts/demo_ingest.py   # fixture payloads → stats snapshot
```

Then open `http://localhost:8081/` — the page renders the active country's lens.

## Discovery and export

The Discover view searches canonical accessions, aliases, scientific names, centers,
and study metadata. Filters and sort state are mirrored in the URL for shareable
searches. Record dialogs expose aliases, archive links, inclusion evidence, source
events, and attribute provenance. Overview aggregates come only from the current
stats snapshot; search totals describe the current filtered database query.

`GET /api/v1/samples` supports:

- `q`, `tier`, `content_bucket`, `has_coords`, `marine_eez`, and `study_linked`
- `sort=accession|scientific_name|center_name|collection_date|created_at`
- `order=asc|desc`, `limit` (1–200), and `offset`

`GET /api/v1/samples/{accession}` accepts a canonical accession or alias and returns
only public records. `GET /api/v1/samples.csv` applies the same filters and exports up
to 10,000 public rows. Search wildcard characters are treated literally.

The Curation view is read-only. It shows deterministic findings and agent proposals;
it intentionally has no unauthenticated mutation endpoint.

## Harvesting (Stage 1)

All three INSDC archives harvest through the same payload store + ingest pipeline:

```bash
docker compose exec api fhrs-harvest ena      # ENA Portal (country + geo-box + center queries)
docker compose exec api fhrs-harvest ncbi     # E-utilities BioSample (esearch → efetch chunks)
docker compose exec api fhrs-harvest ddbj     # DDBJ search API (date-windowed under the 10k cap)
```

Each source keeps per-query cursors (`harvest_states`): ENA and DDBJ incrementals are
bounded by a real server-side date filter; NCBI's date filters do not constrain the
discovery terms, so its runs re-walk the corpus and lean on idempotent ingest. The
`scheduler` service runs all three every `FHRS_HARVEST_INTERVAL_HOURS` (default 24).
The same physical sample arriving from several archives is one canonical record —
the shared INSDC numeric accession is the dedup key (`SAMN… ≡ SAMEA… ≡ SAMD…`).

## Evidence-bound agentic curation

Run deterministic checks without any external model:

```bash
fhrs-curation scan --limit 50
fhrs-curation evaluate                 # six offline cases; no network or key
```

Enable live OpenAI Responses reviews in the root `.env`:

```bash
FHRS_OPENAI_API_KEY=...
FHRS_OPENAI_MODEL=...
# Optional: OpenAI-compatible endpoint and timeout
FHRS_OPENAI_BASE_URL=https://api.openai.com/v1
FHRS_OPENAI_TIMEOUT_S=30
```

Then create a proposal and resolve it as a named human:

```bash
fhrs-curation review SAMEA...                    # never changes sample visibility
fhrs-curation resolve EVENT_ID --actor "Name" --approve
fhrs-curation resolve EVENT_ID --actor "Name" --reject
fhrs-curation evaluate --live                    # requires key + model
```

With Docker, run the same commands as `docker compose exec api fhrs-curation ...`.
Live mode exits with an actionable error if the key or model is missing. HTTP errors,
refusals, incomplete output, malformed JSON, and schema violations fail closed.

The model receives only an allowlisted record context: accession/aliases, tier and
visibility, raw country, coordinates, collection date, scientific and center names,
study metadata, checklist/content bucket, library strategy, structured inclusion
evidence, and deterministic findings. Raw payloads, sequence files, and API keys are
not sent. The Responses API uses a strict JSON schema with field citations.

Agent confidence has no authority. Existing N8 guards run for every proposal;
deterministic errors block geo-approval, and HIDE/UNHIDE remain human-only. Valid
proposals stay `open`; invalid proposals are stored as `rejected` with their guard
violations. Only `fhrs-curation resolve` applies a transition, and it records the
human actor in the audit JSON.

Evaluation reports exact action accuracy, field-citation validity, policy compliance,
and consistency with deterministic errors. Offline fixtures test the harness, not
model quality. Live scores require human-labeled calibration before operational use.

## Add your country

1. `cp countries/template.yaml countries/<CC>.yaml` (ISO alpha-2, lowercase file)
2. Fill it in and create `countries/<cc>/` with the four data files it points at.
3. Set `FHRS_COUNTRY_CODE=<CC>` in `.env`. Restart. That's the whole show.

## Layout

- `PROMPT.md` — the governing build spec (read this first)
- `countries/` — per-country profiles + data (aliases, institutions, gazetteer, boundary)
- `registry/checklists.yaml` — checklist → content-type registry (data, coverage-tested)
- `src/fhrs/{rules,core,connectors,harvest,stats,curation,api}` — enforced boundaries
- `src/fhrs/curation/evals.jsonl` — versioned offline/live curation evaluation cases
- `tests/{unit,property,integration}` — invariants from PROMPT.md §Acceptance
