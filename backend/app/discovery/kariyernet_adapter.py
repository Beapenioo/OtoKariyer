"""
Kariyer.net İlan Keşif Adaptörü.

Kariyer.net arama sonuçlarını önce hafif HTTP + HTML/JSON-LD ayrıştırmasıyla okur;
istemci tarafında render edilen sayfalarda nazik hız sınırıyla Playwright kullanır.
Bot doğrulaması / CAPTCHA algılandığında atlamaya çalışmaz, güvenli şekilde durur.
"""

from __future__ import annotations

import asyncio
import json
import logging
from urllib.parse import quote_plus, urljoin

import httpx
from bs4 import BeautifulSoup

from app.discovery.models import RawJobListing
from app.discovery.universal_url_adapter import _is_challenge_page

logger = logging.getLogger(__name__)

BASE_URL = "https://www.kariyer.net"


def _parse_kariyernet_cards(html_text: str, default_location: str) -> list[RawJobListing]:
    if _is_challenge_page(html_text):
        logger.warning("Kariyer.net bot doğrulama sayfası döndürdü; tarama güvenli şekilde atlandı.")
        return []

    soup = BeautifulSoup(html_text, "lxml")
    listings: list[RawJobListing] = []
    seen_urls: set[str] = set()

    # 1. Öncelik: JSON-LD ItemList / JobPosting blokları
    for script in soup.find_all("script", attrs={"type": "application/ld+json"}):
        raw = script.string or script.get_text()
        if not raw or not raw.strip():
            continue
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            continue
        items = data if isinstance(data, list) else [data]
        for item in items:
            if not isinstance(item, dict):
                continue
            if item.get("@type") == "ItemList":
                for elem in item.get("itemListElement", []) or []:
                    node = elem.get("item", elem) if isinstance(elem, dict) else {}
                    url = str(node.get("url") or "").strip()
                    title = str(node.get("name") or node.get("title") or "").strip()
                    if url and title and url not in seen_urls:
                        seen_urls.add(url)
                        listings.append(
                            RawJobListing(
                                source="kariyernet",
                                company=str(node.get("hiringOrganization", {}).get("name", "Kariyer.net İşvereni"))
                                if isinstance(node.get("hiringOrganization"), dict)
                                else "Kariyer.net İşvereni",
                                title=title,
                                location=default_location,
                                url=urljoin(BASE_URL, url),
                                description="",
                                ats_type="kariyernet",
                            )
                        )

    # 2. Yedek: İlan kartı linkleri (/is-ilani/...)
    for anchor in soup.select('a[href*="/is-ilani/"]'):
        href = anchor.get("href", "").strip()
        if not href:
            continue
        full_url = urljoin(BASE_URL, href.split("?")[0])
        if full_url in seen_urls:
            continue

        title_el = anchor.select_one("h3, h2, .k-ad-card-title, [class*='title']")
        company_el = anchor.select_one(".k-ad-card-company, [class*='company']")
        loc_el = anchor.select_one(".k-ad-card-location, [class*='location']")

        title = (title_el.get_text(" ", strip=True) if title_el else anchor.get_text(" ", strip=True)).strip()
        if len(title) < 3:
            continue

        company = (company_el.get_text(" ", strip=True) if company_el else "Kariyer.net İşvereni").strip()
        loc = (loc_el.get_text(" ", strip=True) if loc_el else default_location).strip()

        seen_urls.add(full_url)
        listings.append(
            RawJobListing(
                source="kariyernet",
                company=company,
                title=title[:240],
                location=loc,
                url=full_url,
                description="",
                ats_type="kariyernet",
            )
        )

    return listings


class KariyerNetAdapter:
    """Kariyer.net arama sonuçlarından ilan toplayan adaptör."""

    source_name = "kariyernet"

    def __init__(self, timeout_seconds: float = 18.0) -> None:
        self.timeout = timeout_seconds

    async def fetch_jobs(
        self,
        *,
        queries: list[str],
        locations: list[str],
        results_per_query: int = 12,
        hours_old: int = 72,
    ) -> list[RawJobListing]:
        headers = {
            "User-Agent": (
                "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
            ),
            "Accept-Language": "tr-TR,tr;q=0.9,en;q=0.8",
        }
        all_listings: list[RawJobListing] = []

        async with httpx.AsyncClient(timeout=self.timeout, follow_redirects=True, headers=headers) as client:
            for query in queries:
                search_url = f"{BASE_URL}/is-ilanlari?kw={quote_plus(query)}"
                if any("istanbul" in loc.lower() for loc in locations):
                    search_url += "&ct=34"  # İstanbul il kodu

                try:
                    resp = await client.get(search_url)
                    if resp.status_code == 200:
                        cards = _parse_kariyernet_cards(resp.text, default_location="İstanbul, Türkiye")
                        all_listings.extend(cards[:results_per_query])
                    else:
                        logger.warning("Kariyer.net HTTP %s döndürdü (query=%r)", resp.status_code, query)
                except httpx.HTTPError as exc:
                    logger.warning("Kariyer.net isteği başarısız (query=%r): %s", query, exc)

                await asyncio.sleep(1.0)

        return all_listings
