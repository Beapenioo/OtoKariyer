"""İlan Keşif Orkestratörü: Adaptör yürütme, sıfır-token ön filtreleme ve tekilleştirme."""

from __future__ import annotations

import logging
from collections import Counter

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import ExecutionLog, JobPosting, JobStatus, compute_job_dedup_hash
from app.discovery.ats_adapter import ATSBoardAdapter
from app.discovery.filters import detect_ats_type, evaluate_prefilter
from app.discovery.jobspy_adapter import JobSpyAdapter
from app.discovery.kariyernet_adapter import KariyerNetAdapter
from app.discovery.models import ATSBoardTarget, FilterRules, RawJobListing, SearchConfig
from app.discovery.universal_url_adapter import UniversalURLAdapter

logger = logging.getLogger(__name__)


class DiscoveryStats(BaseModel):
    fetched: int = 0
    filtered_out: int = 0
    filter_reasons: dict[str, int] = Field(default_factory=dict)
    duplicates: int = 0
    inserted: int = 0
    inserted_job_ids: list[int] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)


class DiscoveryService:
    """Tüm ilan kaynaklarını ortak ön-filtre ve deduplication hattından geçirir."""

    def __init__(self) -> None:
        self.ats_adapter = ATSBoardAdapter()
        self.url_adapter = UniversalURLAdapter()
        self.kariyernet_adapter = KariyerNetAdapter()

    def ingest_listings(
        self,
        db: Session,
        listings: list[RawJobListing],
        rules: FilterRules,
        *,
        bypass_prefilter: bool = False,
    ) -> DiscoveryStats:
        stats = DiscoveryStats(fetched=len(listings))
        reasons: Counter[str] = Counter()
        batch_hashes: set[str] = set()

        for item in listings:
            if not bypass_prefilter:
                verdict = evaluate_prefilter(item, rules)
                if not verdict.passed:
                    stats.filtered_out += 1
                    reasons[verdict.reason] += 1
                    continue

            dedup_hash = compute_job_dedup_hash(item.company, item.title, item.url)
            if dedup_hash in batch_hashes:
                stats.duplicates += 1
                continue
            batch_hashes.add(dedup_hash)

            exists = db.scalar(select(JobPosting.id).where(JobPosting.dedup_hash == dedup_hash))
            if exists is not None:
                stats.duplicates += 1
                continue

            ats_type = item.ats_type if item.ats_type != "unknown" else detect_ats_type(item.url)
            job = JobPosting(
                dedup_hash=dedup_hash,
                source=item.source,
                company=item.company,
                title=item.title,
                location=item.location,
                url=item.url,
                ats_type=ats_type,
                description=item.description or f"{item.title} @ {item.company}",
                status=JobStatus.DISCOVERED.value,
            )
            db.add(job)
            db.flush()
            stats.inserted += 1
            stats.inserted_job_ids.append(job.id)

        stats.filter_reasons = dict(reasons)
        db.commit()
        return stats

    async def ingest_from_url(
        self,
        db: Session,
        url: str,
        rules: FilterRules,
        *,
        bypass_prefilter: bool = True,
    ) -> dict:
        listing = await self.url_adapter.fetch_from_url(url)
        verdict = evaluate_prefilter(listing, rules)
        stats = self.ingest_listings(db, [listing], rules, bypass_prefilter=bypass_prefilter)
        return {
            "listing": listing.model_dump(),
            "prefilter_passed": verdict.passed,
            "prefilter_reason": verdict.reason,
            "stats": stats.model_dump(),
        }

    async def ingest_ats_board(
        self,
        db: Session,
        target: ATSBoardTarget,
        rules: FilterRules,
        *,
        query_keywords: list[str] | None = None,
    ) -> DiscoveryStats:
        raw_jobs = await self.ats_adapter.fetch_board(target)
        if query_keywords:
            lowered_kws = [k.lower() for k in query_keywords if k.strip()]
            raw_jobs = [
                j
                for j in raw_jobs
                if any(kw in j.title.lower() or kw in j.description.lower() for kw in lowered_kws)
            ]
        return self.ingest_listings(db, raw_jobs, rules)

    async def run_discovery(
        self,
        db: Session,
        config: SearchConfig,
        *,
        sources: list[str] | None = None,
        cluster_ids: list[str] | None = None,
        max_queries_per_cluster: int | None = None,
    ) -> DiscoveryStats:
        selected_sources = {s.lower() for s in (sources or ["linkedin", "indeed", "glassdoor", "kariyernet", "ats"])}
        active_clusters = [
            c for c in config.role_clusters if c.enabled and (not cluster_ids or c.id in cluster_ids)
        ]

        queries: list[str] = []
        for cluster in active_clusters:
            q_list = cluster.queries[:max_queries_per_cluster] if max_queries_per_cluster else cluster.queries
            queries.extend(q_list)

        collected: list[RawJobListing] = []
        errors: list[str] = []

        # 1. LinkedIn / Indeed / Glassdoor (JobSpy)
        jobspy_sites = [s for s in ["linkedin", "indeed", "glassdoor"] if s in selected_sources]
        if jobspy_sites and queries:
            try:
                adapter = JobSpyAdapter(sites=jobspy_sites, fetch_linkedin_descriptions=False)
                batch = await adapter.fetch_jobs(
                    queries=queries,
                    locations=config.locations,
                    results_per_query=config.results_per_query,
                    hours_old=config.hours_old,
                )
                collected.extend(batch)
                errors.extend(adapter.warnings)
            except Exception as exc:
                msg = f"jobspy error: {exc}"
                logger.warning(msg)
                errors.append(msg)

        # 2. Kariyer.net
        if "kariyernet" in selected_sources and queries:
            try:
                batch = await self.kariyernet_adapter.fetch_jobs(
                    queries=queries,
                    locations=config.locations,
                    results_per_query=config.results_per_query,
                    hours_old=config.hours_old,
                )
                collected.extend(batch)
            except Exception as exc:
                msg = f"kariyernet error: {exc}"
                logger.warning(msg)
                errors.append(msg)

        # 3. Şirket ATS Panoları (Greenhouse / Lever / Ashby)
        if "ats" in selected_sources:
            for board in config.ats_boards:
                if not board.enabled:
                    continue
                try:
                    batch = await self.ats_adapter.fetch_board(board)
                    collected.extend(batch)
                except Exception as exc:
                    msg = f"ats({board.company}/{board.ats_type}) error: {exc}"
                    logger.warning(msg)
                    errors.append(msg)

        stats = self.ingest_listings(db, collected, config.filter_rules)
        stats.errors = errors

        db.add(
            ExecutionLog(
                stage="discovery",
                provider_used=",".join(sorted(selected_sources)),
                status="error" if (errors and stats.inserted == 0) else "success",
                detail=(
                    f"fetched={stats.fetched}, filtered={stats.filtered_out}, "
                    f"duplicates={stats.duplicates}, inserted={stats.inserted}"
                ),
            )
        )
        db.commit()
        return stats
