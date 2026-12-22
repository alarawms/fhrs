#!/usr/bin/env python3
"""Draw the FHRS end-to-end logic from the implemented pipeline."""

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "figures"

COLORS = {
    "config": "#E8F0FE",
    "harvest": "#E7F4F1",
    "process": "#F2F4F7",
    "tier_a": "#E8F5E9",
    "tier_b": "#E0F2F1",
    "tier_c": "#FFF4D6",
    "drop": "#FDECEC",
    "curation": "#FFF0E0",
    "serve": "#F0EAF8",
}
EDGE = "#344054"


def box(ax, x, y, w, h, title, body, color, title_size=10, body_size=8.2):
    patch = FancyBboxPatch(
        (x, y),
        w,
        h,
        boxstyle="round,pad=0.025,rounding_size=0.08",
        linewidth=1.1,
        edgecolor=EDGE,
        facecolor=color,
        zorder=3,
    )
    ax.add_patch(patch)
    ax.text(
        x + 0.16,
        y + h - 0.16,
        title,
        ha="left",
        va="top",
        fontsize=title_size,
        fontweight="bold",
        color="#101828",
        zorder=4,
    )
    ax.text(
        x + 0.16,
        y + h - 0.48,
        body,
        ha="left",
        va="top",
        fontsize=body_size,
        color="#344054",
        linespacing=1.35,
        zorder=4,
    )
    return patch


def arrow(ax, start, end, *, dashed=False, connectionstyle="arc3", label=None, label_pos=None):
    patch = FancyArrowPatch(
        start,
        end,
        arrowstyle="-|>",
        mutation_scale=12,
        linewidth=1.15,
        linestyle="--" if dashed else "-",
        color="#667085",
        connectionstyle=connectionstyle,
        shrinkA=3,
        shrinkB=3,
        zorder=2,
    )
    ax.add_patch(patch)
    if label:
        x, y = label_pos or ((start[0] + end[0]) / 2, (start[1] + end[1]) / 2)
        ax.text(x, y, label, fontsize=7.8, color="#475467", ha="center", va="bottom")


