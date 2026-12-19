"""Master Profile, İlan Eşleştirme ve Özelleştirilmiş CV Pydantic şemaları."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class ContactInfo(BaseModel):
    full_name: str
    email: str
    phone: str = ""
    location: str = ""
    linkedin: str = ""
    github: str = ""
    portfolio: str = ""


class EducationItem(BaseModel):
    institution: str
    degree: str
    field_of_study: str
    start_date: str
    end_date: str
    gpa: str = ""
    highlights: list[str] = Field(default_factory=list)


class ExperienceItem(BaseModel):
    id: str
    company: str
    role: str
    location: str = ""
    start_date: str
    end_date: str
    bullets: list[str]
    technologies: list[str] = Field(default_factory=list)


class ProjectItem(BaseModel):
    id: str
    name: str
    role: str = ""
    link: str = ""
    date: str = ""
    bullets: list[str]
    technologies: list[str] = Field(default_factory=list)


class SkillGroup(BaseModel):
    category: str
    skills: list[str]


class MasterProfile(BaseModel):
    """
    Single Source of Truth (Tek Doğru Kaynak).
    LLM'in halüsinasyon yapmaması için tüm gerçek deneyimler, projeler ve metrikler burada tutulur.
    """

    contact: ContactInfo
    default_headline: str = "Computer Engineer"
    summary_notes: str = ""
    education: list[EducationItem] = Field(default_factory=list)
    experiences: list[ExperienceItem] = Field(default_factory=list)
    projects: list[ProjectItem] = Field(default_factory=list)
    skills: list[SkillGroup] = Field(default_factory=list)
    languages: list[str] = Field(default_factory=list)
    certifications: list[str] = Field(default_factory=list)
    target_roles: list[str] = Field(default_factory=list)
    preferred_locations: list[str] = Field(default_factory=list)
    common_qa: dict[str, str] = Field(default_factory=dict)


class JobMatchAnalysis(BaseModel):
    score: int = Field(ge=0, le=100, description="0-100 arası ilan-aday uyum puanı")
    detected_language: Literal["tr", "en"] = Field(description="İlanın ana dili: 'tr' veya 'en'")
    decision: Literal["APPLY", "MAYBE", "SKIP"]
    matched_skills: list[str] = Field(default_factory=list)
    missing_skills: list[str] = Field(default_factory=list)
    key_ats_keywords: list[str] = Field(default_factory=list)
    reasoning: str = Field(description="Puanın kısa ve net mühendislik gerekçesi")


class BatchJobMatchItem(JobMatchAnalysis):
    job_id: int


class BatchJobMatchResponse(BaseModel):
    results: list[BatchJobMatchItem]


class TailoredExperience(BaseModel):
    company: str
    role: str
    location: str = ""
    start_date: str
    end_date: str
    bullets: list[str]


class TailoredProject(BaseModel):
    name: str
    link: str = ""
    date: str = ""
    bullets: list[str]
    technologies: list[str] = Field(default_factory=list)


class TailoredCV(BaseModel):
    """Bir iş ilanına özel olarak üretilmiş, ATS-uyumlu yapısal CV çıktısı."""

    language: Literal["tr", "en"]
    target_role_headline: str
    professional_summary: str
    skill_groups: list[SkillGroup]
    experiences: list[TailoredExperience]
    projects: list[TailoredProject]
    education: list[EducationItem]
    certifications: list[str] = Field(default_factory=list)
    languages: list[str] = Field(default_factory=list)
    ats_keywords_used: list[str] = Field(default_factory=list)
    tailoring_notes: str = Field(
        default="",
        description="Kullanıcıya bu ilan için nelerin öne çıkarıldığını açıklayan kısa not",
    )
    cover_letter: str = Field(
        default="",
        description="İlana özel kısa ve samimi 2-3 paragraflık ön yazı",
    )
