"""DOM Form Alanları + Master Profile -> Yapısal Doldurma Planı (LLM Form Planner)."""

from __future__ import annotations

import json

from app.agent.schemas import FormFieldSnapshot, FormFillPlan
from app.cv.schemas import MasterProfile
from app.llm.router import LLMCallMetadata, LLMRouter, TaskTier

FORM_PLANNER_SYSTEM_PROMPT = """
You are a precise, safety-first Human-in-the-Loop job application form filling assistant.
You receive:
1. The candidate's Master Profile (Single Source of Truth) + common_qa answers + tailored cover letter.
2. A compact JSON list of visible form fields extracted from a live job application webpage.

Your job is to return a FormFillPlan specifying what to put in each field_id.

STRICT GROUNDING & SAFETY RULES:
1. NEVER fabricate facts, legal statuses, ID numbers, references, or salary figures not present in Master Profile / common_qa.
2. For name fields: split `full_name` into First Name and Last Name when separate fields exist, or use full name if single field.
3. For URL fields (LinkedIn, GitHub, Portfolio): always include `https://` prefix (e.g. `https://linkedin.com/in/username`, `https://github.com/username`).
4. For `input_type == "file"` fields asking for Resume / CV / Özgeçmiş: return `action: "upload_cv"`, `value: ""`. For unrelated file uploads (e.g. photo, transcript), return `action: "skip"` and mention it in `needs_user_attention`.
5. For `<select>` fields (`tag == "select"`): choose the EXACT option text from `options` that truthfully matches the candidate, with `action: "select"`. If unsure, use `action: "skip"` and note it in `needs_user_attention`.
6. For cover letter / "Why do you want to work here?" / additional info textareas: use the tailored cover letter or a concise truthful summary grounded in the Master Profile, matching the form's language (TR or EN).
7. For demographic/EEO questions, sensitive legal consent checkboxes, or custom questions without a known answer: use `action: "skip"` and list the question clearly in Turkish inside `needs_user_attention` so the human fills it before submitting.
8. Only emit instructions for field_ids that exist in the provided list.
""".strip()


class FormPlannerService:
    def __init__(self, router: LLMRouter) -> None:
        self.router = router

    async def plan_fill(
        self,
        *,
        fields: list[FormFieldSnapshot],
        profile: MasterProfile,
        company: str,
        title: str,
        cover_letter: str = "",
    ) -> tuple[FormFillPlan, LLMCallMetadata]:
        candidate_context = {
            "contact": profile.contact.model_dump(),
            "headline": profile.default_headline,
            "education": [e.model_dump() for e in profile.education],
            "experiences": [
                {"company": e.company, "role": e.role, "dates": f"{e.start_date} - {e.end_date}"}
                for e in profile.experiences
            ],
            "languages": profile.languages,
            "common_qa": profile.common_qa,
            "tailored_cover_letter": cover_letter[:2500] if cover_letter else "",
        }

        compact_fields = [f.model_dump() for f in fields[:60]]

        user_prompt = (
            f"## TARGET JOB\nCompany: {company}\nTitle: {title}\n\n"
            f"## CANDIDATE PROFILE & ANSWERS\n{json.dumps(candidate_context, ensure_ascii=False, indent=2)}\n\n"
            f"## DETECTED LIVE FORM FIELDS\n{json.dumps(compact_fields, ensure_ascii=False, indent=2)}"
        )

        return await self.router.complete_structured(
            system_prompt=FORM_PLANNER_SYSTEM_PROMPT,
            user_prompt=user_prompt,
            response_model=FormFillPlan,
            tier=TaskTier.SMART,
            temperature=0.1,
        )
