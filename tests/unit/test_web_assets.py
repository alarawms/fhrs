"""Static web accessibility, serving, and injection-safety contracts."""

from html.parser import HTMLParser
from pathlib import Path

WEB = Path(__file__).parents[2] / "web"
pytest_plugins = ["test_api"]


class DocumentParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tags = []

    def handle_starttag(self, tag, attrs):
        self.tags.append((tag, dict(attrs)))

    def by_id(self, element_id):
        return next((attrs for _, attrs in self.tags if attrs.get("id") == element_id), None)

    def count(self, tag):
        return sum(name == tag for name, _ in self.tags)


def parse_index():
    parser = DocumentParser()
    parser.feed((WEB / "index.html").read_text())
    return parser


def test_semantic_landmarks_search_table_and_dialog():
    doc = parse_index()
    assert doc.count("main") == 1
    # The page and its native dialog each have their own top-level heading.
    assert doc.count("h1") == 2
    assert doc.count("header") == 1
    assert doc.count("nav") >= 1
    form = doc.by_id("discovery-form")
    assert form["method"] == "get"
    assert form["action"] == "/api/v1/samples"
    assert doc.by_id("query")["type"] == "search"
    assert doc.by_id("results-body") is not None
    dialog = doc.by_id("record-dialog")
    assert dialog["aria-labelledby"] == "record-title"
    assert "role" not in dialog
    assert doc.count("caption") >= 1
    labels = {attrs.get("for") for tag, attrs in doc.tags if tag == "label"}
    assert {"query", "tier", "content-bucket", "has-coords", "study-linked"} <= labels


def test_external_assets_and_no_inline_handlers():
    doc = parse_index()
    assert any(tag == "link" and attrs.get("href") == "/styles.css" for tag, attrs in doc.tags)
    assert any(
        tag == "script" and attrs.get("src") == "/app.js" and "defer" in attrs
        for tag, attrs in doc.tags
    )
    assert not [name for _, attrs in doc.tags for name in attrs if name.lower().startswith("on")]


def test_archive_text_never_uses_html_injection_sinks():
    source = (WEB / "app.js").read_text()
    assert ".innerHTML" not in source
    assert ".outerHTML" not in source
    assert ".insertAdjacentHTML" not in source


def test_fastapi_serves_all_web_assets(client):
    assert client.get("/").status_code == 200
    assert client.get("/app.js").status_code == 200
    response = client.get("/styles.css")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/css")
