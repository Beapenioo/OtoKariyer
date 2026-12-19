"""Faz 1 & Faz 2 çekirdek birim ve entegrasyon testleri."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from openai import RateLimitError
from pydantic import BaseModel

from app.config import BACKEND_DIR
from app.cv.pdf_renderer import CVRenderer
from app.cv.schemas import JobMatchAnalysis, TailoredCV, TailoredExperience, TailoredProject
from app.cv.services import CVTailoringService, JobScoringService, load_master_profile
from app.db.models import Base, compute_job_dedup_hash
from app.db.session import build_engine, get_db
from app.llm.router import LLMRouter, TaskTier
from app.main import app


class _DummyOutput(BaseModel):
    score: int
    label: str


class _FakeProvider:
    def __init__(self, name: str, responses: list[str | Exception]) -> None:
        self.name = name
        self._responses = list(responses)
        self.calls = 0

    def model_for(self, tier: TaskTier) -> str:
        return f"{self.name}-{tier.value}-model"

    async def complete_json(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        tier: TaskTier,
        temperature: float = 0.2,
    ) -> str:
        self.calls += 1
        item = self._responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def _make_rate_limit_error() -> RateLimitError:
    req = httpx.Request("POST", "https://example.com/v1/chat/completions")
    resp = httpx.Response(429, request=req)
    return RateLimitError("Rate limit exceeded", response=resp, body=None)


def test_dedup_hash_ignores_tracking_params():
    h1 = compute_job_dedup_hash(
        "Acme Corp",
        "Forward Deployed Engineer",
        "https://boards.greenhouse.io/acme/jobs/12345?utm_source=linkedin&ref=abc",
    )
    h2 = compute_job_dedup_hash(
        "  acme corp ",
        "forward deployed engineer",
        "https://boards.greenhouse.io/acme/jobs/12345/",
    )
    assert h1 == h2


async def test_llm_router_fallback_on_rate_limit():
    gemini = _FakeProvider("gemini", [_make_rate_limit_error()])
    groq = _FakeProvider("groq", ['```json\n{"score": 91, "label": "strong"}\n```'])

    router = LLMRouter(providers=[gemini, groq])
    result, meta = await router.complete_structured(
        system_prompt="Return score",
        user_prompt="Evaluate candidate",
        response_model=_DummyOutput,
        tier=TaskTier.SMART,
    )

    assert result.score == 91
    assert result.label == "strong"
    assert meta.provider == "groq"
    assert meta.fallback_used is True
    assert gemini.calls == 1
    assert groq.calls == 1


async def test_llm_router_self_repair_on_validation_error():
    groq = _FakeProvider(
        "groq",
        [
            '{"score": "not-an-int", "label": "bad"}',
            '{"score": 84, "label": "fixed"}',
        ],
    )
    router = LLMRouter(providers=[groq])
    result, meta = await router.complete_structured(
        system_prompt="Return score",
        user_prompt="Evaluate",
        response_model=_DummyOutput,
        tier=TaskTier.FAST,
    )

    assert result.score == 84
    assert result.label == "fixed"
    assert meta.attempts == 2
    assert meta.fallback_used is False


async def test_scoring_tailoring_and_pdf_generation(tmp_path: Path):
    profile = load_master_profile(BACKEND_DIR / "data" / "master_profile.example.json")

    score_json = JobMatchAnalysis(
        score=88,
        detected_language="en",
        decision="APPLY",
        matched_skills=["Python", "FastAPI", "PostgreSQL", "LLM APIs", "Playwright"],
        missing_skills=["Kubernetes"],
        key_ats_keywords=["Python", "FastAPI", "Distributed Systems", "LLM", "Client Deployment"],
        reasoning="Adayın backend, LLM entegrasyonu ve müşteri odaklı geliştirme deneyimi FDE rolüyle yüksek uyumlu.",
    ).model_dump_json()

    tailored_json = TailoredCV(
        language="en",
        target_role_headline="Forward Deployed Software Engineer | Python, Backend & AI Systems",
        professional_summary=(
            "Computer Engineering graduate focused on building resilient Python/FastAPI backends, "
            "multi-source data pipelines, and production LLM workflows in close collaboration with enterprise clients."
        ),
        skill_groups=profile.skills,
        experiences=[
            TailoredExperience(
                company=e.company,
                role=e.role,
                location=e.location,
                start_date=e.start_date,
                end_date=e.end_date,
                bullets=e.bullets,
            )
            for e in profile.experiences
        ],
        projects=[
            TailoredProject(
                name=p.name,
                link=p.link,
                date=p.date,
                bullets=p.bullets,
                technologies=p.technologies,
            )
            for p in profile.projects
        ],
        education=profile.education,
        certifications=profile.certifications,
        languages=profile.languages,
        ats_keywords_used=["Python", "FastAPI", "PostgreSQL", "LLM APIs", "Playwright"],
        tailoring_notes="Müşteri odaklı adaptör geliştirme ve LLM fallback mimarisi deneyimleri öne çıkarıldı.",
        cover_letter="Dear Hiring Team,\n\nI am excited to apply for the Forward Deployed Engineer role...",
    ).model_dump_json()

    router = LLMRouter(providers=[_FakeProvider("gemini", [score_json, tailored_json])])

    scorer = JobScoringService(router)
    analysis, score_meta = await scorer.score_job(
        profile=profile,
        company="Palantir-Style Tech",
        title="Forward Deployed Software Engineer",
        description="Looking for a Python, FastAPI, and AI systems engineer who works closely with customers.",
    )
    assert analysis.score == 88
    assert score_meta.provider == "gemini"

    tailor = CVTailoringService(router)
    cv, tailor_meta = await tailor.tailor_cv(
        profile=profile,
        company="Palantir-Style Tech",
        title="Forward Deployed Software Engineer",
        description="Looking for a Python, FastAPI, and AI systems engineer.",
        match_analysis=analysis,
    )
    assert cv.language == "en"
    assert tailor_meta.provider == "gemini"

    renderer = CVRenderer(BACKEND_DIR / "templates")
    pdf_path, html_path = await renderer.render_pdf(
        contact=profile.contact,
        cv=cv,
        output_stem="test_fde_cv",
        output_dir=tmp_path,
    )
    assert html_path.exists()
    assert pdf_path.exists()
    pdf_bytes = pdf_path.read_bytes()
    assert pdf_bytes.startswith(b"%PDF-")
    assert len(pdf_bytes) > 5_000


def test_fastapi_manual_job_idempotency(tmp_path: Path):
    test_db = tmp_path / "test.db"
    test_engine = build_engine(f"sqlite:///{test_db}")
    Base.metadata.create_all(bind=test_engine)

    from sqlalchemy.orm import sessionmaker

    TestingSession = sessionmaker(bind=test_engine, autoflush=False, autocommit=False)

    def _override_db():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _override_db
    try:
        client = TestClient(app)

        health = client.get("/health")
        assert health.status_code == 200
        assert health.json()["status"] == "ok"

        payload = {
            "company": "Example AI",
            "title": "Forward Deployed Engineer",
            "url": "https://jobs.lever.co/exampleai/12345?utm_source=linkedin",
            "description": "We are looking for a strong Python and distributed systems engineer.",
            "location": "Remote",
            "source": "manual",
        }
        r1 = client.post("/api/jobs/manual", json=payload)
        assert r1.status_code == 200
        assert r1.json()["duplicate"] is False

        # Aynı ilan farklı tracking parametresiyle gelirse tekrar eklenmemeli
        payload["url"] = "https://jobs.lever.co/exampleai/12345"
        r2 = client.post("/api/jobs/manual", json=payload)
        assert r2.status_code == 200
        assert r2.json()["duplicate"] is True
        assert r2.json()["id"] == r1.json()["id"]

        listed = client.get("/api/jobs")
        assert listed.status_code == 200
        assert len(listed.json()) == 1
    finally:
        app.dependency_overrides.clear()
