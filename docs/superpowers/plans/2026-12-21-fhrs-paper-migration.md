# Plan — migrate the lens paper to FHRS (2026-12-21)

**Goal (user directive):** migrate the paper's platform from SeqHub (seqdb repo) to FHRS,
run the full pipeline A–Z, rerun every analysis the data supports, update the paper to
describe FHRS, and git-version everything.

## Scope decisions (grounded in the code, not docs)

- FHRS today = Stage 0+1: harvest/inclusion/dedup/stats, policy-guarded curation service
  (no LLM agents deployed; Stage 3). The paper must describe what exists.
- FHRS is **sample-level**: no runs/experiments/files tables → the V2 runs/TB panel is
  dropped; `library_strategy` IS a sample field → strategy analysis stays.
- No DOI field on studies (Stage 4 future) → V2's "0 DOIs" claim is not reproducible;
  paper states DOI tracking as future work instead.
- No archive `source_updated_at` on samples → V2's submission-by-origin-year chart is
  replaced by a clearly-labelled **first-seen** growth series (local `created_at`).
- N4 gives study-less counts directly (`study_id IS NULL`) — no placeholder-row footnote.
- N1–N9 each map to a production scar from the first-generation system: the paper's
  self-audit story becomes "operated v1, measured its failures, rebuilt with invariants".

## Steps

1. Bring the stack up (done: db network was lost; api recreated; scheduler parked so the
   due weekly cycle cannot race the manual full run).
2. Full harvest ENA → NCBI → DDBJ (`--full`), background task `bash-bpy1nhuu`,
   log `build/harvest-az-2026-12-21.log`.
3. Extend `fhrs.stats` (N6: all paper numbers from the snapshot) with: FAIR-ready proxy,
   strategy distribution, top institutions + national-origin flag (via
   `rules.geo.match_institution`), pathogen-by-origin, study-less count, dedup counters,
   first-seen growth. Tests first; independent-recomputation invariant extended.
4. After harvest: `fhrs-harvest replay` (N2) if needed, `fhrs-stats build`, verify live
   `/api/v1/stats` == snapshot == numbers.json.
5. Paper: `paper/` in this repo (OUP template), rewritten for FHRS; figures regenerated
   from `numbers.json` only; `paper/TIMELINE.md` continues the seqdb timeline.
6. Commits on `feat/fhrs-paper`, squash-merge to main (local, per N7), push to GitHub.

## Verification gates

- `pytest tests/unit tests/property -q` green; integration vs Postgres when db is up.
- Every paper number traceable to `numbers.json` (N6) — no hand-written aggregates.
- Every mechanism claim cites FHRS code verified in this session.
