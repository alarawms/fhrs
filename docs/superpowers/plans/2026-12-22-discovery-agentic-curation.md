# FHRS Discovery and Agentic Curation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [x]`) syntax for tracking.

**Goal:** Build searchable, filterable, exportable national sample discovery and an evaluated OpenAI-assisted curation workflow whose proposals remain behind deterministic and human gates.

**Architecture:** Extend the existing FastAPI/SQLAlchemy read API and no-build web application. Add a curation-local deterministic sanity scanner, an httpx OpenAI Responses client with strict Pydantic/JSON-schema output, and audited open proposals stored in the existing `curation_events` table; only named humans apply transitions through the existing service.

**Tech Stack:** Python 3.12, FastAPI, SQLAlchemy 2, Pydantic 2, httpx, pytest, vanilla HTML/CSS/JavaScript, native `<dialog>`.

**Spec:** `docs/superpowers/specs/2026-12-22-discovery-agentic-curation-design.md`

## Global Constraints

- No new runtime dependency and no web build step; ruff line length 100.
- Public search/export never expose curation or hidden samples.
- Dashboard aggregates come only from the stats snapshot (N6).
- Agent reviews never apply visibility transitions; existing N8 guards always run.
- Country behavior comes from the active profile; no Saudi-specific Python or JS.
- Import-linter layers and all existing unit/property/integration tests stay green.
- Live model calls are opt-in; tests never require network or an API key.

## Review Focus

1. Archive text containing `%`, `_`, HTML, or prompt injection must remain literal data, not alter search, DOM structure, or instructions. → Tasks 1, 3, and 5 tests.
2. Alias matches and curation visibility changes must return one canonical public record and never leak a hidden/curation record. → Task 1 tests.
3. OpenAI refusals, truncation, non-200 responses, invalid JSON, and schema mismatches must fail closed without creating an open proposal. → Task 3 tests.
4. Confidence and valid JSON must not bypass action guards, deterministic errors, or human-only actions. → Tasks 3 and 4 tests.
5. Empty results, stale AJAX responses, mobile tables, keyboard dialog dismissal, and failed fetches must leave an understandable UI. → Task 5 browser checks.

---

### Task 1: Discovery query, detail, and CSV API

**Files:**
- Create: `src/fhrs/api/discovery.py`, `tests/unit/test_discovery_api.py`
- Modify: `src/fhrs/api/main.py`, `tests/unit/test_api.py`

**Interfaces:**
- Produces: `search_samples(session, *, q, tier, content_bucket, has_coords, marine_eez, study_linked, sort, order, limit, offset) -> tuple[int, list[Sample]]`.
- Produces: `sample_payload(sample, *, detailed: bool) -> dict`, shared by list/detail/curation views.
- GET `/api/v1/samples` accepts `q`, `tier`, `content_bucket`, `has_coords`, `marine_eez`, `study_linked`, `sort=accession|scientific_name|center_name|collection_date|created_at`, `order=asc|desc`, `limit`, and `offset`.
- GET `/api/v1/samples/{accession}` returns one public canonical or aliased record with study, aliases, evidence, source events, and attribute provenance; unknown/non-public records return 404.
- GET `/api/v1/samples.csv` applies the same filters and streams at most 10,000 public rows with a stable metadata header.

- [x] **Step 1:** Write failing API tests for free text across organism/center/study, alias identity, all filters combined, sort/order, pagination totals, detail provenance, CSV content, and public-only behavior. Include literal `%` and `_` search cases.
- [x] **Step 2:** Run `.venv/bin/pytest tests/unit/test_discovery_api.py -q`; expect import/404 failures.
- [x] **Step 3:** Implement escaped parameterized SQLAlchemy `ilike` search with an alias/study join, explicit public visibility, deterministic secondary ordering by accession, shared serialization, and CSV via `csv.writer`/`StreamingResponse`.
- [x] **Step 4:** Run the new tests and `tests/unit/test_api.py`; expect PASS with the existing public sample total unchanged.
- [x] **Step 5:** Run ruff and the full fast suite, then commit `feat(api): add sample discovery and export`.

