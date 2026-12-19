"""Veri modelleri ve başvuru durum makinesi (SQLAlchemy 2.0)."""

from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from enum import Enum
from urllib.parse import urlparse, urlunparse

from sqlalchemy import DateTime, ForeignKey, Integer, JSON, String, Text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class JobStatus(str, Enum):
    DISCOVERED = "DISCOVERED"
    SCORED = "SCORED"
    SKIPPED = "SKIPPED"
    TAILORED = "TAILORED"
    APPROVED = "APPROVED"
    FORM_FILLING = "FORM_FILLING"
    AWAITING_SUBMIT = "AWAITING_SUBMIT"
    APPLIED = "APPLIED"
    FAILED = "FAILED"


class ApplicationStatus(str, Enum):
    DRAFT = "DRAFT"
    APPROVED = "APPROVED"
    FILLING = "FILLING"
    AWAITING_SUBMIT = "AWAITING_SUBMIT"
    SUBMITTED = "SUBMITTED"
    FAILED = "FAILED"


def compute_job_dedup_hash(company: str, title: str, url: str) -> str:
    """
    Aynı ilanın farklı taramalarda tekrar eklenmesini engellemek için
    deterministik SHA-256 parmak izi üretir (UTM/tracking parametrelerini temizler).
    """
    parsed = urlparse(url.strip())
    clean_url = urlunparse((parsed.scheme.lower(), parsed.netloc.lower(), parsed.path.rstrip("/"), "", "", ""))
    normalized = f"{company.strip().lower()}|{title.strip().lower()}|{clean_url}"
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


class MasterProfileRecord(Base):
    __tablename__ = "master_profiles"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False, default="default")
    profile_data: Mapped[dict] = mapped_column(JSON, nullable=False)
    common_qa: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    applications: Mapped[list["Application"]] = relationship(back_populates="profile")


class JobPosting(Base):
    __tablename__ = "job_postings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    dedup_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    source: Mapped[str] = mapped_column(String(64), nullable=False)  # linkedin, kariyernet, greenhouse, manual...
    company: Mapped[str] = mapped_column(String(200), nullable=False)
    title: Mapped[str] = mapped_column(String(250), nullable=False)
    location: Mapped[str] = mapped_column(String(180), nullable=False, default="")
    url: Mapped[str] = mapped_column(Text, nullable=False)
    ats_type: Mapped[str] = mapped_column(String(64), nullable=False, default="unknown")
    language: Mapped[str] = mapped_column(String(16), nullable=False, default="auto")
    description: Mapped[str] = mapped_column(Text, nullable=False)

    match_score: Mapped[int | None] = mapped_column(Integer, nullable=True)
    match_analysis: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default=JobStatus.DISCOVERED.value, index=True)

    discovered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    application: Mapped["Application | None"] = relationship(
        back_populates="job", uselist=False, cascade="all, delete-orphan"
    )
    logs: Mapped[list["ExecutionLog"]] = relationship(back_populates="job", cascade="all, delete-orphan")


class Application(Base):
    __tablename__ = "applications"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    job_id: Mapped[int] = mapped_column(ForeignKey("job_postings.id"), unique=True, nullable=False)
    profile_id: Mapped[int | None] = mapped_column(ForeignKey("master_profiles.id"), nullable=True)

    tailored_cv_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    pdf_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    html_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    cover_letter: Mapped[str | None] = mapped_column(Text, nullable=True)
    filled_form_data: Mapped[dict | None] = mapped_column(JSON, nullable=True)

    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default=ApplicationStatus.DRAFT.value, index=True
    )
    applied_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    job: Mapped["JobPosting"] = relationship(back_populates="application")
    profile: Mapped["MasterProfileRecord | None"] = relationship(back_populates="applications")
    logs: Mapped[list["ExecutionLog"]] = relationship(back_populates="application", cascade="all, delete-orphan")


class ExecutionLog(Base):
    __tablename__ = "execution_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    job_id: Mapped[int | None] = mapped_column(ForeignKey("job_postings.id"), nullable=True, index=True)
    application_id: Mapped[int | None] = mapped_column(ForeignKey("applications.id"), nullable=True, index=True)

    stage: Mapped[str] = mapped_column(String(64), nullable=False)  # score, tailor, pdf_render, browser_fill
    provider_used: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    model_used: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    latency_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    status: Mapped[str] = mapped_column(String(32), nullable=False)  # success, fallback, error
    detail: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    job: Mapped["JobPosting | None"] = relationship(back_populates="logs")
    application: Mapped["Application | None"] = relationship(back_populates="logs")
