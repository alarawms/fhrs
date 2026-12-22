# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users

Researchers discovering public genomic samples relevant to a configured country, and curators reviewing uncertain national-footprint assignments. These roles and their tasks are inferred from the user's request and repository evidence in auto mode.

## Product Purpose

FHRS provides a trustworthy national lens on public INSDC genomics. It helps users find samples, assess metadata completeness and provenance, export results, and review uncertain records without requiring archive-specific query knowledge.

## Positioning

FHRS combines country-configurable geographic and institutional inclusion, canonical cross-archive identity, non-destructive provenance, a shared statistics snapshot, and code-guarded curation. Agent proposals remain subordinate to deterministic checks and named human decisions.

## Operating Context

The application runs as a no-build web interface served by FastAPI, with PostgreSQL as the system of record. Curators use the `fhrs-curation` CLI for model review and human resolution. Country branding and rules come from the active country profile.

## Capabilities and Constraints

Public discovery is read-only and excludes curation/hidden records. Dashboard aggregates come only from statistics snapshots. Live OpenAI calls are opt-in; no API key or model quality is assumed. Full Arabic translation, map discovery, and OpenSearch deployment remain open follow-up work.

## Brand Commitments

The product name is FHRS. Country-provided names, local names, languages, and branding must remain configurable without code changes.

## Evidence on Hand

The real Saudi catalogue and fixture corpus are available for verification. No testimonials, performance claims, model-quality claims, or commercial claims are supplied.

## Product Principles

- Discovery leads to records and evidence, not just aggregate dashboards.
- Provenance and canonical identity are part of every record view.
- Deterministic code disposes; models only propose and humans resolve.
- Country customization must not require product-code changes.
- Missing metadata and unavailable services are stated honestly.

## Accessibility & Inclusion

The web interface targets keyboard-accessible semantic controls, responsive tables, visible focus, readable contrast, live status feedback, and country-provided local-language names.
