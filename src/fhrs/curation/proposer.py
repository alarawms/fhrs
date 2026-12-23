"""Tier-C LLM proposer: verifies institution/geo evidence through an
OpenAI-compatible LLM endpoint and submits proposals through the guardrailed
curation service (N8). The LLM never touches the database; every proposal
passes through the code guards, and malformed or failed LLM output fails safe
to flag_for_review — never to an approval.

CLI: fhrs-curate [--dry-run] [--limit N] [--tier C] [--actor NAME]
"""

from __future__ import annotations

import argparse
import json
from dataclasses import dataclass

import httpx
from sqlalchemy import exists, func, or_, select
from sqlalchemy.orm import Session

from fhrs.core.config import Settings, get_settings
from fhrs.core.db import make_engine, make_session_factory
from fhrs.core.models import CurationEvent, Sample, Visibility
from fhrs.curation.policy import AllowedAction, ActorKind
from fhrs.curation.service import PolicyViolation
from fhrs.curation.service import propose as propose_curation
from fhrs.rules.geo import GeoContext, load_geo_context, match_institutions

# The only actions an LLM may propose. HIDE/UNHIDE stay human-only by policy.
_LLM_ACTIONS = frozenset({"approve_geo", "reject", "flag_for_review"})
_FAILSAFE = AllowedAction.FLAG_FOR_REVIEW


def _is_machine_failure(rationale: str | None) -> bool:
    """True for transient-infrastructure failure markers (retryable flags)."""
    r = rationale or ""
    return r in _MACHINE_FAILURE_RATIONALES or r.startswith("llm call failed:")


_ESCALATE_AFTER = 3


def _escalate_if_stuck(session: Session, sample: Sample, actor: str) -> None:
    """Circuit breaker for persistent LLM failures. Once a sample has
    accumulated _ESCALATE_AFTER applied machine-failure flags, add a
    judgment-style escalation flag: the sample then leaves the retryable pool
    (the queue anti-join sees a non-machine flag) and shows in the validation
    UI's flagged view for a human decision. Idempotent."""
    judged = session.scalar(
        select(func.count(CurationEvent.id)).where(
            CurationEvent.sample_id == sample.id,
            CurationEvent.status == "applied",
            CurationEvent.action == "flag_for_review",
            CurationEvent.rationale.notin_(_MACHINE_FAILURE_RATIONALES),
            CurationEvent.rationale.notlike("llm call failed:%"),
        )
    )
    if judged:
        return
    machine = session.scalar(
        select(func.count(CurationEvent.id)).where(
            CurationEvent.sample_id == sample.id,
            CurationEvent.status == "applied",
            CurationEvent.action == "flag_for_review",
            or_(
                CurationEvent.rationale.in_(_MACHINE_FAILURE_RATIONALES),
                CurationEvent.rationale.like("llm call failed:%"),
            ),
        )
    ) or 0
    if machine < _ESCALATE_AFTER:
        return
    propose_curation(
        session,
        sample,
        AllowedAction.FLAG_FOR_REVIEW,
        actor=actor,
        actor_kind=ActorKind.AGENT,
        rationale=(
            f"escalated to human review: {machine} consecutive LLM machine "
            "failures — the model cannot decide this sample"
        ),
        apply=True,
    )
    session.commit()

# Machine-failure rationales (parse_decision / verify_sample fail-safes):
# transient LLM infrastructure failures, not judgments. A sample whose only
# applied flags carry these stays eligible for retry; any model-judgment flag
# retires the sample to human review (the validation UI's flagged view).
_MACHINE_FAILURE_RATIONALES = (
    "llm returned empty content",
    "llm output unparseable or out of enum",
)
_DECISIVE_ACTIONS = ("approve_geo", "reject")


@dataclass
class Decision:
    action: AllowedAction
    confidence: float
    rationale: str
    malformed: bool = False


def parse_decision(text: str | None) -> Decision:
    """Parse the LLM's JSON verdict; anything unparseable, empty, or out-of-enum
    fails safe (flag_for_review) — a None content from a reasoning model included."""
    if not isinstance(text, str) or not text.strip():
        return Decision(
            action=_FAILSAFE,
            confidence=0.0,
            rationale="llm returned empty content",
            malformed=True,
        )
    try:
        start, end = text.index("{"), text.rindex("}") + 1
        payload = json.loads(text[start:end])
        action = str(payload.get("action", "")).strip()
        if action not in _LLM_ACTIONS:
            raise ValueError(f"action not allowed for LLM: {action!r}")
        return Decision(
            action=AllowedAction(action),
            confidence=float(payload.get("confidence", 0.0)),
            rationale=str(payload.get("rationale", ""))[:500],
        )
    except (ValueError, TypeError, json.JSONDecodeError):
        return Decision(
            action=_FAILSAFE,
            confidence=0.0,
            rationale="llm output unparseable or out of enum",
            malformed=True,
        )


