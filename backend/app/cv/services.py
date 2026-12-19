"""AI İlan Puanlama ve Halüsinasyonsuz CV Özelleştirme Servisleri."""

from __future__ import annotations

import json
from pathlib import Path

from app.cv.schemas import BatchJobMatchResponse, JobMatchAnalysis, MasterProfile, TailoredCV
from app.llm.router import LLMCallMetadata, LLMRouter, TaskTier


def load_master_profile(path: Path) -> MasterProfile:
    raw = json.loads(path.read_text(encoding="utf-8"))
    return MasterProfile.model_validate(raw)


def save_master_profile(profile: MasterProfile, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(profile.model_dump_json(indent=2, ensure_ascii=False), encoding="utf-8")


SCORER_SYSTEM_PROMPT = """
You are a senior technical recruiter and Forward Deployed Engineering hiring evaluator.
Evaluate how well the candidate's Master Profile matches the target job posting.

Scoring rubric (0-100):
- 85-100: Strong match on core tech stack, role seniority, and domain.
- 65-84: Good match with minor learnable gaps; definitely worth tailoring and applying.
- 40-64: Partial match; significant skill or seniority mismatch.
- 0-39: Poor match (wrong field, requires 7+ years when candidate is new grad, etc.).

Rules:
- Be objective and strict. Never inflate scores.
- HARD ELIGIBILITY CHECK (Location & Work Auth): Candidate is based in Istanbul, Turkey (Turkish citizen). If the job is strictly on-site or hybrid OUTSIDE Turkey OR requires US citizenship / DoD security clearance / local work permit without visa sponsorship, assign score <= 20 and decision = 'SKIP', stating this first in `reasoning`.
- HARD SENIORITY CHECK: Candidate is a 2026 Computer Engineering new graduate with 1 remote internship. If the job description requires 3+ years of experience ("en az 3 yıl", "3+ years", "3 yıl deneyimli", etc.), assign score <= 25 and decision = 'SKIP'. If it asks for 1-2 years, evaluate fairly but explicitly list "1-2 yıl deneyim şartı" in `missing_skills`.
- INCOMPLETE DESCRIPTION GUARD: If the job description is missing or just a short placeholder (< 160 chars like "Title @ Company") with no real requirements, NEVER give score > 58 (cap at 55-58, decision = 'MAYBE') and warn in `reasoning`: "İlan metni tam çekilemedi; deneyim yılı şartını linkten kontrol et."
- Detect the primary language of the job description ('tr' for Turkish, 'en' for English).
- Extract the top 8-12 concrete ATS keywords from the job description.
- Write `reasoning` concisely in Turkish so the candidate can review it quickly.
""".strip()


TAILOR_SYSTEM_PROMPT = """
You are an expert technical resume writer specializing in ATS-optimized software engineering CVs.
Your task is to tailor the candidate's Master Profile for a specific job posting.

STRICT ANTI-HALLUCINATION RULES (NON-NEGOTIABLE):
1. Use ONLY companies, roles, dates, degrees, projects, metrics, and technologies that exist in the Master Profile.
2. NEVER invent fake work experience, fake numbers/metrics, fake degrees, or skills the candidate does not possess.
3. You MAY rephrase bullet points for clarity, stronger action verbs, and natural alignment with truthfully supported ATS keywords.
4. Strictly target a crisp 1-page A4 layout for an entry-level/junior candidate: select the top 2–3 most relevant experiences (2–3 concise bullets each), the top 2–3 most relevant projects (2 concise bullets each), and 3–4 compact skill categories. Omit less relevant projects rather than spilling sparsely onto page 2.
5. Output the CV content (`target_role_headline`, `professional_summary`, `experiences`, `projects`, `skill_groups`, `cover_letter`) strictly in the job posting's language ('tr' or 'en').
6. Write `tailoring_notes` in Turkish explaining clearly what was prioritized for this job so the user can approve it.
""".strip()


class JobScoringService:
    def __init__(self, router: LLMRouter) -> None:
        self.router = router

    async def score_job(
        self,
        *,
        profile: MasterProfile,
        company: str,
        title: str,
        description: str,
        location: str = "",
    ) -> tuple[JobMatchAnalysis, LLMCallMetadata]:
        # Token tasarrufu: puanlama için yalnızca kritik profil özetini gönderiyoruz.
        compact_profile = {
            "headline": profile.default_headline,
            "location": profile.contact.location,
            "preferred_locations": profile.preferred_locations,
            "common_qa": profile.common_qa,
            "target_roles": profile.target_roles,
            "skills": [g.model_dump() for g in profile.skills],
            "education": [
                {"degree": e.degree, "field": e.field_of_study, "dates": f"{e.start_date} - {e.end_date}"}
                for e in profile.education
            ],
            "experiences": [
                {
                    "role": e.role,
                    "company": e.company,
                    "dates": f"{e.start_date} - {e.end_date}",
                    "technologies": e.technologies,
                    "bullets": e.bullets,
                }
                for e in profile.experiences
            ],
            "projects": [
                {"name": p.name, "technologies": p.technologies, "bullets": p.bullets}
                for p in profile.projects
            ],
        }

        user_prompt = (
            f"## CANDIDATE MASTER PROFILE\n{json.dumps(compact_profile, ensure_ascii=False, separators=(',', ':'))}\n\n"
            f"## TARGET JOB POSTING\n"
            f"Company: {company}\n"
            f"Title: {title}\n"
            f"Location: {location or 'Unspecified'}\n"
            f"Description:\n{description[:3500]}"
        )

        return await self.router.complete_structured(
            system_prompt=SCORER_SYSTEM_PROMPT,
            user_prompt=user_prompt,
            response_model=JobMatchAnalysis,
            tier=TaskTier.FAST,
            temperature=0.1,
        )

    async def score_jobs_pack(
        self,
        *,
        profile: MasterProfile,
        jobs: list[dict],
    ) -> tuple[BatchJobMatchResponse, LLMCallMetadata]:
        """
        Batch Packing (FDE Maliyet & RPM Optimizasyonu):
        Aday profilini yalnızca 1 kez gönderip tek bir LLM çağrısında 5 ilanı birden puanlar.
        RPM tüketimini %80, tekrar eden profil tokenlarını ~%75 azaltır.
        """
        compact_profile = {
            "headline": profile.default_headline,
            "location": profile.contact.location,
            "preferred_locations": profile.preferred_locations,
            "common_qa": profile.common_qa,
            "target_roles": profile.target_roles,
            "skills": [g.model_dump() for g in profile.skills],
            "education": [
                {"degree": e.degree, "field": e.field_of_study, "gpa": e.gpa, "dates": f"{e.start_date}-{e.end_date}"}
                for e in profile.education
            ],
            "experiences": [
                {"role": e.role, "company": e.company, "dates": f"{e.start_date}-{e.end_date}", "tech": e.technologies}
                for e in profile.experiences
            ],
            "projects": [
                {"name": p.name, "tech": p.technologies}
                for p in profile.projects
            ],
        }

        packed_jobs = [
            {
                "job_id": j["id"],
                "company": j["company"],
                "title": j["title"],
                "location": j.get("location") or "Unspecified",
                "description": (j.get("description") or "")[:1400],
            }
            for j in jobs
        ]

        batch_system = (
            f"{SCORER_SYSTEM_PROMPT}\n\n"
            "BATCH RULE: Evaluate EVERY job in the provided JSON array and return one entry per job_id "
            "inside `results` keeping the exact `job_id` integer."
        )
        user_prompt = (
            f"## CANDIDATE MASTER PROFILE\n{json.dumps(compact_profile, ensure_ascii=False, separators=(',', ':'))}\n\n"
            f"## TARGET JOBS BATCH ({len(packed_jobs)} jobs)\n"
            f"{json.dumps(packed_jobs, ensure_ascii=False, separators=(',', ':'))}"
        )

        return await self.router.complete_structured(
            system_prompt=batch_system,
            user_prompt=user_prompt,
            response_model=BatchJobMatchResponse,
            tier=TaskTier.FAST,
            temperature=0.1,
        )


class CVTailoringService:
    def __init__(self, router: LLMRouter) -> None:
        self.router = router

    async def tailor_cv(
        self,
        *,
        profile: MasterProfile,
        company: str,
        title: str,
        description: str,
        match_analysis: JobMatchAnalysis | None = None,
    ) -> tuple[TailoredCV, LLMCallMetadata]:
        analysis_block = ""
        if match_analysis:
            analysis_block = (
                "\n## PRE-COMPUTED MATCH ANALYSIS\n"
                f"Target Language: {match_analysis.detected_language}\n"
                f"Matched Skills: {', '.join(match_analysis.matched_skills[:12])}\n"
                f"Key ATS Keywords: {', '.join(match_analysis.key_ats_keywords[:12])}\n"
            )

        # Token diyeti: CV üretimi için yalnızca özgeçmiş verilerini sıkıştırılmış JSON olarak gönder
        cv_profile_dict = profile.model_dump(exclude={"target_roles", "preferred_locations", "common_qa"})

        user_prompt = (
            f"## CANDIDATE MASTER PROFILE (SINGLE SOURCE OF TRUTH)\n"
            f"{json.dumps(cv_profile_dict, ensure_ascii=False, separators=(',', ':'))}\n"
            f"{analysis_block}\n"
            f"## TARGET JOB POSTING\n"
            f"Company: {company}\n"
            f"Title: {title}\n"
            f"Description:\n{description[:3500]}"
        )

        return await self.router.complete_structured(
            system_prompt=TAILOR_SYSTEM_PROMPT,
            user_prompt=user_prompt,
            response_model=TailoredCV,
            tier=TaskTier.SMART,
            temperature=0.25,
        )
