# Reconciliation: FHRS first full cycle vs the seqdb reference

**Date:** 2026-11-30 · **FHRS snapshot built:** 2026-11-26T20:48Z (re-bucketed
2026-11-30T10:35Z after registry #6) · **seqdb reference:** the v2-paper-verified
numbers read from the running seqdb service on 2026-11-24 — four days before this
harvest began, so upstream corpus growth is negligible and every delta below is
*definitional or engineering*, not archival growth.

## Headline

| Metric                | seqdb (2026-11-24) | FHRS (2026-11-30) | Δ        |
| --------------------- | -----------------: | ----------------: | -------: |
| Public samples        | 61,010             | 78,190            | +17,180  |
| · Tier A (explicit)   | 59,205             | 76,115            | +16,910  |
| · Tier B (coords)     | 1,805              | 2,075             | +270     |
| Tier C (in curation)  | (n/a — see below)  | 27,271            |          |
| Studies               | 1,257              | 1,203             | −54      |
| With coordinates      | 31,959 (52%)       | 49,217 (63%)      | +17,258  |
| Marine (EEZ)          | 4,901              | 4,911             | +10      |
| With collection date  | —                  | 72,572 (93%)      |          |
| Unmapped checklists   | (silent "other")   | 0 (loud → mapped) |          |

Provenance (public samples by alias composition): ENA-only 72,239 · NCBI-only
4,697 · DDBJ-only 571 · multi-source 683. Tier C by source: NCBI 18,254 · ENA
8,468 · DDBJ 541 · mixed 8.

Evidence rules behind public rows (no over-matching): `country_alias` 76,115 ·
`coordinates` 2,075 · (`coordinates_outside_country` appears as *secondary*
evidence on 1,240 tier-A rows).

## Where the +17,180 comes from

**+5,268 — union gain (fully explained).** NCBI (+4,697) and DDBJ (+579) carry
Saudi records ENA does not list. Cross-archive dedup folds mirrored listings into
one canonical row: of NCBI's 58,090 ingested events, 34,538 resolved to existing
samples (mirror overlap), 22,951 created new rows (mostly Tier-C institution
hits), and DDBJ created only 1,103 (it mirrors almost fully).

**+11,912 — ENA-side delta (the open item).** FHRS's ENA-only public count
(72,922) already exceeds seqdb's *all-source* public count (61,010). Candidate
explanations, with what would resolve each:

1. **seqdb's own accounting (N6 scar).** The 61,010 came from seqdb's stats
   snapshot; the v2 paper work proved its running service held divergent numbers
   across endpoints (semantic-count fix `806f522`). FHRS recomputes from
   canonical rows only. *Resolves with:* re-run seqdb's independent SQL
   recomputation and compare query-by-query.
2. **Query coverage.** FHRS runs every country alias with a wire-verified or
   safe default form (14 spellings), the padded geo-box, and ~50 institution
   center queries, all profile-driven; seqdb's ENA query set was hand-listed and
   may have been narrower. *Resolves with:* diff seqdb's actual ENA query list
   against `countries/sa/aliases.yaml` (`ena_queries` + defaults).
3. **Inclusion-rule drift.** The rules were ported, but subtle differences exist
   (e.g. the city-first "Jeddah, Saudi Arabia" fallback lives in FHRS's
   connector layer, not in `normalise_country`; ENA rows carrying that form in
   `country` would be *dropped* here — wrong direction for the delta, but worth
   enumerating). *Resolves with:* run both classifiers over the same payload
   sample and diff verdicts.

## Engineering events during the cycle (all fixed and merged)

- ENA crashed on an ISO-8601 **interval collection_date** (varchar 32 → 96,
  migration 0004; `885b0d0`).
- An Arabic profile alias became a **whole-corpus NCBI query** (390k+ ids);
  non-ASCII aliases now require wire-verified overrides (#4, `4f8e9c6`); 150,655
  noise events + payloads purged in a verified time window.
- Purge exposed **unindexed FK columns** on `source_events` referencers (50-min
  delete → seconds; migration 0005) and two zombie backends; integration suite
  now uses its own `fhrs_test` DB (#5, `11a757d`).
- DDBJ surfaced **33 unmapped checklist forms** (4,990 occurrences, top
  `MIGS.ba.6.0` ×3,904) through the loud queue; reviewed and mapped (#6,
  `c5a0680`), payloads re-bucketed by local replay (N2), queue drained.

## Bottom line

FHRS's first corpus is larger and measurably richer than the seqdb reference it
replaces: +28% public samples, coordinate coverage 52% → 63%, zero silent
checklist bucketing, one canonical row per physical sample across all three
archives, and an auditable conflict trail (67,876 `conflict_kept` decisions —
first-writer-wins, never silent overwrite). The single unexplained number is
the ENA-side +11,912; resolving it needs seqdb's own recomputation (item 1
above) and is the last open question before publication.
