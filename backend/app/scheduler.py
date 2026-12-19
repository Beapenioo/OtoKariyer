"""Periyodik İlan Tarama Zamanlayıcısı (APScheduler)."""

from __future__ import annotations

import logging

from apscheduler.schedulers.asyncio import AsyncIOScheduler

from app.config import get_settings
from app.db.session import SessionLocal
from app.discovery.models import load_search_config
from app.discovery.service import DiscoveryService

logger = logging.getLogger(__name__)

_scheduler: AsyncIOScheduler | None = None


async def _scheduled_discovery_job() -> None:
    settings = get_settings()
    if not settings.search_profiles_path.exists():
        logger.info("search_profiles.json bulunamadı, zamanlanmış tarama atlandı.")
        return

    config = load_search_config(settings.search_profiles_path)
    service = DiscoveryService()
    db = SessionLocal()
    try:
        stats = await service.run_discovery(db, config)
        logger.info(
            "Zamanlanmış tarama tamamlandı: fetched=%s filtered=%s duplicates=%s inserted=%s",
            stats.fetched,
            stats.filtered_out,
            stats.duplicates,
            stats.inserted,
        )
    finally:
        db.close()


def start_scheduler() -> AsyncIOScheduler | None:
    global _scheduler
    settings = get_settings()
    if not settings.enable_scheduler:
        return None
    if _scheduler is not None and _scheduler.running:
        return _scheduler

    interval_hours = 6
    if settings.search_profiles_path.exists():
        interval_hours = max(1, load_search_config(settings.search_profiles_path).schedule_interval_hours)

    _scheduler = AsyncIOScheduler()
    _scheduler.add_job(
        _scheduled_discovery_job,
        trigger="interval",
        hours=interval_hours,
        id="otokariyer_periodic_discovery",
        replace_existing=True,
    )
    _scheduler.start()
    logger.info("APScheduler başlatıldı (her %s saatte bir ilan taraması).", interval_hours)
    return _scheduler


def stop_scheduler() -> None:
    global _scheduler
    if _scheduler is not None and _scheduler.running:
        _scheduler.shutdown(wait=False)
        _scheduler = None
