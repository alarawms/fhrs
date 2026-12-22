# FHRS discovery and evidence-bound agentic curation

## Intent

FHRS should help a researcher answer "what genomic data relevant to this country
exists, is it usable for my question, and where did this metadata come from?"
without requiring archive-specific query knowledge. Curators need the same record
view plus an auditable way to resolve uncertain national-footprint assignments.

The current UI displays only aggregate tables. The API lists twenty public samples
without search, filtering, record details, or export. Curation guards exist, but no
LLM client, review workflow, or evaluation harness is wired to them.

## Users and success

- Researchers can search by accession, organism, institution, or study; narrow by
  tier, content type, coordinates, marine status, and study linkage; inspect a
  canonical record and its provenance; and export the filtered metadata as CSV.
- Curators can inspect the curation queue, deterministic sanity findings, and agent
  proposals. An LLM may propose an action but cannot directly change visibility.
- Operators can enable an OpenAI-compatible Responses endpoint through environment
  variables, run deterministic scans without an API key, and compare model behavior
  against versioned evaluation cases.

This branch is successful when all three workflows run against the real fixture
corpus and the live Saudi database, with the existing N1-N9 invariants green.

## Product choices

### Discovery

Keep the no-build static web application and FastAPI/SQLAlchemy stack. Implement
parameterized Postgres/SQLite search directly in the API for this slice. OpenSearch
remains the scaling path in the existing Stage-2 plan; it is not a prerequisite for
useful discovery at the current catalogue size.

Public search includes canonical accession, aliases, scientific name, center name,
study accession, and study title. Filters are composable and shareable through URL
query parameters. Search result counts describe the current query, not catalogue
aggregates; all dashboard aggregates continue to come from the stats snapshot (N6).

The UI has three views: Discover, Overview, and Curation. Discover provides a
semantic GET search form, explicit filter submission, sortable results, pagination,
CSV export, and a native accessible record dialog. Record details include aliases,
study, checklist, collection metadata, inclusion evidence, source events, and
attribute provenance. External links use `textContent` and validated accession
values; archive metadata is never injected as HTML.

### Evidence-bound agentic curation

The workflow is deliberately narrower than a free-roaming agent:

1. FHRS builds a small allowlisted record context. Raw payloads and sequence files
   are not sent to the model.
2. Deterministic checks report missing or contradictory fields, invalid coordinates
   or dates, absent institution evidence, and checklist/content inconsistencies.
3. An OpenAI Responses request uses a strict JSON schema. The model returns an
   allowed action, confidence, concise rationale, overall assessment, and findings
   that cite fields from the supplied context.
4. FHRS validates the schema and business rules. Existing N8 guards are mandatory;
   an agent cannot hide or unhide, approve a non-curation record, approve without
   institution evidence, or approve when deterministic checks find an error.
5. Valid proposals are stored as open `CurationEvent` rows. Rejected proposals are
   stored as rejected with guard violations for audit. No agent review changes the
   sample. A named human resolves an open proposal through the CLI and the existing
   transition service.

The API key remains server-side. Configuration is `FHRS_OPENAI_API_KEY`,
`FHRS_OPENAI_BASE_URL` (default `https://api.openai.com/v1`),
`FHRS_OPENAI_MODEL`, and `FHRS_OPENAI_TIMEOUT_S`. The model is required when live
review is invoked; there is no silent fallback model. HTTP errors, refusals,
incomplete responses, malformed JSON, and schema violations become explicit failed
reviews, never approvals.

### Evaluation

Versioned JSONL cases cover a valid Tier-C approval proposal, missing institution
evidence, impossible coordinates, a future collection date, a public Tier-A record,
and prompt injection embedded in archive metadata. Offline tests use fake
transports and exact assertions. An optional live eval sends the same contexts to
the configured model and reports action accuracy, citation validity, guard
compliance, and consistency with deterministic errors. Human-labeled cases remain
the calibration standard; a model judging itself is not ground truth.

A deterministic `scan` command evaluates real queue rows without external calls.
This separates data-quality facts from model-quality evaluation.

## Novel contribution to develop

The novel element is the combination of evidence-cited model findings, deterministic
sanity facts, and policy-gated human resolution in a country-configurable genomic
lens. Confidence affects presentation only; it never expands agent authority. The
same counterfactual cases can be replayed across countries and model versions, so
curation behavior is evaluated as part of the national lens rather than as a prompt
benchmark detached from the data.

## Non-goals for this branch

- Autonomous visibility changes, LLM-generated SQL, or arbitrary database tools.
- Sending sequence data, API keys, or unrestricted raw payloads to a model.
- OpenSearch deployment, map tiles, DOI minting, authentication UI, or public
  self-service curation mutations.
- Claiming live model quality without an API key and a labeled evaluation run.

## Follow-up product ideas

- Boundary/EEZ map with grid aggregation and bounding-box filtering.
- Natural-language discovery compiled to a fixed filter schema, never raw SQL.
- Study-centric pages, saved searches, and accession-list upload.
- OpenSearch read path with the planned transactional outbox and degraded state.
- Curator authentication, batched review, inter-annotator agreement, and active
  learning from human resolutions.

## Constraints

- Root country configuration remains the only country switch; no Saudi-specific
  Python or JavaScript.
- `fhrs.rules` stays pure; API, curation, harvest, and stats boundaries stay green.
- Public discovery never exposes curation or hidden records.
- Search/export are read-only. Agent proposals never auto-apply.
- No new runtime dependency is needed: `httpx`, Pydantic, FastAPI, and SQLAlchemy
  are already present. Web remains vanilla HTML/CSS/JS.

## References

- ENA advanced search demonstrates metadata filters, selectable return fields, and
  JSON/TSV report export: https://ena-browser-docs.readthedocs.io/en/latest/browser/search/advanced.html
- OpenAI Structured Outputs requires explicit handling of refusals, incomplete
  responses, API errors, and business rules beyond the schema:
  https://platform.openai.com/docs/guides/structured-outputs
- OpenAI evaluation guidance recommends task-specific datasets, automated metrics,
  human calibration, and adversarial cases:
  https://platform.openai.com/docs/guides/evaluation-best-practices
- Recent geospatial FAIR work similarly recommends hybrid validation,
  confidence-aware workflows, AI provenance, and human stewardship:
  https://www.nature.com/articles/s41597-026-07575-8

## Assumptions made in auto mode

- The first implementation uses direct database search; OpenSearch is a follow-up.
- Curation mutations stay in the CLI so this branch does not introduce an
  unauthenticated public mutation endpoint or CSRF surface.
- The UI is English for this slice while preserving country-provided local names
  and RTL-friendly CSS; full Arabic translation is a separate content task.
- Live OpenAI calls are opt-in and will be reported as unverified if no credential
  is available.