### Task 2: Deterministic sanity scanner and strict OpenAI client

**Files:**
- Create: `src/fhrs/curation/sanity.py`, `src/fhrs/curation/openai.py`
- Create: `tests/unit/test_curation_sanity.py`, `tests/unit/test_openai_reviewer.py`
- Modify: `src/fhrs/core/config.py`, `pyproject.toml`

**Interfaces:**
- Produces: `SanityFinding(field: str, severity: Literal["info","warning","error"], message: str)` and `scan_sample(sample) -> list[SanityFinding]`.
- Produces: `AgentProposal` with `action`, `confidence`, `assessment`, `rationale`, and `findings`; each model finding cites an allowlisted metadata field.
- Produces: `OpenAIReviewer(api_key, base_url, model, timeout_s=30, transport=None).review(context: dict) -> ReviewResult`, where `ReviewResult` contains the proposal, response id, model, and prompt version.
- Settings: `openai_api_key: str | None`, `openai_base_url="https://api.openai.com/v1"`, `openai_model: str | None`, `openai_timeout_s=30`.

- [x] **Step 1:** Write failing sanity tests for half-missing/out-of-range coordinates, invalid/future full dates, missing Tier-C institution evidence, missing checklist, and a clean Tier-C record. Use fixed dates in assertions.
- [x] **Step 2:** Write failing client tests with fake httpx transports: assert POST `/responses`, bearer authentication, strict `text.format`, and parsed valid output; cover refusal, incomplete, HTTP error, malformed JSON, and schema rejection.
- [x] **Step 3:** Run both test modules; expect missing-module failures.
- [x] **Step 4:** Implement the scanner and direct Responses client. Generate the strict schema from Pydantic models, require completed output, traverse message content explicitly, and never log the API key or raw payload.
- [x] **Step 5:** Run both modules, ruff, and import-linter; expect PASS. Commit `feat(curation): add sanity checks and OpenAI reviewer`.

### Task 3: Audited proposals, human resolution, and evaluation CLI

**Files:**
- Create: `src/fhrs/curation/agent.py`, `src/fhrs/curation/evaluate.py`, `src/fhrs/curation/cli.py`, `src/fhrs/curation/evals.jsonl`
- Create: `tests/unit/test_agent_review.py`, `tests/unit/test_curation_evaluate.py`
- Modify: `src/fhrs/curation/service.py`, `pyproject.toml`

**Interfaces:**
- Produces: `review_sample(session, sample, reviewer) -> CurationEvent`; valid proposals remain `open`, invalid proposals become `rejected`, and neither changes sample visibility.
- Produces: `evaluate_reviewer(reviewer, cases: list[dict]) -> dict` with case results and aggregate action accuracy/citation/guard/consistency rates.
- CLI: `fhrs-curation scan [--limit N]`, `review ACCESSION`, `resolve EVENT_ID --actor NAME (--approve|--reject)`, and `evaluate [--live]`.
- `CurationEvent.rationale` stores a JSON object containing prompt version, model/response id, proposal, deterministic findings, and guard violations; existing consumers remain compatible because the column is text.

- [x] **Step 1:** Write failing service tests proving valid Tier-C review opens an event without applying it, deterministic error blocks approval, Tier-A/hide proposals are rejected, and human `resolve` applies or rejects through existing transitions.
- [x] **Step 2:** Write failing evaluation tests for exact action scoring, invalid field citations, guard violations, deterministic-error conflicts, and a prompt-injection case whose metadata must remain inert.
- [x] **Step 3:** Run the new tests; expect missing-module failures.
- [x] **Step 4:** Implement review persistence, named-human CLI resolution, the six JSONL cases from the spec, offline fixture evaluation, and opt-in live evaluation. Missing live configuration exits nonzero with an actionable message.
- [x] **Step 5:** Run the new tests plus existing curation/policy tests; expect PASS and no visibility change from `review_sample`.
- [x] **Step 6:** Run ruff/import-linter and commit `feat(curation): add guarded review workflow and evals`.

