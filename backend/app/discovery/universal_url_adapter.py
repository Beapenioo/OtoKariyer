"""
Evrensel Şirket İlan URL Adaptörü.

Herhangi bir şirket web sitesi veya iş ilanı linkini alır:
1. Önce hızlı HTTP GET + schema.org JSON-LD (`JobPosting`) ayrıştırması dener.
2. JSON-LD yoksa temiz HTML içerik çıkarımı yapar; JS ile yüklenen bir SPA ise
   Playwright headless Chromium ile görünür metni okur.
3. CAPTCHA / anti-bot duvarı algılarsa atlamaya çalışmaz, açık hata döndürür.
"""

from __future__ import annotations

import json
import logging
from urllib.parse import urlparse

import httpx
from bs4 import BeautifulSoup
from playwright.async_api import async_playwright

from app.discovery.filters import detect_ats_type
from app.discovery.models import RawJobListing

logger = logging.getLogger(__name__)

_BOT_CHALLENGE_MARKERS = (
    "verify you are human",
    "attention required! | cloudflare",
    "cf-challenge",
    "g-recaptcha",
    "hcaptcha",
    "just a moment...",
)


class BotProtectionError(RuntimeError):
    """Hedef sayfa CAPTCHA veya bot doğrulaması arkasında olduğunda fırlatılır."""


def _is_challenge_page(html_text: str) -> bool:
    lowered = html_text[:6000].lower()
    return any(marker in lowered for marker in _BOT_CHALLENGE_MARKERS)


def _extract_jsonld_job(soup: BeautifulSoup) -> dict | None:
    """Sayfadaki schema.org/JobPosting JSON-LD bloğunu arar (en temiz yapısal kaynak)."""
    for script in soup.find_all("script", attrs={"type": "application/ld+json"}):
        raw = script.string or script.get_text()
        if not raw or not raw.strip():
            continue
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError:
            continue

        candidates = payload if isinstance(payload, list) else [payload]
        expanded: list[dict] = []
        for item in candidates:
            if isinstance(item, dict):
                if "@graph" in item and isinstance(item["@graph"], list):
                    expanded.extend(g for g in item["@graph"] if isinstance(g, dict))
                else:
                    expanded.append(item)

        for node in expanded:
            node_type = node.get("@type", "")
            types = node_type if isinstance(node_type, list) else [node_type]
            if any(str(t).lower() == "jobposting" for t in types):
                return node
    return None


def _clean_html_fragment(raw_html: str) -> str:
    soup = BeautifulSoup(raw_html, "lxml")
    for tag in soup(["script", "style", "noscript", "svg", "nav", "footer"]):
        tag.decompose()
    lines = [line.strip() for line in soup.get_text("\n").splitlines() if line.strip()]
    return "\n".join(lines)


def _parse_html_to_listing(url: str, html_text: str) -> RawJobListing:
    if _is_challenge_page(html_text):
        raise BotProtectionError(
            "Hedef sayfa CAPTCHA veya bot doğrulaması gösteriyor. "
            "Bu ilanı manuel metin olarak /api/jobs/manual üzerinden ekleyebilirsiniz."
        )

    soup = BeautifulSoup(html_text, "lxml")
    ats_type = detect_ats_type(url)
    host = urlparse(url).netloc.replace("www.", "")
    fallback_company = host.split(".")[0].capitalize() if host else "Unknown Company"

    # 1. Öncelik: Yapısal JSON-LD JobPosting
    job_ld = _extract_jsonld_job(soup)
    if job_ld:
        title = str(job_ld.get("title") or "").strip()
        org = job_ld.get("hiringOrganization")
        company = (
            org.get("name", "").strip()
            if isinstance(org, dict)
            else str(org or "").strip()
        ) or fallback_company

        location = ""
        job_loc = job_ld.get("jobLocation")
        if isinstance(job_loc, list) and job_loc:
            job_loc = job_loc[0]
        if isinstance(job_loc, dict):
            addr = job_loc.get("address")
            if isinstance(addr, dict):
                parts = [addr.get("addressLocality", ""), addr.get("addressCountry", "")]
                location = ", ".join(p for p in parts if p)
            elif isinstance(addr, str):
                location = addr
        if not location and str(job_ld.get("jobLocationType", "")).upper() == "TELECOMMUTE":
            location = "Remote"

        desc_raw = str(job_ld.get("description") or "")
        description = _clean_html_fragment(desc_raw) if "<" in desc_raw else desc_raw.strip()

        if title and len(description) >= 60:
            return RawJobListing(
                source="url",
                company=company,
                title=title,
                location=location,
                url=url,
                description=description,
                ats_type=ats_type,
            )

    # 2. Yedek: HTML başlık + ana gövde metni
    h1 = soup.find("h1")
    title = (
        h1.get_text(" ", strip=True)
        if h1
        else (soup.title.get_text(" ", strip=True) if soup.title else "Untitled Position")
    )

    main_container = soup.find("main") or soup.find("article") or soup.body or soup
    description = _clean_html_fragment(str(main_container))

    return RawJobListing(
        source="url",
        company=fallback_company,
        title=title[:240],
        location="",
        url=url,
        description=description[:15000],
        ats_type=ats_type,
    )


class UniversalURLAdapter:
    """Herhangi bir şirket kariyer sayfasından ilan bilgisini çeker."""

    def __init__(self, timeout_seconds: float = 20.0) -> None:
        self.timeout = timeout_seconds

    async def fetch_from_url(self, url: str, allow_browser_fallback: bool = True) -> RawJobListing:
        headers = {
            "User-Agent": (
                "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
            ),
            "Accept-Language": "tr-TR,tr;q=0.9,en-US;q=0.8,en;q=0.7",
        }
        html_text = ""
        try:
            async with httpx.AsyncClient(timeout=self.timeout, follow_redirects=True, headers=headers) as client:
                resp = await client.get(url)
                if resp.status_code < 400:
                    html_text = resp.text
        except httpx.HTTPError as exc:
            logger.warning("HTTP GET başarısız (%s): %s", url, exc)

        if html_text:
            listing = _parse_html_to_listing(url, html_text)
            if len(listing.description) >= 150:
                return listing

        if not allow_browser_fallback:
            if html_text:
                return _parse_html_to_listing(url, html_text)
            raise RuntimeError(f"URL içeriği okunamadı: {url}")

        # JS-rendered SPA sayfalar için Playwright ile tek seferlik temiz okuma
        async with async_playwright() as p:
            browser = await p.chromium.launch(headless=True)
            try:
                page = await browser.new_page()
                await page.goto(url, wait_until="domcontentloaded", timeout=int(self.timeout * 1000))
                await page.wait_for_timeout(1500)
                rendered_html = await page.content()
            finally:
                await browser.close()

        return _parse_html_to_listing(url, rendered_html)
