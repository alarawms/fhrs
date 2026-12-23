# AGENTS.md — FHRS

Governing spec: **PROMPT.md** (non-negotiables N1–N9). Read it before changing
ingest, stats, curation, or country handling. If a change invalidates something this
file documents, update this file in the same commit.

## Commands

- Setup: `python3 -m venv .venv && .venv/bin/pip install -e '.[dev]'`
- Tests (fast): `.venv/bin/pytest tests/unit tests/property -q`
- Tests (Postgres integration): `docker compose up -d db && .venv/bin/pytest tests/integration -q`
- Stack: `docker compose up -d --build` (db + api + scheduler, web at :8081)
- Harvest one source: `docker compose exec api fhrs-harvest {ena|ncbi|ddbj} [--full] [--only-query KEY] [--max-per-query N]`
- Demo: `FHRS_DATABASE_URL=sqlite:///./db/demo.sqlite .venv/bin/python scripts/demo_ingest.py`
- Doctor (startup checks, N9): `.venv/bin/fhrs-doctor`
- Stats read model rebuild (N6): `.venv/bin/fhrs-stats build`
- Replay payloads locally after a parser change (N2): `.venv/bin/fhrs-harvest replay`
- Tier-C LLM curation (N8): `.venv/bin/fhrs-curate --dry-run --limit 10`, review
  the report, then drop `--dry-run` (add `--limit` caps per run). The LLM
  proposes via an OpenAI-compatible endpoint (`FHRS_LLM_BASE_URL` /
  `FHRS_LLM_API_KEY` / `FHRS_LLM_MODEL`; empty model = whatever the endpoint
  serves, discovered via GET /models); code guards dispose; malformed or failed
  LLM output fails safe to flag_for_review.

## Curation overlays and the LLM proposer (N8)

- Corrections are **overlays, never mutations** (owner directive): `resolve()`
  records the event only; the sample row keeps its ingested state forever.
  `effective_state()` (fhrs.curation.service) layers applied events in
  resolution order at read time; guards evaluate the effective state, so an
  approved sample cannot be re-approved and a human can hide it after.
- Read paths are overlay-aware: the queue endpoint (raw curation AND no applied
  overlay) and the public samples listing (raw public minus applied hide/reject
  overlays) use anti-joins. The stats snapshot still raw-counts (N6) until the
  KG read model lands.
- `fhrs-curate` runs the proposer against the live queue: OpenAI-compatible
  endpoint, temperature 0, per-run `--limit` cap, `--dry-run` report-first mode.
  Every proposal passes through the code guards; violations are logged, not
  applied. The original data never changes — the event log IS the correction.
- **Deterministic fast path** (on by default; `FHRS_CURATION_FAST_PATH=false`
  disables): a sample whose evidence rules are all the strong `institution`
  rule and whose `center_name` uniquely matches one profiled institution with
  `country_check=False` resolves to `approve_geo` with **no LLM call** — same
  guards, same overlay events, same frozen originals. Ambiguous, unmatched,
  hint-only (`institution_hint_only`) and hint-grade matches still go to the
  LLM. The LLM's job is judgment on ambiguity, not dictionary lookup; this
  clears ~97% of the live Tier-C queue at DB speed.
- `fhrs-rdf` exports the canonical model to Turtle in two planes (original +
  corrections), never merged: `fhrs-rdf --out data/build/rdf`. Consumers layer
  applied overlays over the original plane at query time (SPARQL pattern ships
  with the gap reports).

## Curation API (N8 over HTTP)

- `GET /api/v1/curation/queue` — curation-queue samples (optional `tier` filter,
  paginated); each hit carries `evidence_rules`, `center_name`, `scientific_name`
  so an external agent can verify without extra round-trips.
- `POST /api/v1/curation/propose` — body `{sample_id, action, actor, actor_kind,
  rationale, apply}`; the same code guards run for human and agent actors;
  violations → 422 with the violation list. `apply=false` queues the proposal
  as an open event for human resolution.
- `POST /api/v1/curation/resolve` — approve/reject an open event (409 if already
  resolved).
- `GET /api/v1/curation/events` — the curation audit log.

## The one switch

Root `.env` → `FHRS_COUNTRY_CODE`. Everything country-specific lives in
`countries/<code>/` + `countries/<code>.yaml` — never in Python. Add a country by
copying `countries/template.yaml` and its data directory; no code changes allowed.

Data-directory resolution: defaults assume a repo checkout; deployed (pip-installed)
images set `FHRS_COUNTRIES_DIR`, `FHRS_REGISTRY_PATH`, `FHRS_WEB_DIR` instead — see
docker-compose.yml. Never derive these from the package's `__file__`.

## Rules of the house

- `fhrs.rules` is pure: no I/O, no settings access. Heavily property-tested.
- Null never overwrites non-null in merges (N1) — property test must stay green.
- Aggregates come only from the stats snapshot (N6). Do not add ad-hoc counts to the API.
- Curation actions pass code guards (N8); prompt text is not a safety boundary.
- Trunk-based: short-lived branches onto `main`, deploy only from `main` (N7).