def main():
    matplotlib.rcParams.update({"font.family": "DejaVu Sans", "svg.fonttype": "none"})
    fig, ax = plt.subplots(figsize=(16, 12))
    fig.patch.set_facecolor("white")
    ax.set_xlim(0, 16)
    ax.set_ylim(0, 12)
    ax.axis("off")

    ax.add_patch(FancyBboxPatch((0.15, 7.85), 15.7, 3.25, boxstyle="round,pad=0.02", facecolor="#FAFCFF", edgecolor="#D9E4F5", linewidth=0.8))
    ax.add_patch(FancyBboxPatch((0.15, 2.65), 15.7, 4.95, boxstyle="round,pad=0.02", facecolor="#FCFDFC", edgecolor="#DDE8E2", linewidth=0.8))
    ax.add_patch(FancyBboxPatch((0.15, 0.15), 15.7, 2.25, boxstyle="round,pad=0.02", facecolor="#FCFBFE", edgecolor="#E7DFF0", linewidth=0.8))

    ax.text(0.5, 11.65, "FHRS logic: a configurable national lens on public genomics", fontsize=20, fontweight="bold", color="#101828", va="top")
    ax.text(0.5, 11.25, "One country profile controls discovery, inclusion, curation, branding, and reporting.", fontsize=10.5, color="#475467", va="top")
    ax.text(0.35, 10.88, "CONFIGURATION + ACQUISITION", fontsize=8, fontweight="bold", color="#2563A6")
    ax.text(0.35, 7.43, "AUDITABLE INGEST + NATIONAL FOOTPRINT", fontsize=8, fontweight="bold", color="#287065")
    ax.text(0.35, 2.25, "VISIBILITY + SHARED READ MODEL", fontsize=8, fontweight="bold", color="#76529B")

    box(ax, 0.5, 9.75, 3.3, 0.9, "FHRS_COUNTRY_CODE", "Root .env · ISO 3166-1 alpha-2", COLORS["config"])
    box(ax, 4.15, 9.75, 7.25, 0.9, "Validated country profile", "Aliases · institutions · gazetteer · boundary · languages · branding · tiers · sources", COLORS["config"], body_size=8)
    box(ax, 11.75, 9.75, 3.75, 0.9, "Startup validation", "Missing or invalid configuration fails fast", COLORS["config"])
    arrow(ax, (3.8, 10.2), (4.15, 10.2))
    arrow(ax, (11.4, 10.2), (11.75, 10.2))

    box(ax, 0.5, 8.15, 3.3, 1.15, "Scheduled discovery", "ENA · NCBI · DDBJ\nCountry + institution queries\nIncremental cursors", COLORS["harvest"])
    box(ax, 4.15, 8.15, 3.3, 1.15, "1 · Normalize", "Source JSON → common record\nAccessions · geography · checklist · study", COLORS["harvest"])
    box(ax, 7.8, 8.15, 3.3, 1.15, "2 · Store raw payload", "Source/accession/SHA-256\nUnchanged payload → no-op", COLORS["harvest"])
    box(ax, 11.45, 8.15, 4.05, 1.15, "3 · Append source event", "Payload pointer + fetch time\nAppend-only audit trail", COLORS["harvest"])
    arrow(ax, (3.8, 8.72), (4.15, 8.72))
    arrow(ax, (7.45, 8.72), (7.8, 8.72))
    arrow(ax, (11.1, 8.72), (11.45, 8.72))
    arrow(ax, (5.8, 9.75), (2.15, 9.3), connectionstyle="arc3,rad=0.18")
    arrow(ax, (9.45, 8.15), (5.8, 8.15), dashed=True, connectionstyle="arc3,rad=-0.25", label="local replay after parser or rules changes", label_pos=(7.6, 7.92))

    box(ax, 4.65, 6.2, 6.7, 1.0, "4 · Classify national footprint", "Country aliases/GAZ → coordinates/EEZ → national institutions\nAn explicit other country blocks coordinate and institution inference", COLORS["process"], body_size=8.4)
    arrow(ax, (13.45, 8.15), (10.2, 7.2), connectionstyle="arc3,rad=-0.18")

    tier_y, tier_w, tier_h = 4.45, 3.45, 1.2
    tier_x = [0.5, 4.35, 8.2, 12.05]
    centers = [x + tier_w / 2 for x in tier_x]
    box(ax, tier_x[0], tier_y, tier_w, tier_h, "Tier A · explicit", "Country alias or GAZ descendant\n→ public candidate", COLORS["tier_a"])
    box(ax, tier_x[1], tier_y, tier_w, tier_h, "Tier B · geospatial", "Coordinates in land/waters or EEZ\n→ public candidate", COLORS["tier_b"])
    box(ax, tier_x[2], tier_y, tier_w, tier_h, "Tier C · inferred", "National institution evidence\n→ geographic curation candidate", COLORS["tier_c"])
    box(ax, tier_x[3], tier_y, tier_w, tier_h, "Out of scope", "No canonical sample created\nRetain event + dropped count", COLORS["drop"])
    branch_y = 5.93
    ax.plot([8.0, 8.0], [6.2, branch_y], color="#667085", linewidth=1.15, zorder=2)
    ax.plot([centers[0], centers[-1]], [branch_y, branch_y], color="#667085", linewidth=1.15, zorder=2)
    for center in centers:
        arrow(ax, (center, branch_y), (center, tier_y + tier_h))

    box(ax, 0.5, 2.85, 5.0, 1.05, "5 · Resolve identity before visibility", "Canonical sample · accession aliases · merge events", COLORS["process"])
    box(ax, 5.85, 2.85, 5.15, 1.05, "6 · Merge without erasure", "Fill missing values; retain existing values on conflict\nStore provenance + attribute history", COLORS["process"])
    box(ax, 11.35, 2.85, 4.15, 1.05, "7 · Add study + content", "Real study or NULL\nRegistry bucket or loud unmapped queue", COLORS["process"])
    merge_y = 4.17
    for center in centers[:3]:
        ax.plot([center, center], [tier_y, merge_y], color="#667085", linewidth=1.15, zorder=2)
    ax.plot([centers[0], centers[2]], [merge_y, merge_y], color="#667085", linewidth=1.15, zorder=2)
    arrow(ax, (centers[0], merge_y), (2.5, 3.9))
    arrow(ax, (5.5, 3.37), (5.85, 3.37))
    arrow(ax, (11.0, 3.37), (11.35, 3.37))

    box(ax, 11.75, 1.35, 3.75, 0.85, "Visibility", "A/B → public · C → curation", COLORS["curation"])
    box(ax, 7.35, 1.35, 4.0, 0.85, "Code-guarded curation", "Approve → public · reject → hidden\nHIDE/UNHIDE require a human", COLORS["curation"], body_size=7.8)
    arrow(ax, (13.4, 2.85), (13.65, 2.2))
    arrow(ax, (11.75, 1.77), (11.35, 1.77), label="Tier C", label_pos=(11.55, 1.85))

    box(ax, 12.05, 0.3, 3.45, 0.75, "PostgreSQL", "Canonical samples + provenance + audit", COLORS["serve"], title_size=9.5, body_size=7.4)
    box(ax, 8.2, 0.3, 3.45, 0.75, "One statistics snapshot", "StatsSnapshot + numbers.json", COLORS["serve"], title_size=9.5, body_size=7.4)
    box(ax, 4.35, 0.3, 3.45, 0.75, "FastAPI + static web", "/config · /stats · /samples (public rows)", COLORS["serve"], title_size=9.5, body_size=7.4)
    box(ax, 0.5, 0.3, 3.45, 0.75, "Consistent views", "Dashboard · reports · paper artifacts", COLORS["serve"], title_size=9.5, body_size=7.4)
    arrow(ax, (13.65, 1.35), (13.78, 1.05))
    arrow(ax, (9.35, 1.35), (13.2, 1.05), connectionstyle="arc3,rad=0.12")
    arrow(ax, (12.05, 0.68), (11.65, 0.68))
    arrow(ax, (8.2, 0.68), (7.8, 0.68))
    arrow(ax, (4.35, 0.68), (3.95, 0.68))

    OUT.mkdir(exist_ok=True)
    fig.savefig(OUT / "fig_fhrs_logic.png", dpi=200, bbox_inches="tight", facecolor="white")
    svg = OUT / "fig_fhrs_logic.svg"
    fig.savefig(svg, bbox_inches="tight", facecolor="white")
    svg.write_text("\n".join(line.rstrip() for line in svg.read_text().splitlines()) + "\n")
    plt.close(fig)


if __name__ == "__main__":
    main()
