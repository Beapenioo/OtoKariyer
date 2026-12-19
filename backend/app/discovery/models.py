"""İlan Keşif Katmanı (Discovery) veri modelleri ve adaptör arayüzü."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Literal, Protocol

from pydantic import BaseModel, Field


class RawJobListing(BaseModel):
    """Her kaynak adaptörünün normalize edip döndürdüğü standart ilan nesnesi."""

    source: str  # linkedin, indeed, glassdoor, kariyernet, greenhouse, lever, ashby, url
    company: str
    title: str
    location: str = ""
    url: str
    description: str = ""
    ats_type: str = "unknown"
    role_cluster: str = ""


class RoleCluster(BaseModel):
    id: str
    name: str
    queries: list[str]
    enabled: bool = True


class ATSBoardTarget(BaseModel):
    company: str
    ats_type: Literal["greenhouse", "lever", "ashby"]
    board_token: str
    enabled: bool = True


class FilterRules(BaseModel):
    """LLM çağrısından ÖNCE çalışan sıfır maliyetli deterministik eleme kuralları."""

    max_experience_years: int = 2
    excluded_title_keywords: list[str] = Field(
        default_factory=lambda: [
            "senior",
            "sr.",
            "sr ",
            "lead",
            "principal",
            "staff",
            "manager",
            "director",
            "head of",
            "architect",
            "vp",
            "chief",
            "kıdemli",
            "kidemli",
            "müdür",
            "mudur",
            "direktör",
            "direktor",
            "takım lideri",
            "ekip lideri",
            "yönetici",
            "yonetici",
        ]
    )
    excluded_companies: list[str] = Field(default_factory=list)
    enforce_location_eligibility: bool = True
    allowed_onsite_regions: list[str] = Field(
        default_factory=lambda: [
            "istanbul",
            "türkiye",
            "turkey",
            "avr",
            "asy",
            "anadolu",
            "avrupa",
            "maslak",
            "levent",
            "kadıköy",
            "ataşehir",
            "ümraniye",
            "beşiktaş",
            "şişli",
            "sarıyer",
            "gebze",
        ]
    )
    disqualifying_description_phrases: list[str] = Field(
        default_factory=lambda: [
            "us citizenship required",
            "u.s. citizenship required",
            "must be a u.s. citizen",
            "must be a us citizen",
            "ts/sci",
            "top secret clearance",
            "security clearance",
            "dod clearance",
            "itar/ear",
            "unable to sponsor",
            "not sponsor visas",
            "cannot sponsor",
            "without visa sponsorship",
            "no visa sponsorship",
            "authorized to work in the u.s.",
            "authorized to work in the united states",
            "us-based only",
            "only within the united states",
        ]
    )


class SearchConfig(BaseModel):
    locations: list[str] = Field(default_factory=lambda: ["Istanbul, Turkey", "Remote"])
    role_clusters: list[RoleCluster] = Field(default_factory=list)
    ats_boards: list[ATSBoardTarget] = Field(default_factory=list)
    filter_rules: FilterRules = Field(default_factory=FilterRules)
    results_per_query: int = 12
    hours_old: int = 72
    schedule_interval_hours: int = 6


class JobSourceAdapter(Protocol):
    """Tüm platform adaptörlerinin uyguladığı ortak arayüz (Adapter Pattern)."""

    source_name: str

    async def fetch_jobs(
        self,
        *,
        queries: list[str],
        locations: list[str],
        results_per_query: int = 12,
        hours_old: int = 72,
    ) -> list[RawJobListing]: ...


def load_search_config(path: Path) -> SearchConfig:
    return SearchConfig.model_validate(json.loads(path.read_text(encoding="utf-8")))


def save_search_config(config: SearchConfig, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(config.model_dump_json(indent=2, ensure_ascii=False), encoding="utf-8")