### Task 4: Read-only curation workbench API

**Files:**
- Create: `src/fhrs/curation/views.py`, `tests/unit/test_curation_api.py`
- Modify: `src/fhrs/api/main.py`, `src/fhrs/api/discovery.py`

**Interfaces:**
- Produces: GET `/api/v1/curation?limit&offset` returning curation-queue rows, deterministic findings, and latest proposal metadata.
- Produces: GET `/api/v1/curation/{accession}` returning detailed record context and chronological curation events for that queue row only.
- `/config` gains `features.agent_curation_configured` as a boolean; credentials and model endpoint details are never returned.

- [x] **Step 1:** Write failing tests for queue totals, latest-event decoding, malformed legacy rationale fallback, detail isolation, and config feature false/true without secret exposure.
- [x] **Step 2:** Run the test module; expect 404/missing-field failures.
- [x] **Step 3:** Implement read-only views using the discovery serializer and sanity scanner; do not add web mutation routes.
- [x] **Step 4:** Run API/curation tests, ruff, and the fast suite; expect PASS.
- [x] **Step 5:** Commit `feat(api): add read-only curation workbench`.

### Task 5: Accessible discovery and curation web application

**Files:**
- Modify: `web/index.html`, `web/app.js`
- Create: `web/styles.css`, `tests/unit/test_web_assets.py`

**Interfaces:**
- Discover: semantic GET form, composable filters, explicit submit/reset, result count, sortable columns, previous/next pagination, CSV link, and detailed native dialog.
- Overview: existing snapshot cards plus tier/content visualizations from `/api/v1/stats` only.
- Curation: queue rows, deterministic findings, agent proposal/rationale/status, and configuration guidance; no mutation controls.
- URLs mirror search state; all archive strings enter the DOM through `textContent` or safe attribute assignment.

- [x] **Step 1:** Write failing static asset tests for semantic landmarks/forms/table/dialog, external stylesheet/script presence, no inline event handlers, and safe DOM construction (`innerHTML` forbidden for archive content).
- [x] **Step 2:** Run the asset tests; expect missing-element failures.
- [x] **Step 3:** Implement the three-view interface with responsive stacked table labels, 48px form targets, visible focus, live status regions, request cancellation/sequence guards, native `showModal()`, and non-JS search fallback to `/api/v1/samples`.
- [x] **Step 4:** Run asset and Python tests; expect PASS. Rebuild compose and exercise search/filter/detail/export/curation against the live Saudi database at `:8081`.
- [x] **Step 5:** Browser-check desktop/mobile layout, keyboard navigation, empty/error states, and prompt-injection-like text. Record unavailable browser tooling honestly if only HTTP checks are possible.
- [x] **Step 6:** Commit `feat(web): add discovery and curation workbench`.

### Task 6: Documentation and whole-branch verification

**Files:**
- Modify: `README.md`, `AGENTS.md`, `docs/superpowers/plans/2026-12-22-discovery-agentic-curation.md`
- Modify only if behavior changes require it: `PROMPT.md`

- [x] **Step 1:** Document search parameters, CSV limits, OpenAI environment setup, data sent to the model, CLI review/resolution, offline/live eval commands, and the human-only application boundary.
- [x] **Step 2:** Run deterministic scan against the live database and save no runtime output into Git; report actual findings separately.
- [x] **Step 3:** Run `ruff check`, `ruff format --check`, `lint-imports`, all unit/property tests, Postgres integration tests, asset generation, and real HTTP smoke checks. If an OpenAI key is unavailable, mark live model evaluation unverified.
- [x] **Step 4:** Review `git diff main...HEAD`, commit documentation, and leave the branch clean with exact commit SHAs and verification results.
