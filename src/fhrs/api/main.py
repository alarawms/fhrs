"""FastAPI app. Serves configuration (the active country lens), the stats snapshot
(N6 — no ad-hoc aggregates here), a minimal sample listing, and the static web app.
"""

import hashlib
import hmac

from fastapi import FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlalchemy import func, select

from fhrs.core.config import Settings, get_settings
from fhrs.core.db import make_engine, make_session_factory
from fhrs.core.models import CurationEvent, Sample, Study, Visibility
from fhrs.curation.policy import ActorKind, AllowedAction
from fhrs.curation.proposer import _MACHINE_FAILURE_RATIONALES
from fhrs.curation.service import PolicyViolation
from fhrs.curation.service import propose as propose_curation
from fhrs.curation.service import resolve as resolve_curation
from fhrs.stats.build import latest_snapshot


class ProposeRequest(BaseModel):
    sample_id: int
    action: AllowedAction
    actor: str
    actor_kind: ActorKind = ActorKind.AGENT
    rationale: str = ""
    # apply=False queues the proposal as an open event for human resolution;
    # guards run identically either way (N8).
    apply: bool = True


class ResolveRequest(BaseModel):
    event_id: int
    approved: bool


class LoginRequest(BaseModel):
    password: str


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
            "kg_sparql_url": settings.kg_sparql_url,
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
        limit: int = Query(default=20, ge=1, le=200),
        offset: int = Query(default=0, ge=0),
    ) -> dict:
        # Overlay semantics: original visibility public, minus samples an applied
        # hide overlay has corrected out of the public surface. (An unhide overlay
        # on a hidden original is a human-only edge case; full effective-state
        # computation lands with the KG read model.)
        hidden_overlay = (
            select(CurationEvent.id)
            .where(
                CurationEvent.sample_id == Sample.id,
                CurationEvent.status == "applied",
                CurationEvent.action.in_(["hide", "reject"]),
            )
            .exists()
        )
        with sessions() as session:
            base = select(Sample).where(
                Sample.visibility == Visibility.public.value,
                ~hidden_overlay,
            )
            total = session.scalar(select(func.count()).select_from(base.subquery())) or 0
            rows = session.scalars(
                base.order_by(Sample.canonical_accession).limit(limit).offset(offset)
            ).all()
        return {
            "total": total,
            "hits": [
                {
                    "accession": s.canonical_accession,
                    "tier": s.tier,
                    "content_bucket": s.content_bucket,
                    "scientific_name": s.scientific_name,
                    "lat": s.lat,
                    "lon": s.lon,
                    "collection_date": s.collection_date,
                    "study_linked": s.study_id is not None,
                }
                for s in rows
            ],
        }

    @app.get("/api/v1/curation/queue")
    def curation_queue(
        tier: str | None = Query(default=None, pattern="^[ABC]$"),
        limit: int = Query(default=50, ge=1, le=500),
        offset: int = Query(default=0, ge=0),
    ) -> dict:
        """The curation work queue: samples awaiting a geo/institution decision.

        Overlay semantics: a sample is queued while its ORIGINAL visibility is
        curation and no applied overlay event has decided it yet."""
        applied_overlay = (
            select(CurationEvent.id)
            .where(
                CurationEvent.sample_id == Sample.id,
                CurationEvent.status == "applied",
            )
            .exists()
        )
        study_acc: dict[int, str] = {}
        with sessions() as session:
            base = select(Sample).where(
                Sample.visibility == Visibility.curation.value,
                ~applied_overlay,
            )
            if tier:
                base = base.where(Sample.tier == tier)
            total = session.scalar(select(func.count()).select_from(base.subquery())) or 0
            rows = session.scalars(
                base.order_by(Sample.id).limit(limit).offset(offset)
            ).all()
            study_ids = {s.study_id for s in rows if s.study_id}
            if study_ids:
                for sid, sacc in session.execute(
                    select(Study.id, Study.accession).where(Study.id.in_(study_ids))
                ).all():
                    study_acc[sid] = sacc
        return {
            "total": total,
            "hits": [
                {
                    "sample_id": s.id,
                    "accession": s.canonical_accession,
                    "tier": s.tier,
                    "needs_geo_curation": s.needs_geo_curation,
                    "evidence_rules": sorted(
                        {e.get("rule", "") for e in (s.evidence or []) if e.get("rule")}
                    ),
                    "evidence": s.evidence,
                    "center_name": s.center_name,
                    "scientific_name": s.scientific_name,
                    "lat": s.lat,
                    "lon": s.lon,
                    "collection_date": s.collection_date,
                    "study_accession": study_acc.get(s.study_id) if s.study_id else None,
                }
                for s in rows
            ],
        }

    @app.post("/api/v1/curation/propose")
    def curation_propose(req: ProposeRequest) -> dict:
        """Submit a curation proposal. Code guards decide (N8); the actor kind is
        data, not authority — an agent gets exactly the AllowedAction guards grant."""
        with sessions() as session:
            sample = session.get(Sample, req.sample_id)
            if sample is None:
                raise HTTPException(status_code=404, detail="sample not found")
            try:
                event = propose_curation(
                    session,
                    sample,
                    req.action,
                    actor=req.actor,
                    actor_kind=req.actor_kind,
                    rationale=req.rationale,
                    apply=req.apply,
                )
            except PolicyViolation as exc:
                raise HTTPException(
                    status_code=422, detail={"violations": exc.violations}
                )
            session.commit()
            return {
                "event_id": event.id,
                "sample_id": event.sample_id,
                "action": event.action,
                "status": event.status,
                "actor": event.actor,
                "actor_kind": req.actor_kind.value,
            }

    @app.post("/api/v1/curation/resolve")
    def curation_resolve(req: ResolveRequest) -> dict:
        """Approve or reject a queued (open) proposal. Guards already ran at
        propose time; resolve applies the transition or records the rejection."""
        with sessions() as session:
            event = session.get(CurationEvent, req.event_id)
            if event is None:
                raise HTTPException(status_code=404, detail="event not found")
            if event.status != "open":
                raise HTTPException(
                    status_code=409, detail=f"event already {event.status}"
                )
            sample = session.get(Sample, event.sample_id)
            if sample is None:
                raise HTTPException(
                    status_code=404, detail="sample not found for event"
                )
            resolve_curation(session, event, sample, approved=req.approved)
            session.commit()
            return {
                "event_id": event.id,
                "status": event.status,
                "resolved_at": event.resolved_at.isoformat()
                if event.resolved_at
                else None,
            }

    @app.get("/api/v1/curation/events")
    def curation_events(
        status: str | None = Query(default=None),
        action: str | None = Query(default=None),
        judgment_only: bool = Query(default=False),
        limit: int = Query(default=50, ge=1, le=500),
        offset: int = Query(default=0, ge=0),
    ) -> dict:
        """The curation audit log (creation workflow history).

        Optional `action` filter powers the validation UI's flagged-for-review
        view; hits carry sample identity and a `decided` marker (the sample
        already has an applied approve_geo/reject overlay, so the flag is
        superseded and needs no further action)."""
        study_acc: dict[int, str] = {}
        with sessions() as session:
            base = select(CurationEvent)
            if status:
                base = base.where(CurationEvent.status == status)
            if action:
                base = base.where(CurationEvent.action == action)
            if judgment_only:
                # The flagged view is the human review list: exclude transient
                # machine-failure flags (same predicate as the queue anti-join).
                base = base.where(
                    CurationEvent.rationale.notin_(_MACHINE_FAILURE_RATIONALES),
                    CurationEvent.rationale.notlike("llm call failed:%"),
                )
            total = session.scalar(select(func.count()).select_from(base.subquery())) or 0
            rows = session.scalars(
                base.order_by(CurationEvent.id.desc()).limit(limit).offset(offset)
            ).all()
            sample_ids = {e.sample_id for e in rows}
            meta: dict[int, dict] = {}
            decided_ids: set[int] = set()
            if sample_ids:
                study_ids: set[int] = set()
                for sid, acc, cname, lat, lon, cdate, evid, stid in session.execute(
                    select(
                        Sample.id,
                        Sample.canonical_accession,
                        Sample.center_name,
                        Sample.lat,
                        Sample.lon,
                        Sample.collection_date,
                        Sample.evidence,
                        Sample.study_id,
                    ).where(Sample.id.in_(sample_ids))
                ).all():
                    meta[sid] = {
                        "accession": acc,
                        "center_name": cname,
                        "lat": lat,
                        "lon": lon,
                        "collection_date": cdate,
                        "evidence": evid,
                        "study_id": stid,
                    }
                    if stid:
                        study_ids.add(stid)
                if study_ids:
                    for stid, sacc in session.execute(
                        select(Study.id, Study.accession).where(Study.id.in_(study_ids))
                    ).all():
                        study_acc[stid] = sacc
                decided_ids = set(
                    session.scalars(
                        select(CurationEvent.sample_id).where(
                            CurationEvent.sample_id.in_(sample_ids),
                            CurationEvent.status == "applied",
                            CurationEvent.action.in_(["approve_geo", "reject"]),
                        )
                    ).all()
                )
        hits = []
        for e in rows:
            m = meta.get(e.sample_id, {})
            hits.append(
                {
                    "event_id": e.id,
                    "sample_id": e.sample_id,
                    "accession": m.get("accession"),
                    "center_name": m.get("center_name"),
                    "lat": m.get("lat"),
                    "lon": m.get("lon"),
                    "collection_date": m.get("collection_date"),
                    "evidence": m.get("evidence"),
                    "study_accession": study_acc.get(m.get("study_id")),
                    "decided": e.sample_id in decided_ids,
                    "action": e.action,
                    "status": e.status,
                    "actor": e.actor,
                    "rationale": e.rationale,
                    "resolved_at": e.resolved_at.isoformat() if e.resolved_at else None,
                }
            )
        return {"total": total, "hits": hits}

    # --- Curation UI auth (web/curation.html) --------------------------------
    # The write endpoints stay open for tailnet automation by design (the
    # nightly batch and external agents use them directly); this login gates
    # the human validation workspace and attributes its writes.

    def _session_token(password: str) -> str:
        return hashlib.sha256(f"{password}\nfhrs-ui-session-v1".encode()).hexdigest()

    @app.post("/api/v1/auth/login")
    def auth_login(req: LoginRequest, response: Response) -> dict:
        if not settings.ui_password:
            raise HTTPException(status_code=403, detail="UI auth not configured")
        if not hmac.compare_digest(
            req.password.encode(), settings.ui_password.encode()
        ):
            raise HTTPException(status_code=401, detail="invalid password")
        response.set_cookie(
            "fhrs_session",
            _session_token(settings.ui_password),
            httponly=True,
            samesite="lax",
            max_age=30 * 86400,
        )
        return {"ok": True, "actor": settings.ui_actor}

    @app.get("/api/v1/auth/me")
    def auth_me(request: Request) -> dict:
        token = request.cookies.get("fhrs_session", "")
        authed = (
            bool(settings.ui_password)
            and bool(token)
            and hmac.compare_digest(token, _session_token(settings.ui_password))
        )
        return {"authenticated": authed, "actor": settings.ui_actor if authed else None}

    @app.post("/api/v1/auth/logout")
    def auth_logout(response: Response) -> dict:
        response.delete_cookie("fhrs_session")
        return {"ok": True}

    @app.get("/curation", include_in_schema=False)
    def curation_page() -> FileResponse:
        return FileResponse(web_dir / "curation.html")

    @app.get("/", include_in_schema=False)
    def index() -> FileResponse:
        return FileResponse(web_dir / "index.html")

    @app.get("/app.js", include_in_schema=False)
    def app_js() -> FileResponse:
        return FileResponse(web_dir / "app.js")

    return app


app = create_app()