def list_models(settings: Settings) -> list[str]:
    """Whatever models the OpenAI-compatible endpoint serves right now."""
    resp = httpx.get(
        settings.llm_base_url.rstrip("/") + "/models",
        headers={"Authorization": f"Bearer {settings.llm_api_key}"},
        timeout=30.0,
    )
    resp.raise_for_status()
    return [m["id"] for m in resp.json().get("data", []) if m.get("id")]


def resolve_model(settings: Settings) -> str:
    """Use the configured model, or the first one the endpoint serves — the
    proposer follows whatever model is available, it never pins one."""
    if settings.llm_model.strip():
        return settings.llm_model.strip()
    models = list_models(settings)
    if not models:
        raise RuntimeError(f"no models served at {settings.llm_base_url}")
    return models[0]


def chat(
    settings: Settings, messages: list[dict], *, model: str | None = None, timeout: float = 120.0
) -> str:
    """One OpenAI-compatible chat completion at temperature 0."""
    url = settings.llm_base_url.rstrip("/") + "/chat/completions"
    resp = httpx.post(
        url,
        headers={"Authorization": f"Bearer {settings.llm_api_key}"},
        json={
            "model": model or resolve_model(settings),
            "messages": messages,
            "temperature": 0,
            "max_tokens": 800,
        },
        timeout=timeout,
    )
    resp.raise_for_status()
    # content can be None when a reasoning model spends the budget on thinking
    # tokens — parse_decision fails safe on empty content.
    return resp.json()["choices"][0]["message"].get("content") or ""


def build_prompt(sample: Sample, geo: GeoContext, country_name: str) -> list[dict]:
    evidence = sorted(
        {e.get("rule", "") for e in (sample.evidence or []) if e.get("rule")}
    )
    institutions = "; ".join(
        f"{i.name} ({', '.join(i.aliases[:3])})" for i in geo.institutions[:60]
    )
    user = f"""A sequencing sample entered the {country_name} lens through an
institution-name match; its country/coordinate fields are unusable.

Sample facts:
- accession: {sample.canonical_accession}
- center_name (raw): {sample.center_name!r}
- evidence rules on record: {evidence}
- scientific_name: {sample.scientific_name!r}
- country_raw: {sample.country_raw!r}
- lat/lon: {sample.lat}/{sample.lon}
- collection_date: {sample.collection_date!r}

Known {country_name} institutions (name + first aliases):
{institutions}

Does the center evidence support {country_name} provenance? Reply with JSON only:
{{"action": "approve_geo"|"reject"|"flag_for_review", "confidence": 0..1, "rationale": "<one sentence>"}}
- approve_geo: the center is recognizably a {country_name} institution (or a
  plausible domestic submitter) and the evidence rules support it.
- reject: the center is clearly foreign.
- flag_for_review: uncertain, contradictory, or insufficient information."""
    return [
        {
            "role": "system",
            "content": (
                "You are a geo-curation agent for FHRS. You propose; code guards "
                "dispose. Always reply with a single JSON object and nothing else."
            ),
        },
        {"role": "user", "content": user},
    ]


def fast_path_decision(sample: Sample, geo: GeoContext) -> Decision | None:
    """Deterministic pre-LLM resolution for unambiguous institution evidence.

    Fires only when every evidence rule is the strong 'institution' rule, the
    center_name uniquely matches exactly one profiled institution, and that
    institution is country_check=False (distinctive alias — the ingest labeler
    treats country_check=True matches as hint-only). Everything else returns
    None and goes to the LLM: ambiguous, unmatched, hint-only, hint-grade, or
    evidence-free samples. The decision passes through the same guards as any
    LLM proposal (N8); it is a lookup, not a bypass.
    """
    rules = {e.get("rule", "") for e in (sample.evidence or []) if e.get("rule")}
    if not rules or not rules <= {"institution"}:
        return None
    name = (sample.center_name or "").strip()
    if not name:
        return None
    hits = match_institutions(name, geo)
    if len(hits) != 1:
        return None
    inst = hits[0]
    if inst.country_check:
        return None  # hint-grade alias: LLM judgment
    return Decision(
        action=AllowedAction.APPROVE_GEO,
        confidence=1.0,
        rationale=f"fast-path: {name!r} uniquely matches institution {inst.name!r}",
    )


