"""FastAPI REST API uç noktaları (Faz 1 & Faz 2 çekirdek akışları)."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agent.browser_agent import browser_agent
from app.config import get_settings
from app.cv.pdf_renderer import CVRenderer
from app.cv.schemas import JobMatchAnalysis, MasterProfile
from app.cv.services import CVTailoringService, JobScoringService, load_master_profile, save_master_profile
from app.db.models import (
    Application,
    ApplicationStatus,
    ExecutionLog,
    JobPosting,
    JobStatus,
    compute_job_dedup_hash,
)
from app.db.session import get_db
from app.discovery.filters import evaluate_prefilter
from app.discovery.models import ATSBoardTarget, RawJobListing, SearchConfig, load_search_config, save_search_config
from app.discovery.service import DiscoveryService
from app.discovery.universal_url_adapter import BotProtectionError, UniversalURLAdapter
from app.llm.router import LLMRouter, LLMRouterError

router = APIRouter()


class ManualJobCreate(BaseModel):
    company: str = Field(min_length=1)
    title: str = Field(min_length=1)
    url: str = Field(min_length=5)
    description: str = Field(min_length=20)
    location: str = ""
    source: str = "manual"
    ats_type: str = "unknown"


class DiscoveryRunRequest(BaseModel):
    sources: list[str] = Field(default_factory=lambda: ["linkedin", "indeed", "glassdoor", "kariyernet", "ats"])
    cluster_ids: list[str] | None = None
    max_queries_per_cluster: int | None = None


class DiscoveryFromURLRequest(BaseModel):
    url: str = Field(min_length=8)
    bypass_prefilter: bool = True


class ATSBoardPullRequest(BaseModel):
    company: str = Field(min_length=1)
    ats_type: str = Field(pattern="^(greenhouse|lever|ashby)$")
    board_token: str = Field(min_length=1)
    query_keywords: list[str] | None = None


class JobStatusUpdateRequest(BaseModel):
    status: JobStatus


class BatchScoreRequest(BaseModel):
    limit: int = Field(default=25, ge=1, le=100)


class AgentFillRequest(BaseModel):
    resume_open_tab: bool = False


def _get_search_config() -> SearchConfig:
    settings = get_settings()
    if settings.search_profiles_path.exists():
        return load_search_config(settings.search_profiles_path)
    return SearchConfig()


async def _ensure_job_description(job: JobPosting) -> None:
    """Lazy Enrichment: Toplu taramada açıklaması/şirketi eksik gelen ilanın detayını yalnızca gerektiğinde çeker."""
    needs_desc = len((job.description or "").strip()) < 140
    needs_company = job.company in {"Kariyer.net İşvereni", "Unknown Company", ""}
    if not needs_desc and not needs_company:
        return
    if not job.url or not job.url.startswith("http"):
        return
    try:
        listing = await UniversalURLAdapter(timeout_seconds=12.0).fetch_from_url(
            job.url, allow_browser_fallback=False
        )
        if len(listing.description.strip()) > len((job.description or "").strip()):
            job.description = listing.description.strip()
        if needs_company and listing.company and listing.company not in {"Kariyer", "Kariyer.net İşvereni", "Unknown Company"}:
            job.company = listing.company
            if listing.title and len(listing.title) < len(job.title):
                job.title = listing.title
    except Exception:
        # Detay çekilemezse mevcut başlık/şirket/açıklama ile devam et
        return


def _get_active_profile() -> MasterProfile:
    settings = get_settings()
    if settings.master_profile_path.exists():
        return load_master_profile(settings.master_profile_path)
    example_path = settings.data_dir / "master_profile.example.json"
    if example_path.exists():
        return load_master_profile(example_path)
    raise HTTPException(
        status_code=404,
        detail="Master profile bulunamadı. Lütfen PUT /api/profile ile profilinizi kaydedin.",
    )


@router.get("/health")
def health_check() -> dict:
    settings = get_settings()
    return {
        "status": "ok",
        "configured_llm_providers": settings.configured_providers(),
        "master_profile_exists": settings.master_profile_path.exists(),
        "min_match_score": settings.min_match_score,
    }


@router.get("/api/profile", response_model=MasterProfile)
def get_profile() -> MasterProfile:
    return _get_active_profile()


@router.put("/api/profile", response_model=MasterProfile)
def update_profile(profile: MasterProfile) -> MasterProfile:
    settings = get_settings()
    save_master_profile(profile, settings.master_profile_path)
    return profile


@router.post("/api/jobs/manual")
def create_manual_job(payload: ManualJobCreate, db: Session = Depends(get_db)) -> dict:
    dedup_hash = compute_job_dedup_hash(payload.company, payload.title, payload.url)
    existing = db.scalar(select(JobPosting).where(JobPosting.dedup_hash == dedup_hash))
    if existing:
        return {"id": existing.id, "status": existing.status, "duplicate": True}

    job = JobPosting(
        dedup_hash=dedup_hash,
        source=payload.source,
        company=payload.company,
        title=payload.title,
        location=payload.location,
        url=payload.url,
        ats_type=payload.ats_type,
        description=payload.description,
        status=JobStatus.DISCOVERED.value,
    )
    db.add(job)
    db.commit()
    db.refresh(job)
    return {"id": job.id, "status": job.status, "duplicate": False}


@router.get("/api/jobs")
def list_jobs(
    status: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> list[dict]:
    stmt = select(JobPosting).order_by(JobPosting.discovered_at.desc())
    if status:
        stmt = stmt.where(JobPosting.status == status)
    jobs = db.scalars(stmt).all()
    return [
        {
            "id": j.id,
            "source": j.source,
            "company": j.company,
            "title": j.title,
            "location": j.location,
            "url": j.url,
            "ats_type": j.ats_type,
            "language": j.language,
            "match_score": j.match_score,
            "match_analysis": j.match_analysis,
            "status": j.status,
            "discovered_at": j.discovered_at.isoformat() if j.discovered_at else None,
            "has_pdf": bool(j.application and j.application.pdf_path and Path(j.application.pdf_path).exists()),
            "has_html": bool(j.application and j.application.html_path and Path(j.application.html_path).exists()),
            "application_status": j.application.status if j.application else None,
            "tailoring_notes": (j.application.tailored_cv_json or {}).get("tailoring_notes") if j.application else None,
            "ats_keywords_used": (j.application.tailored_cv_json or {}).get("ats_keywords_used", []) if j.application else [],
            "cover_letter": j.application.cover_letter if j.application else None,
        }
        for j in jobs
    ]


@router.get("/api/jobs/{job_id}")
def get_job_detail(job_id: int, db: Session = Depends(get_db)) -> dict:
    job = db.get(JobPosting, job_id)
    if not job:
        raise HTTPException(status_code=404, detail="İlan bulunamadı.")

    app_rec = job.application
    return {
        "id": job.id,
        "source": job.source,
        "company": job.company,
        "title": job.title,
        "location": job.location,
        "url": job.url,
        "ats_type": job.ats_type,
        "language": job.language,
        "description": job.description,
        "match_score": job.match_score,
        "match_analysis": job.match_analysis,
        "status": job.status,
        "discovered_at": job.discovered_at.isoformat() if job.discovered_at else None,
        "application": {
            "id": app_rec.id,
            "status": app_rec.status,
            "tailored_cv_json": app_rec.tailored_cv_json,
            "cover_letter": app_rec.cover_letter,
            "has_pdf": bool(app_rec.pdf_path and Path(app_rec.pdf_path).exists()),
            "has_html": bool(app_rec.html_path and Path(app_rec.html_path).exists()),
            "applied_at": app_rec.applied_at.isoformat() if app_rec.applied_at else None,
        }
        if app_rec
        else None,
    }


@router.patch("/api/jobs/{job_id}/status")
def update_job_status(job_id: int, payload: JobStatusUpdateRequest, db: Session = Depends(get_db)) -> dict:
    job = db.get(JobPosting, job_id)
    if not job:
        raise HTTPException(status_code=404, detail="İlan bulunamadı.")

    job.status = payload.status.value
    if job.application:
        if payload.status == JobStatus.APPROVED:
            job.application.status = ApplicationStatus.APPROVED.value
        elif payload.status == JobStatus.APPLIED:
            job.application.status = ApplicationStatus.SUBMITTED.value
            job.application.applied_at = datetime.now(timezone.utc)
        elif payload.status == JobStatus.AWAITING_SUBMIT:
            job.application.status = ApplicationStatus.AWAITING_SUBMIT.value

    db.commit()
    return {"id": job.id, "status": job.status}


@router.delete("/api/jobs/{job_id}")
def delete_job(job_id: int, db: Session = Depends(get_db)) -> dict:
    job = db.get(JobPosting, job_id)
    if not job:
        raise HTTPException(status_code=404, detail="İlan bulunamadı.")
    db.delete(job)
    db.commit()
    return {"deleted": True, "id": job_id}


@router.get("/api/jobs/{job_id}/cv/html")
def get_tailored_cv_html(job_id: int, db: Session = Depends(get_db)) -> HTMLResponse:
    job = db.get(JobPosting, job_id)
    if not job or not job.application or not job.application.html_path:
        raise HTTPException(status_code=404, detail="Bu ilan için üretilmiş CV önizlemesi yok.")
    html_file = Path(job.application.html_path)
    if not html_file.exists():
        raise HTTPException(status_code=404, detail="CV HTML dosyası diskte bulunamadı.")
    return HTMLResponse(content=html_file.read_text(encoding="utf-8"))


@router.get("/api/jobs/{job_id}/cv/pdf")
def get_tailored_cv_pdf(job_id: int, db: Session = Depends(get_db)) -> FileResponse:
    job = db.get(JobPosting, job_id)
    if not job or not job.application or not job.application.pdf_path:
        raise HTTPException(status_code=404, detail="Bu ilan için üretilmiş PDF CV yok.")
    pdf_file = Path(job.application.pdf_path)
    if not pdf_file.exists():
        raise HTTPException(status_code=404, detail="CV PDF dosyası diskte bulunamadı.")
    return FileResponse(path=str(pdf_file), media_type="application/pdf", filename=pdf_file.name)


@router.post("/api/jobs/score-batch")
async def score_batch_jobs(payload: BatchScoreRequest, db: Session = Depends(get_db)) -> dict:
    jobs = db.scalars(
        select(JobPosting)
        .where(JobPosting.status == JobStatus.DISCOVERED.value)
        .order_by(JobPosting.discovered_at.desc())
        .limit(payload.limit)
    ).all()

    if not jobs:
        return {"processed": 0, "scored": 0, "failed": 0, "results": []}

    profile = _get_active_profile()
    settings = get_settings()
    scorer = JobScoringService(LLMRouter(settings=settings))

    # 1. Aşama: Eksik açıklamaları nazik hızla (Kariyer.net rate-limit yemeden) zenginleştir
    config = _get_search_config()
    enriched: list[dict] = []
    for j in jobs:
        desc = j.description
        company = j.company
        title = j.title
        url = j.url

        needs_desc = len((desc or "").strip()) < 160
        needs_company = company in {"Kariyer.net İşvereni", "Unknown Company", ""}
        if (needs_desc or needs_company) and url and url.startswith("http"):
            try:
                listing = await UniversalURLAdapter(timeout_seconds=12.0).fetch_from_url(
                    url, allow_browser_fallback=False
                )
                if len(listing.description.strip()) > len((desc or "").strip()):
                    desc = listing.description.strip()
                if needs_company and listing.company and listing.company not in {
                    "Kariyer",
                    "Kariyer.net İşvereni",
                    "Unknown Company",
                }:
                    company = listing.company
                    if listing.title and len(listing.title) < len(title):
                        title = listing.title
            except Exception:
                pass
            await asyncio.sleep(0.35)

        enriched.append(
            {
                "id": j.id,
                "source": j.source,
                "company": company,
                "title": title,
                "location": j.location,
                "url": url,
                "ats_type": j.ats_type,
                "description": desc,
            }
        )

    jobs_by_id = {j.id: j for j in jobs}
    snap_by_id = {s["id"]: s for s in enriched}

    # 1.5 Aşama: Zenginleştirilmiş tam metin üzerinde SIFIR-TOKEN ön-filtreyi tekrar çalıştır
    # (Örn: tam açıklamada 'en az 3 yıl deneyim' veya 'US citizenship' çıkarsa LLM'e gitmeden ele!)
    eligible_for_llm: list[dict] = []
    scored = 0
    failed = 0
    results: list[dict] = []

    for snap in enriched:
        job = jobs_by_id[snap["id"]]
        job.company = snap["company"]
        job.title = snap["title"]
        job.description = snap["description"]

        verdict = evaluate_prefilter(
            RawJobListing(
                source=snap["source"],
                company=snap["company"],
                title=snap["title"],
                location=snap["location"],
                url=snap["url"],
                description=snap["description"],
                ats_type=snap["ats_type"],
            ),
            config.filter_rules,
        )
        if not verdict.passed:
            job.status = JobStatus.SKIPPED.value
            job.match_score = 0
            job.match_analysis = {
                "score": 0,
                "detected_language": "tr",
                "decision": "SKIP",
                "matched_skills": [],
                "missing_skills": [verdict.reason],
                "key_ats_keywords": [],
                "reasoning": f"Tam ilan metni çekildikten sonra kural filtresiyle elendi ({verdict.reason}).",
            }
            scored += 1
            results.append({"job_id": job.id, "score": 0, "status": JobStatus.SKIPPED.value, "reason": verdict.reason})
        else:
            eligible_for_llm.append(snap)

    db.commit()

    # 2. Aşama: Batch Packing — yalnızca uygun ilanları 5'erli paketlerde TEK LLM çağrısıyla puanla
    pack_size = 5
    for start_idx in range(0, len(eligible_for_llm), pack_size):
        pack = eligible_for_llm[start_idx : start_idx + pack_size]
        try:
            batch_resp, meta = await scorer.score_jobs_pack(profile=profile, jobs=pack)
            returned_ids: set[int] = set()
            for item in batch_resp.results:
                job = jobs_by_id.get(item.job_id)
                if not job:
                    continue
                returned_ids.add(item.job_id)
                snap = snap_by_id[item.job_id]
                job.company = snap["company"]
                job.title = snap["title"]
                job.description = snap["description"]
                job.match_score = item.score
                job.language = item.detected_language
                job.match_analysis = item.model_dump(exclude={"job_id"})
                job.status = (
                    JobStatus.SCORED.value if item.score >= settings.min_match_score else JobStatus.SKIPPED.value
                )
                scored += 1
                results.append({"job_id": job.id, "score": item.score, "status": job.status})

            db.add(
                ExecutionLog(
                    stage="score_batch",
                    provider_used=meta.provider,
                    model_used=meta.model,
                    latency_ms=meta.latency_ms,
                    status="fallback" if meta.fallback_used else "success",
                    detail=f"packed={len(pack)}, scored={len(returned_ids)}",
                )
            )
            db.commit()
        except LLMRouterError as exc:
            db.add(ExecutionLog(stage="score_batch", status="error", detail=str(exc)[:400]))
            db.commit()
            failed += len(pack)
            for s in pack:
                results.append({"job_id": s["id"], "error": str(exc)})

        if start_idx + pack_size < len(eligible_for_llm):
            await asyncio.sleep(2.0)

    return {"processed": len(jobs), "scored": scored, "failed": failed, "results": results}


@router.get("/api/agent/status")
def get_agent_status() -> dict:
    return browser_agent.session_info()


@router.post("/api/agent/close")
async def close_agent_browser() -> dict:
    await browser_agent.close()
    return {"closed": True}


@router.post("/api/agent/jobs/{job_id}/fill")
async def fill_job_application_endpoint(
    job_id: int,
    payload: AgentFillRequest,
    db: Session = Depends(get_db),
) -> dict:
    job = db.get(JobPosting, job_id)
    if not job:
        raise HTTPException(status_code=404, detail="İlan bulunamadı.")

    profile = _get_active_profile()
    settings = get_settings()
    llm_router = LLMRouter(settings=settings)

    pdf_path = Path(job.application.pdf_path) if (job.application and job.application.pdf_path) else None
    cover_letter = (job.application.cover_letter or "") if job.application else ""

    job.status = JobStatus.FORM_FILLING.value
    db.commit()

    try:
        result = await browser_agent.fill_application_form(
            job_id=job.id,
            job_url=job.url,
            company=job.company,
            title=job.title,
            profile=profile,
            router=llm_router,
            pdf_path=pdf_path,
            cover_letter=cover_letter,
            resume_open_tab=payload.resume_open_tab,
        )
    except LLMRouterError as exc:
        job.status = JobStatus.FAILED.value
        db.add(ExecutionLog(job_id=job.id, stage="browser_fill", status="error", detail=str(exc)))
        db.commit()
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    if result.status == "AWAITING_SUBMIT":
        job.status = JobStatus.AWAITING_SUBMIT.value
    elif result.status == "FAILED":
        job.status = JobStatus.FAILED.value
    else:
        job.status = JobStatus.AWAITING_SUBMIT.value

    if job.application:
        job.application.filled_form_data = result.model_dump()
        job.application.status = ApplicationStatus.AWAITING_SUBMIT.value

    db.add(
        ExecutionLog(
            job_id=job.id,
            application_id=job.application.id if job.application else None,
            stage="browser_fill",
            provider_used=result.llm_provider,
            model_used=result.llm_model,
            latency_ms=result.latency_ms,
            status="success" if result.status == "AWAITING_SUBMIT" else "error",
            detail=f"status={result.status}, filled={result.fields_filled}/{result.fields_detected}, cv={result.cv_uploaded}",
        )
    )
    db.commit()
    return result.model_dump()


@router.get("/api/logs")
def list_execution_logs(
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
) -> list[dict]:
    logs = db.scalars(select(ExecutionLog).order_by(ExecutionLog.created_at.desc()).limit(limit)).all()
    return [
        {
            "id": log.id,
            "job_id": log.job_id,
            "application_id": log.application_id,
            "stage": log.stage,
            "provider_used": log.provider_used,
            "model_used": log.model_used,
            "latency_ms": log.latency_ms,
            "status": log.status,
            "detail": log.detail,
            "created_at": log.created_at.isoformat() if log.created_at else None,
        }
        for log in logs
    ]


@router.get("/api/discovery/profiles", response_model=SearchConfig)
def get_discovery_profiles() -> SearchConfig:
    return _get_search_config()


@router.put("/api/discovery/profiles", response_model=SearchConfig)
def update_discovery_profiles(config: SearchConfig) -> SearchConfig:
    settings = get_settings()
    save_search_config(config, settings.search_profiles_path)
    return config


@router.post("/api/discovery/run")
async def run_discovery_endpoint(payload: DiscoveryRunRequest, db: Session = Depends(get_db)) -> dict:
    config = _get_search_config()
    service = DiscoveryService()
    stats = await service.run_discovery(
        db,
        config,
        sources=payload.sources,
        cluster_ids=payload.cluster_ids,
        max_queries_per_cluster=payload.max_queries_per_cluster,
    )
    return stats.model_dump()


@router.post("/api/discovery/from-url")
async def discover_from_url_endpoint(payload: DiscoveryFromURLRequest, db: Session = Depends(get_db)) -> dict:
    config = _get_search_config()
    service = DiscoveryService()
    try:
        return await service.ingest_from_url(
            db,
            payload.url,
            config.filter_rules,
            bypass_prefilter=payload.bypass_prefilter,
        )
    except BotProtectionError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"URL okunamadı: {exc}") from exc


@router.post("/api/discovery/refilter")
def refilter_existing_jobs(db: Session = Depends(get_db)) -> dict:
    """Mevcut DISCOVERED/SCORED ilanları güncel lokasyon, kıdem ve vatandaşlık kurallarıyla tekrar eler."""
    config = _get_search_config()
    candidates = db.scalars(
        select(JobPosting).where(JobPosting.status.in_([JobStatus.DISCOVERED.value, JobStatus.SCORED.value]))
    ).all()

    skipped = 0
    kept = 0
    reasons: dict[str, int] = {}
    for job in candidates:
        raw = RawJobListing(
            source=job.source,
            company=job.company,
            title=job.title,
            location=job.location,
            url=job.url,
            description=job.description,
            ats_type=job.ats_type,
        )
        verdict = evaluate_prefilter(raw, config.filter_rules)
        if not verdict.passed:
            job.status = JobStatus.SKIPPED.value
            skipped += 1
            reasons[verdict.reason] = reasons.get(verdict.reason, 0) + 1
        else:
            kept += 1

    db.commit()
    return {"checked": len(candidates), "kept": kept, "skipped": skipped, "reasons": reasons}


@router.post("/api/discovery/ats-board")
async def pull_ats_board_endpoint(payload: ATSBoardPullRequest, db: Session = Depends(get_db)) -> dict:
    config = _get_search_config()
    service = DiscoveryService()
    target = ATSBoardTarget(
        company=payload.company,
        ats_type=payload.ats_type,  # type: ignore[arg-type]
        board_token=payload.board_token,
    )
    try:
        stats = await service.ingest_ats_board(
            db,
            target,
            config.filter_rules,
            query_keywords=payload.query_keywords,
        )
        return stats.model_dump()
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"ATS panosu okunamadı: {exc}") from exc


@router.post("/api/jobs/{job_id}/score")
async def score_job_endpoint(job_id: int, db: Session = Depends(get_db)) -> dict:
    job = db.get(JobPosting, job_id)
    if not job:
        raise HTTPException(status_code=404, detail="İlan bulunamadı.")

    profile = _get_active_profile()
    settings = get_settings()
    scorer = JobScoringService(LLMRouter(settings=settings))

    await _ensure_job_description(job)
    try:
        analysis, meta = await scorer.score_job(
            profile=profile,
            company=job.company,
            title=job.title,
            description=job.description,
            location=job.location,
        )
    except LLMRouterError as exc:
        db.add(ExecutionLog(job_id=job.id, stage="score", status="error", detail=str(exc)))
        db.commit()
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    job.match_score = analysis.score
    job.language = analysis.detected_language
    job.match_analysis = analysis.model_dump()
    job.status = (
        JobStatus.SCORED.value if analysis.score >= settings.min_match_score else JobStatus.SKIPPED.value
    )
    db.add(
        ExecutionLog(
            job_id=job.id,
            stage="score",
            provider_used=meta.provider,
            model_used=meta.model,
            latency_ms=meta.latency_ms,
            status="fallback" if meta.fallback_used else "success",
            detail=f"score={analysis.score}, decision={analysis.decision}",
        )
    )
    db.commit()
    return {"job_id": job.id, "status": job.status, "analysis": analysis.model_dump(), "llm": meta.__dict__}


@router.post("/api/jobs/{job_id}/tailor")
async def tailor_cv_endpoint(job_id: int, db: Session = Depends(get_db)) -> dict:
    job = db.get(JobPosting, job_id)
    if not job:
        raise HTTPException(status_code=404, detail="İlan bulunamadı.")

    profile = _get_active_profile()
    settings = get_settings()
    tailor_service = CVTailoringService(LLMRouter(settings=settings))

    await _ensure_job_description(job)
    prior_analysis = JobMatchAnalysis.model_validate(job.match_analysis) if job.match_analysis else None

    try:
        tailored_cv, meta = await tailor_service.tailor_cv(
            profile=profile,
            company=job.company,
            title=job.title,
            description=job.description,
            match_analysis=prior_analysis,
        )
    except LLMRouterError as exc:
        db.add(ExecutionLog(job_id=job.id, stage="tailor", status="error", detail=str(exc)))
        db.commit()
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    renderer = CVRenderer(settings.templates_dir)
    pdf_path, html_path = await renderer.render_pdf(
        contact=profile.contact,
        cv=tailored_cv,
        output_stem=f"job_{job.id}_{job.company}_{job.title}",
        output_dir=settings.generated_cvs_dir,
    )

    application = job.application or Application(job_id=job.id)
    application.tailored_cv_json = tailored_cv.model_dump()
    application.pdf_path = str(pdf_path)
    application.html_path = str(html_path)
    application.cover_letter = tailored_cv.cover_letter
    application.status = ApplicationStatus.DRAFT.value
    db.add(application)

    job.status = JobStatus.TAILORED.value
    db.flush()
    db.add(
        ExecutionLog(
            job_id=job.id,
            application_id=application.id,
            stage="tailor",
            provider_used=meta.provider,
            model_used=meta.model,
            latency_ms=meta.latency_ms,
            status="fallback" if meta.fallback_used else "success",
            detail=f"pdf={pdf_path.name}",
        )
    )
    db.commit()

    return {
        "job_id": job.id,
        "application_id": application.id,
        "pdf_path": str(pdf_path),
        "html_path": str(html_path),
        "tailoring_notes": tailored_cv.tailoring_notes,
        "ats_keywords_used": tailored_cv.ats_keywords_used,
        "llm": meta.__dict__,
    }
