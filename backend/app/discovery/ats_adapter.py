"""
Şirket Kariyer Sayfaları (ATS) Açık JSON API Adaptörü.

Desteklenen ATS Sistemleri (Scraping gerektirmez, doğrudan resmi açık JSON API):
- Greenhouse: https://boards-api.greenhouse.io/v1/boards/{token}/jobs?content=true
- Lever:      https://api.lever.co/v0/postings/{token}?mode=json
- Ashby:      https://api.ashbyhq.com/posting-api/job-board/{token}
"""

from __future__ import annotations

import html
import logging

import httpx
from bs4 import BeautifulSoup

from app.discovery.models import ATSBoardTarget, RawJobListing

logger = logging.getLogger(__name__)


def _html_to_text(raw_html: str) -> str:
    if not raw_html:
        return ""
    unescaped = html.unescape(raw_html)
    soup = BeautifulSoup(unescaped, "lxml")
    return "\n".join(line.strip() for line in soup.get_text("\n").splitlines() if line.strip())


class ATSBoardAdapter:
    """Greenhouse, Lever ve Ashby kariyer panolarından doğrudan yapısal ilan çeker."""

    def __init__(self, timeout_seconds: float = 20.0) -> None:
        self.timeout = timeout_seconds

    async def fetch_board(self, target: ATSBoardTarget) -> list[RawJobListing]:
        if target.ats_type == "greenhouse":
            return await self._fetch_greenhouse(target)
        if target.ats_type == "lever":
            return await self._fetch_lever(target)
        if target.ats_type == "ashby":
            return await self._fetch_ashby(target)
        raise ValueError(f"Desteklenmeyen ATS türü: {target.ats_type}")

    async def _fetch_greenhouse(self, target: ATSBoardTarget) -> list[RawJobListing]:
        url = f"https://boards-api.greenhouse.io/v1/boards/{target.board_token}/jobs"
        async with httpx.AsyncClient(timeout=self.timeout, follow_redirects=True) as client:
            resp = await client.get(url, params={"content": "true"})
            resp.raise_for_status()
            data = resp.json()

        listings: list[RawJobListing] = []
        for item in data.get("jobs", []):
            loc = (item.get("location") or {}).get("name", "")
            listings.append(
                RawJobListing(
                    source="greenhouse",
                    company=target.company,
                    title=item.get("title", "").strip(),
                    location=loc.strip(),
                    url=item.get("absolute_url", "").strip(),
                    description=_html_to_text(item.get("content", "")),
                    ats_type="greenhouse",
                )
            )
        return listings

    async def _fetch_lever(self, target: ATSBoardTarget) -> list[RawJobListing]:
        url = f"https://api.lever.co/v0/postings/{target.board_token}"
        async with httpx.AsyncClient(timeout=self.timeout, follow_redirects=True) as client:
            resp = await client.get(url, params={"mode": "json"})
            resp.raise_for_status()
            data = resp.json()

        listings: list[RawJobListing] = []
        for item in data if isinstance(data, list) else []:
            categories = item.get("categories") or {}
            loc = categories.get("location", "") or ""
            parts = [item.get("descriptionPlain", "")]
            for lst in item.get("lists", []) or []:
                header = lst.get("text", "")
                body = _html_to_text(lst.get("content", ""))
                if header or body:
                    parts.append(f"{header}\n{body}".strip())
            if item.get("additionalPlain"):
                parts.append(item["additionalPlain"])

            listings.append(
                RawJobListing(
                    source="lever",
                    company=target.company,
                    title=item.get("text", "").strip(),
                    location=loc.strip(),
                    url=item.get("hostedUrl", "").strip(),
                    description="\n\n".join(p for p in parts if p),
                    ats_type="lever",
                )
            )
        return listings

    async def _fetch_ashby(self, target: ATSBoardTarget) -> list[RawJobListing]:
        url = f"https://api.ashbyhq.com/posting-api/job-board/{target.board_token}"
        async with httpx.AsyncClient(timeout=self.timeout, follow_redirects=True) as client:
            resp = await client.get(url)
            resp.raise_for_status()
            data = resp.json()

        listings: list[RawJobListing] = []
        for item in data.get("jobs", []):
            desc = item.get("descriptionPlain") or _html_to_text(item.get("descriptionHtml", ""))
            listings.append(
                RawJobListing(
                    source="ashby",
                    company=target.company,
                    title=item.get("title", "").strip(),
                    location=(item.get("location") or "").strip(),
                    url=(item.get("jobUrl") or item.get("applyUrl") or "").strip(),
                    description=desc,
                    ats_type="ashby",
                )
            )
        return listings
