"""OpenAI Responses transport with structured output and fail-closed errors."""

import json

import httpx
import pytest

from fhrs.curation.openai import OpenAIReviewer, ReviewError
from fhrs.curation.policy import AllowedAction

PROPOSAL = {
    "action": "approve_geo",
    "confidence": 0.85,
    "assessment": "pass",
    "rationale": "The institution evidence supports national relevance.",
    "findings": [
        {"field": "center_name", "severity": "info", "message": "National institution present."}
    ],
}


def response_payload(proposal=PROPOSAL, *, status="completed"):
    return {
        "id": "resp_test",
        "model": "gpt-test",
        "status": status,
        "output": [
            {
                "type": "message",
                "content": [{"type": "output_text", "text": json.dumps(proposal)}],
            }
        ],
    }


def reviewer_for(payload, *, status_code=200):
    requests = []

    def handler(request):
        requests.append(request)
        return httpx.Response(status_code, json=payload)

    reviewer = OpenAIReviewer(
        api_key="test-key",
        base_url="https://api.openai.com/v1",
        model="gpt-test",
        transport=httpx.MockTransport(handler),
    )
    return reviewer, requests


def test_review_posts_strict_responses_schema_and_parses_result():
    reviewer, requests = reviewer_for(response_payload())
    result = reviewer.review({"accession": "SAMD3330001"})
    assert result.proposal.action is AllowedAction.APPROVE_GEO
    assert result.response_id == "resp_test"
    assert result.model == "gpt-test"
    assert result.prompt_version == "fhrs-curation-v1"
    assert len(requests) == 1
    request = requests[0]
    assert request.url == "https://api.openai.com/v1/responses"
    assert request.headers["authorization"] == "Bearer test-key"
    body = json.loads(request.content)
    assert body["model"] == "gpt-test"
    assert body["text"]["format"]["type"] == "json_schema"
    assert body["text"]["format"]["strict"] is True
    assert body["text"]["format"]["schema"]["additionalProperties"] is False


def test_http_error_fails_closed():
    reviewer, _ = reviewer_for({"error": {"message": "no"}}, status_code=401)
    with pytest.raises(ReviewError):
        reviewer.review({})


def test_incomplete_response_fails_closed():
    reviewer, _ = reviewer_for(response_payload(status="incomplete"))
    with pytest.raises(ReviewError, match="incomplete"):
        reviewer.review({})


def test_refusal_fails_closed():
    payload = response_payload()
    payload["output"][0]["content"] = [{"type": "refusal", "refusal": "cannot review"}]
    reviewer, _ = reviewer_for(payload)
    with pytest.raises(ReviewError, match="refusal"):
        reviewer.review({})


def test_malformed_json_fails_closed():
    payload = response_payload()
    payload["output"][0]["content"][0]["text"] = "not JSON"
    reviewer, _ = reviewer_for(payload)
    with pytest.raises(ReviewError, match="JSON"):
        reviewer.review({})


def test_schema_violation_fails_closed():
    reviewer, _ = reviewer_for(response_payload(PROPOSAL | {"action": "hide"}))
    with pytest.raises(ReviewError, match="schema"):
        reviewer.review({})


def test_review_excludes_evaluation_labels_and_unlisted_context():
    reviewer, requests = reviewer_for(response_payload())
    reviewer.review(
        {
            "record": {"accession": "SAMD3330001"},
            "deterministic_findings": [],
            "fixture_action": "reject",
            "unlisted": "must not leave FHRS",
        }
    )
    body = json.loads(requests[0].content)
    sent = json.loads(body["input"][1]["content"])
    assert sent == {
        "record": {"accession": "SAMD3330001"},
        "deterministic_findings": [],
    }