def verify_sample(
    sample: Sample,
    geo: GeoContext,
    settings: Settings,
    country_name: str,
    *,
    model: str | None = None,
) -> Decision:
    try:
        text = chat(settings, build_prompt(sample, geo, country_name), model=model)
    except (httpx.HTTPError, KeyError, OSError) as exc:
        return Decision(
            action=_FAILSAFE,
            confidence=0.0,
            rationale=f"llm call failed: {exc}"[:500],
            malformed=True,
        )
    return parse_decision(text)


def run_curate(
    session: Session,
    settings: Settings,
    geo: GeoContext,
    country_name: str,
    *,
    dry_run: bool = False,
    limit: int = 50,
    tier: str | None = "C",
    actor: str = "tier-c-agent",
) -> dict:
    """Curate up to `limit` queue samples; return a JSON-serializable report."""
    query = select(Sample).where(Sample.visibility == Visibility.curation.value)
    if tier:
        query = query.where(Sample.tier == tier)
    # Effective-queue anti-join: skip samples already decided (an applied
    # approve_geo/reject overlay) and samples a model already judged uncertain
    # (an applied flag whose rationale is not a machine-failure marker).
    # Machine-failure flags stay retryable — transient infrastructure failures;
    # per-sample commits mean retries never lose prior work.
    query = query.where(
        ~exists().where(
            CurationEvent.sample_id == Sample.id,
            CurationEvent.status == "applied",
            CurationEvent.action.in_(_DECISIVE_ACTIONS),
        ),
        ~exists().where(
            CurationEvent.sample_id == Sample.id,
            CurationEvent.status == "applied",
            CurationEvent.action == "flag_for_review",
            CurationEvent.rationale.notin_(_MACHINE_FAILURE_RATIONALES),
            CurationEvent.rationale.notlike("llm call failed:%"),
        ),
    )
    samples = session.scalars(query.order_by(Sample.id).limit(limit)).all()
    model = resolve_model(settings)
    report: dict = {
        "requested": len(samples),
        "dry_run": dry_run,
        "model": model,
        "llm_failures": 0,
        "fast_path": 0,
        "decisions": {},
        "guard_violations": [],
    }
    fast_path_enabled = settings.curation_fast_path
    for s in samples:
        decision = fast_path_decision(s, geo) if fast_path_enabled else None
        if decision is not None:
            report["fast_path"] += 1
        else:
            decision = verify_sample(s, geo, settings, country_name, model=model)
            if decision.malformed:
                report["llm_failures"] += 1
        if dry_run:
            report["decisions"][s.canonical_accession] = {
                "action": decision.action.value,
                "confidence": decision.confidence,
                "rationale": decision.rationale,
            }
            continue
        try:
            event = propose_curation(
                session,
                s,
                decision.action,
                actor=actor,
                actor_kind=ActorKind.AGENT,
                rationale=decision.rationale,
                apply=True,
            )
            report["decisions"][s.canonical_accession] = {
                "action": decision.action.value,
                "status": event.status,
            }
            session.commit()
            # Circuit breaker: repeated machine failures on this sample
            # escalate it to the human review list (see _escalate_if_stuck).
            if decision.action == _FAILSAFE and _is_machine_failure(decision.rationale):
                _escalate_if_stuck(session, s, actor)
        except PolicyViolation as exc:
            report["guard_violations"].append(
                {
                    "accession": s.canonical_accession,
                    "proposed": decision.action.value,
                    "violations": exc.violations,
                }
            )
            session.rollback()
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="fhrs-curate")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="report decisions without submitting proposals",
    )
    parser.add_argument("--limit", type=int, default=50)
    parser.add_argument("--tier", default="C")
    parser.add_argument("--actor", default="tier-c-agent")
    args = parser.parse_args(argv)

    settings = get_settings()
    profile = settings.load_profile()
    country_dir = settings.resolved_countries_dir() / settings.country_code.lower()
    geo = load_geo_context(
        country_dir / "aliases.yaml",
        country_dir / "institutions.yaml",
        country_dir / "gaz.json",
        country_dir / "boundary.geojson",
    )
    engine = make_engine(settings)
    sessions = make_session_factory(engine)
    with sessions() as session:
        report = run_curate(
            session,
            settings,
            geo,
            profile.name,
            dry_run=args.dry_run,
            limit=args.limit,
            tier=args.tier,
            actor=args.actor,
        )
    print(json.dumps(report, indent=1, ensure_ascii=False))
    return 0