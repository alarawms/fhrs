"""FastAPI app for the active country lens, shared stats, discovery, and web UI."""

import csv
import io
import os
import secrets
from typing import Literal

from fastapi import Depends, FastAPI, HTTPException, Query, status
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials

from fhrs.api.curation_views import curation_detail_payload, queue_payload
from fhrs.api.discovery import (
    detailed_sample_payload,
    get_sample,
    sample_payload,
    search_samples,
)
from fhrs.core.config import Settings, get_settings
from fhrs.core.db import make_engine, make_session_factory
from fhrs.core.models import Visibility
from fhrs.stats.build import latest_snapshot

SortField = Literal["accession", "scientific_name", "center_name", "collection_date", "created_at"]
CSV_FIELDS = [
    "accession",
    "tier",
    "content_bucket",
    "scientific_name",
    "center_name",
    "collection_date",
    "lat",
    "lon",
    "marine_eez",
    "study_accession",
    "study_title",
    "checklist_id",
]

_curation_basic = HTTPBasic(auto_error=False)


def _csv_safe(value):
    """OWASP CSV-injection guard: prefix formula-triggering cells with '.
    Pure numeric values (incl. negative coords) pass through untouched."""
    if not isinstance(value, str) or not value:
        return value
    if value.startswith(("\t", "\r", "=", "+", "@")):
        return "'" + value
    if value.startswith("-"):
        try:
            float(value)
        except ValueError:
            return "'" + value
    return value


def require_curation_auth(
    credentials: HTTPBasicCredentials | None = Depends(_curation_basic),
) -> None:
    """Password gate for the curation workbench API (Basic auth, password
    only). Fails closed with 503 when FHRS_CURATION_PASSWORD is unset."""
    expected = os.environ.get("FHRS_CURATION_PASSWORD", "")
    if not expected:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="curation auth not configured",
        )
    if credentials is None or not secrets.compare_digest(
        credentials.password.encode("utf-8"), expected.encode("utf-8")
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="curation password required",
            headers={"WWW-Authenticate": 'Basic realm="fhrs-curation"'},
        )


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    profile = settings.load_profile()
    web_dir = settings.resolved_web_dir()
    engine = make_engine(settings)
    sessions = make_session_factory(engine)

    app = FastAPI(title="FHRS", version="0.1.0")

    @app.get("/healthz")
    def healthz() -> dict:
        return {"status": "ok", "country": profile.code}

    @app.get("/config")
    def config() -> dict:
        return {
            "country_code": profile.code,
            "name": profile.name,
            "name_local": profile.name_local,
            "languages": profile.languages,
            "branding": profile.branding.model_dump(),
            "tiers": profile.footprint.tiers,
            "sources": profile.sources.insdc,
            "features": {
                "agent_curation_configured": bool(settings.openai_api_key and settings.openai_model)
            },
        }

    @app.get("/api/v1/stats")
    def stats() -> dict:
        with sessions() as session:
            snapshot = latest_snapshot(session, profile.code)
        if snapshot is None:
            raise HTTPException(
                status_code=503,
                detail="no stats snapshot yet — run `fhrs-stats build` after ingest",
            )
        return snapshot.payload

    @app.get("/api/v1/samples")
    def samples(
        q: str | None = Query(default=None, max_length=200),
        tier: Literal["A", "B", "C"] | None = None,
        content_bucket: str | None = Query(default=None, max_length=64),
        has_coords: bool | None = None,
        marine_eez: bool | None = None,
        study_linked: bool | None = None,
        sort: SortField = "accession",
        order: Literal["asc", "desc"] = "asc",
        limit: int = Query(default=20, ge=1, le=200),
        offset: int = Query(default=0, ge=0),
    ) -> dict:
        with sessions() as session:
            total, rows = search_samples(
                session,
                q=q,
                tier=tier,
                content_bucket=content_bucket,
                has_coords=has_coords,
                marine_eez=marine_eez,
                study_linked=study_linked,
                sort=sort,
                order=order,
                limit=limit,
                offset=offset,
            )
            return {"total": total, "hits": [sample_payload(row) for row in rows]}

    @app.get("/api/v1/samples.csv")
    def samples_csv(
        q: str | None = Query(default=None, max_length=200),
        tier: Literal["A", "B", "C"] | None = None,
        content_bucket: str | None = Query(default=None, max_length=64),
        has_coords: bool | None = None,
        marine_eez: bool | None = None,
        study_linked: bool | None = None,
        sort: SortField = "accession",
        order: Literal["asc", "desc"] = "asc",
    ) -> StreamingResponse:
        with sessions() as session:
            _, rows = search_samples(
                session,
                q=q,
                tier=tier,
                content_bucket=content_bucket,
                has_coords=has_coords,
                marine_eez=marine_eez,
                study_linked=study_linked,
                sort=sort,
                order=order,
                limit=10_000,
            )
            output = io.StringIO()
            writer = csv.DictWriter(output, fieldnames=CSV_FIELDS, extrasaction="ignore")
            writer.writeheader()
            for row in rows:
                writer.writerow({k: _csv_safe(v) for k, v in sample_payload(row).items()})
        return StreamingResponse(
            iter([output.getvalue()]),
            media_type="text/csv",
            headers={
                "Content-Disposition": f'attachment; filename="fhrs-{profile.code.lower()}-samples.csv"'
            },
        )

    @app.get("/api/v1/curation", dependencies=[Depends(require_curation_auth)])
    def curation_queue(
        limit: int = Query(default=20, ge=1, le=200),
        offset: int = Query(default=0, ge=0),
    ) -> dict:
        with sessions() as session:
            return queue_payload(session, limit=limit, offset=offset)

    @app.get("/api/v1/curation/{accession}", dependencies=[Depends(require_curation_auth)])
    def curation_detail(accession: str) -> dict:
        with sessions() as session:
            payload = curation_detail_payload(session, accession)
            if payload is None:
                raise HTTPException(status_code=404, detail="curation sample not found")
            return payload

    @app.get("/api/v1/samples/{accession}")
    def sample_detail(accession: str) -> dict:
        with sessions() as session:
            sample = get_sample(session, accession, visibility=Visibility.public.value)
            if sample is None:
                raise HTTPException(status_code=404, detail="public sample not found")
            return detailed_sample_payload(session, sample)

    @app.get("/", include_in_schema=False)
    def index() -> FileResponse:
        return FileResponse(web_dir / "index.html")

    @app.get("/app.js", include_in_schema=False)
    def app_js() -> FileResponse:
        return FileResponse(web_dir / "app.js")

    @app.get("/styles.css", include_in_schema=False)
    def styles_css() -> FileResponse:
        return FileResponse(web_dir / "styles.css", media_type="text/css")

    return app


app = create_app()
