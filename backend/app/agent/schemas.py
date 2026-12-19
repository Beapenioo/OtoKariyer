"""Faz 5 HITL Tarayıcı Başvuru Ajanı Pydantic şemaları."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class FormFieldSnapshot(BaseModel):
    """Canlı DOM'dan sıkıştırılmış tek bir form alanı temsili."""

    field_id: str
    frame_index: int = 0
    tag: str
    input_type: str = "text"
    label: str = ""
    name: str = ""
    placeholder: str = ""
    required: bool = False
    options: list[str] = Field(default_factory=list)
    current_value: str = ""


class FormFillInstruction(BaseModel):
    field_id: str
    action: Literal["fill", "select", "upload_cv", "check", "skip"]
    value: str = ""
    confidence: Literal["high", "medium", "low"] = "high"
    reason: str = ""


class FormFillPlan(BaseModel):
    instructions: list[FormFillInstruction] = Field(default_factory=list)
    needs_user_attention: list[str] = Field(
        default_factory=list,
        description="Ajanın bilerek boş bıraktığı veya kullanıcının kontrol etmesi gereken sorular (Türkçe)",
    )


class FilledFieldOutcome(BaseModel):
    field_id: str
    label: str
    action: str
    value_preview: str
    success: bool
    error: str = ""


class AgentSessionResult(BaseModel):
    job_id: int
    status: Literal["AWAITING_SUBMIT", "NEEDS_LOGIN_OR_CAPTCHA", "NO_FORM_FOUND", "FAILED"]
    current_url: str
    fields_detected: int = 0
    fields_filled: int = 0
    cv_uploaded: bool = False
    needs_user_attention: list[str] = Field(default_factory=list)
    filled_summary: list[FilledFieldOutcome] = Field(default_factory=list)
    message: str = ""
    llm_provider: str = ""
    llm_model: str = ""
    latency_ms: int = 0
