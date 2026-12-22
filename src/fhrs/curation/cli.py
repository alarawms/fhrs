"""Curation operations: deterministic scan, agent proposal, human resolution, evals."""

import argparse
import json
import sys

from sqlalchemy import select

from fhrs.core.config import Settings, get_settings
from fhrs.core.db import init_schema, make_engine, session_scope
from fhrs.core.models import CurationEvent, Sample, Visibility
from fhrs.curation.agent import review_sample
from fhrs.curation.evaluate import FixtureReviewer, evaluate_reviewer, load_cases
from fhrs.curation.openai import OpenAIReviewer, ReviewError
from fhrs.curation.sanity import scan_sample
from fhrs.curation.service import PolicyViolation, resolve


def reviewer_from_settings(settings: Settings) -> OpenAIReviewer:
    if not settings.openai_api_key or not settings.openai_model:
        raise ReviewError("set FHRS_OPENAI_API_KEY and FHRS_OPENAI_MODEL for live review")
    return OpenAIReviewer(
        api_key=settings.openai_api_key,
        base_url=settings.openai_base_url,
        model=settings.openai_model,
        timeout_s=settings.openai_timeout_s,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="fhrs-curation")
    sub = parser.add_subparsers(dest="command", required=True)
    p_scan = sub.add_parser("scan", help="run deterministic checks without an external model")
    p_scan.add_argument("--limit", type=int, default=50)
    p_review = sub.add_parser("review", help="create one non-applied agent proposal")
    p_review.add_argument("accession")
    p_resolve = sub.add_parser("resolve", help="apply or reject an open proposal as a named human")
    p_resolve.add_argument("event_id", type=int)
    p_resolve.add_argument("--actor", required=True)
    action = p_resolve.add_mutually_exclusive_group(required=True)
    action.add_argument("--approve", action="store_true")
    action.add_argument("--reject", action="store_true")
    p_eval = sub.add_parser("evaluate", help="run versioned offline or live model evals")
    p_eval.add_argument("--live", action="store_true")
    args = parser.parse_args(argv)
    settings = get_settings()

    try:
        if args.command == "evaluate":
            reviewer = reviewer_from_settings(settings) if args.live else FixtureReviewer()
            print(json.dumps(evaluate_reviewer(reviewer, load_cases()), indent=2))
            return 0

        engine = make_engine(settings)
        init_schema(engine)
        with session_scope(engine) as session:
            if args.command == "scan":
                samples = session.scalars(
                    select(Sample)
                    .where(Sample.visibility == Visibility.curation.value)
                    .order_by(Sample.canonical_accession)
                    .limit(args.limit)
                ).all()
                print(
                    json.dumps(
                        [
                            {
                                "accession": sample.canonical_accession,
                                "findings": [finding.as_dict() for finding in scan_sample(sample)],
                            }
                            for sample in samples
                        ],
                        indent=2,
                    )
                )
                return 0
            if args.command == "review":
                sample = session.scalar(
                    select(Sample).where(
                        Sample.canonical_accession == args.accession,
                        Sample.visibility == Visibility.curation.value,
                    )
                )
                if sample is None:
                    raise ReviewError("curation sample not found")
                event = review_sample(session, sample, reviewer_from_settings(settings))
                print(json.dumps({"event_id": event.id, "status": event.status}, indent=2))
                return 0
            if args.command == "resolve":
                event = session.get(CurationEvent, args.event_id)
                if event is None or event.status != "open":
                    raise ReviewError("open curation event not found")
                sample = session.get(Sample, event.sample_id)
                try:
                    audit = json.loads(event.rationale)
                except json.JSONDecodeError:
                    audit = {"legacy_rationale": event.rationale}
                audit["resolution"] = {"actor": args.actor, "approved": args.approve}
                event.rationale = json.dumps(audit, ensure_ascii=False)
                resolve(session, event, sample, approved=args.approve)
                print(json.dumps({"event_id": event.id, "status": event.status}, indent=2))
                return 0
    except (ReviewError, PolicyViolation) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    return 2


if __name__ == "__main__":
    sys.exit(main())
