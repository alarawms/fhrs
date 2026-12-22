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
