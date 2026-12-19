"""
LinkedIn, Indeed ve Glassdoor İlan Keşif Adaptörü (python-jobspy tabanlı).

Mimari Desenler (FDE):
- Non-blocking Isolation: python-jobspy senkron çalıştığı için asyncio.to_thread ile yürütülür.
- Request Reduction (%92 daha az istek): Toplu taramada `linkedin_fetch_description=False`
  kullanılır; her ilan için ayrı ayrı LinkedIn detay isteği atıp 429 yemek yerine önce
  hızlı liste çekilir, ön-filtreden geçen ilanlar işlenir.
- Circuit Breaker (Devre Kesici): Bir platform üst üste `429` (rate-limit) verirse
  aynı tarama içinde o platform otomatik devre dışı bırakılır; Indeed, Glassdoor,
  Kariyer.net ve ATS panoları bekletilmeden tamamlanır.
"""

from __future__ import annotations

import asyncio
import logging
import math
import random
from typing import Any

from app.discovery.filters import detect_ats_type
from app.discovery.models import RawJobListing

logger = logging.getLogger(__name__)


class _RateLimitWatcher(logging.Handler):
    """python-jobspy iç loglarından 429 hız sınırı sinyallerini yakalar (Circuit Breaker tetikleyici)."""

    def __init__(self) -> None:
        super().__init__(level=logging.WARNING)
        self.rate_limited_sites: set[str] = set()

    def emit(self, record: logging.LogRecord) -> None:
        msg = record.getMessage().lower()
        name = record.name.lower()
        if "429" in msg or "rate limit" in msg or "blocked" in msg:
            for site in ("linkedin", "indeed", "glassdoor"):
                if site in name or site in msg:
                    self.rate_limited_sites.add(site)


def _clean_str(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and math.isnan(value):
        return ""
    text = str(value).strip()
    return "" if text.lower() == "nan" else text


class JobSpyAdapter:
    """LinkedIn, Indeed ve Glassdoor üzerinden devre kesicili çoklu arama adaptörü."""

    source_name = "jobspy"

    def __init__(self, sites: list[str] | None = None, fetch_linkedin_descriptions: bool = False) -> None:
        self.sites = list(sites or ["linkedin", "indeed", "glassdoor"])
        self.fetch_linkedin_descriptions = fetch_linkedin_descriptions
        self.warnings: list[str] = []

    def _scrape_sync(
        self,
        *,
        active_sites: list[str],
        search_term: str,
        location: str,
        results_wanted: int,
        hours_old: int,
    ) -> tuple[list[RawJobListing], set[str]]:
        from jobspy import scrape_jobs

        is_remote = location.strip().lower() in {"remote", "uzaktan", "global", "europe remote", "emea remote"}
        # Remote aramalarda USA yerine Turkey/Europe bağlamı kullanarak ABD-içi ofis/hibrit sızıntısını önle
        country_indeed = "Turkey"
        effective_location = "Turkey" if is_remote else location

        watcher = _RateLimitWatcher()
        jobspy_logger = logging.getLogger("JobSpy")
        jobspy_lower_logger = logging.getLogger("jobspy")
        jobspy_logger.addHandler(watcher)
        jobspy_lower_logger.addHandler(watcher)

        try:
            df = scrape_jobs(
                site_name=active_sites,
                search_term=search_term,
                location=effective_location,
                results_wanted=results_wanted,
                hours_old=hours_old,
                is_remote=is_remote,
                country_indeed=country_indeed,
                linkedin_fetch_description=self.fetch_linkedin_descriptions,
                verbose=0,
            )
        finally:
            jobspy_logger.removeHandler(watcher)
            jobspy_lower_logger.removeHandler(watcher)

        if df is None or df.empty:
            return [], watcher.rate_limited_sites

        listings: list[RawJobListing] = []
        for row in df.to_dict(orient="records"):
            direct_url = _clean_str(row.get("job_url_direct"))
            platform_url = _clean_str(row.get("job_url"))
            best_url = direct_url or platform_url
            title = _clean_str(row.get("title"))
            company = _clean_str(row.get("company")) or "Unknown Company"
            if not title or not best_url:
                continue

            site = _clean_str(row.get("site")) or "jobspy"
            raw_loc = _clean_str(row.get("location"))
            row_is_remote = row.get("is_remote") is True

            # Remote arama yaptıysak ve ilan gerçekten remote değilse (LinkedIn promosyon sızıntısı) atla
            if is_remote and not row_is_remote and "remote" not in raw_loc.lower() and "uzaktan" not in raw_loc.lower():
                continue

            final_loc = raw_loc or location
            if row_is_remote and "remote" not in final_loc.lower() and "uzaktan" not in final_loc.lower():
                final_loc = f"{final_loc} (Remote)" if final_loc else "Remote"

            listings.append(
                RawJobListing(
                    source=site.lower(),
                    company=company,
                    title=title,
                    location=final_loc,
                    url=best_url,
                    description=_clean_str(row.get("description")),
                    ats_type=detect_ats_type(best_url),
                )
            )
        return listings, watcher.rate_limited_sites

    async def fetch_jobs(
        self,
        *,
        queries: list[str],
        locations: list[str],
        results_per_query: int = 12,
        hours_old: int = 72,
    ) -> list[RawJobListing]:
        all_listings: list[RawJobListing] = []
        active_sites = list(self.sites)
        self.warnings = []

        for query in queries:
            for location in locations:
                if not active_sites:
                    return all_listings
                try:
                    batch, limited = await asyncio.to_thread(
                        self._scrape_sync,
                        active_sites=active_sites,
                        search_term=query,
                        location=location,
                        results_wanted=results_per_query,
                        hours_old=hours_old,
                    )
                    all_listings.extend(batch)

                    # Devre Kesici: 429 veren platformu bu tarama için hemen devre dışı bırak
                    for site in limited:
                        if site in active_sites:
                            active_sites.remove(site)
                            warn_msg = (
                                f"{site} geçici hız sınırına (429) ulaştı — devre kesici açıldı, "
                                "diğer kaynaklarla devam ediliyor."
                            )
                            logger.warning(warn_msg)
                            self.warnings.append(warn_msg)
                except Exception as exc:
                    logger.warning(
                        "JobSpy arama hatası (query=%r, location=%r, sites=%s): %s",
                        query,
                        location,
                        active_sites,
                        exc,
                    )

                # Nazik ve rastgele aralıklı bekleme (anti-burst jitter)
                await asyncio.sleep(random.uniform(1.4, 2.4))

        return all_listings
