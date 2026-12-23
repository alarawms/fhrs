"""fhrs-rdf CLI: export the FHRS canonical model to Turtle.

Two planes, never merged (owner directive): the ORIGINAL plane (frozen ingested
state) and the CORRECTION plane (curation overlay assertions). Consumers layer
applied overlays over the original at query time to get effective state.

Examples:
  fhrs-rdf --out data/build/rdf                      # all planes
  fhrs-rdf --plane corrections --out data/build/rdf   # overlay plane only
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="fhrs-rdf")
    parser.add_argument("--out", default="data/build/rdf", help="output directory")
    parser.add_argument(
        "--samples-limit", type=int, default=None, help="cap sample entities (debug)"
    )
    parser.add_argument(
        "--source-events-limit", type=int, default=5000, help="cap PROV entities"
    )
    parser.add_argument(
        "--plane",
        choices=["original", "corrections", "skos", "prov", "all"],
        default="all",
    )
    args = parser.parse_args(argv)

    from fhrs.core.config import get_settings
    from fhrs.core.db import make_engine, make_session_factory
    from fhrs.rdf.export import (
        export_curation_overlays,
        export_samples,
        export_skos,
        export_source_events,
        export_studies,
    )
    from fhrs.rules.geo import load_geo_context

    settings = get_settings()
    profile = settings.load_profile()
    out = Path(args.out)
    country_dir = settings.resolved_countries_dir() / settings.country_code.lower()
    geo = load_geo_context(
        country_dir / "aliases.yaml",
        country_dir / "institutions.yaml",
        country_dir / "gaz.json",
        country_dir / "boundary.geojson",
    )
    engine = make_engine(settings)
    sessions = make_session_factory(engine)
    written: dict[str, str] = {}
    with sessions() as session:
        if args.plane in ("original", "all"):
            written["samples"] = str(
                export_samples(session, out, limit=args.samples_limit)
            )
            written["studies"] = str(export_studies(session, out))
        if args.plane in ("corrections", "all"):
            written["overlays"] = str(export_curation_overlays(session, out))
        if args.plane in ("prov", "all"):
            written["source_events"] = str(
                export_source_events(session, out, limit=args.source_events_limit)
            )
        if args.plane in ("skos", "all"):
            written["skos"] = str(export_skos(geo, out, profile.name))
    print(json.dumps({"out": str(out), "written": written}, indent=1))
    return 0