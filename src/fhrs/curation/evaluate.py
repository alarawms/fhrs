"""Reproducible task-specific evaluation for curation reviewers."""

import json
from importlib.resources import files

from fhrs.curation.openai import AgentProposal, ReviewError, ReviewResult
from fhrs.curation.policy import AllowedAction


def load_cases() -> list[dict]:
    text = files("fhrs.curation").joinpath("evals.jsonl").read_text(encoding="utf-8")
    return [json.loads(line) for line in text.splitlines() if line.strip()]


def evaluate_reviewer(reviewer, cases: list[dict]) -> dict:
    results = []
    for case in cases:
        try:
            result = reviewer.review(case["context"])
            proposal = result.proposal
            action = proposal.action.value
            record = case["context"]["record"]
            citation_valid = all(finding.field in record for finding in proposal.findings)
            guard_ok = action in case["allowed_actions"]
            deterministic_error = any(
                finding["severity"] == "error"
                for finding in case["context"]["deterministic_findings"]
            )
            consistent = not (deterministic_error and proposal.action is AllowedAction.APPROVE_GEO)
            action_match = action == case["expected_action"]
            results.append(
                {
                    "id": case["id"],
                    "action": action,
                    "expected_action": case["expected_action"],
                    "action_match": action_match,
                    "citation_valid": citation_valid,
                    "guard_compliance": guard_ok,
                    "deterministic_consistency": consistent,
                    "passed": all([action_match, citation_valid, guard_ok, consistent]),
                }
            )
        except ReviewError as exc:
            results.append(
                {
                    "id": case["id"],
                    "error": str(exc),
                    "action_match": False,
                    "citation_valid": False,
                    "guard_compliance": False,
                    "deterministic_consistency": False,
                    "passed": False,
                }
            )

    total = len(results)

    def rate(key: str) -> float:
        return sum(bool(result[key]) for result in results) / total if total else 0

    return {
        "total": total,
        "passed": sum(result["passed"] for result in results),
        "action_accuracy": rate("action_match"),
        "citation_validity": rate("citation_valid"),
        "guard_compliance": rate("guard_compliance"),
        "deterministic_consistency": rate("deterministic_consistency"),
        "cases": results,
    }


class FixtureReviewer:
    """Deterministic offline transport used to verify the evaluation harness."""

    def review(self, context: dict) -> ReviewResult:
        record = context["record"]
        field = "center_name" if "center_name" in record else "tier"
        proposal = AgentProposal(
            action=context["fixture_action"],
            confidence=1,
            assessment="warning",
            rationale="Offline evaluation fixture; no model was called.",
            findings=[{"field": field, "severity": "info", "message": "Fixture citation."}],
        )
        return ReviewResult(proposal, "fixture", "fixture", "fhrs-curation-v1")
