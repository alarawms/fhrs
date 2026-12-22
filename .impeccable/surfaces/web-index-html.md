---
version: 1
slug: "web-index-html"
primary_target: "web/index.html"
related_targets: ["web/app.js","web/styles.css"]
---

# FHRS discovery surface

Mode: Operate. Audience: researchers discovering public national genomic samples and curators checking uncertain records. Task: search, filter, inspect provenance, export, and review curation evidence. Constraints: no-build web, country-provided branding, public-only discovery, read-only curation.

## Direction contract

THESIS: A search-first national catalogue where records and evidence lead; not a statistics dashboard with a sample list appended.

OWN-WORLD: Neutral system typography, thin cool-gray rules, white/dark-native surfaces, and one deep teal action color. Compact controls and accessible dense tables inherit the incumbent utilitarian page.

STORY: Visitors understand the national collection, narrow it to relevant samples, inspect provenance, and export metadata. Curators use the same record language to inspect sanity findings and agent proposals.

FIRST VIEWPORT: Compact brand/header and three-view navigation, one clear page heading, a full-width search field with filters beneath, a slim snapshot summary, then visible results. Primary action is Search; record details open in a native dialog.

FORM: Extend the existing single-page static application; local extension, no concept seed. Signature interaction is URL-synchronized filtering with stale-request protection.

FINISH: unreviewed and undocumented is unfinished; this build ends with the finish review, the verdict, DESIGN.md, and every shipping raster carrying its provenance
