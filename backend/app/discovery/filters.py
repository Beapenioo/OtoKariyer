"""
Deterministik İlan Ön-Filtreleme ve ATS Algılama Motoru.

FDE Prensibi:
LLM token'ı ve ücretsiz API kotası kıymetlidir.
1. Kıdem filtresi (Senior, Lead, Kıdemli, Müdür, 4+ yıl)
2. Lokasyon & Uzaktan çalışma uygunluğu (İstanbul/Türkiye dışı ofis/hibrit ABD ilanlarını eler)
3. Çalışma izni / güvenlik izni (US citizenship, DoD TS/SCI, no visa sponsorship) elemeleri
LLM'e gitmeden mikrosaniyeler içinde Python kural motoruyla yapılır.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import urlparse

from app.discovery.models import FilterRules, RawJobListing


@dataclass(frozen=True)
class PreFilterResult:
    passed: bool
    reason: str = ""


def _turkish_lower(text: str) -> str:
    """Türkçe büyük İ/I harflerini bozmadan küçük harfe çevirir."""
    return text.replace("İ", "i").replace("I", "ı").lower()


def _ascii_fold(text: str) -> str:
    table = str.maketrans("çğıöşü", "cgiosu")
    return _turkish_lower(text).translate(table)


def detect_ats_type(url: str) -> str:
    """İlan URL'sine bakarak hangi ATS veya iş platformu olduğunu tespit eder."""
    host = urlparse(url.strip()).netloc.lower()
    if "greenhouse.io" in host:
        return "greenhouse"
    if "lever.co" in host:
        return "lever"
    if "ashbyhq.com" in host:
        return "ashby"
    if "myworkdayjobs.com" in host or "workday.com" in host:
        return "workday"
    if "bamboohr.com" in host:
        return "bamboohr"
    if "smartrecruiters.com" in host:
        return "smartrecruiters"
    if "recruitee.com" in host:
        return "recruitee"
    if "workable.com" in host:
        return "workable"
    if "linkedin.com" in host:
        return "linkedin"
    if "indeed.com" in host:
        return "indeed"
    if "glassdoor.com" in host:
        return "glassdoor"
    if "kariyer.net" in host:
        return "kariyernet"
    return "company_site"


_HIGH_EXP_PATTERNS = [
    re.compile(r"\b(?:min(?:imum)?|at\s+least)?\s*(\d{1,2})\s*\+\s*(?:years?|yrs?)\b", re.IGNORECASE),
    re.compile(r"\b(?:min(?:imum)?|at\s+least)\s*(\d{1,2})\s*(?:years?|yrs?)\b", re.IGNORECASE),
    re.compile(r"\b(?:en\s+az|minimum)\s*(\d{1,2})\s*(?:\+\s*)?(?:yıl|yil|sene)\b", re.IGNORECASE),
    re.compile(r"\b(\d{1,2})\s*\+\s*(?:yıl|yil|sene)\b", re.IGNORECASE),
    re.compile(r"\b(\d{1,2})\s*(?:yıl|yil|sene)\s*(?:ve\s+üzeri\s+)?(?:deneyim\w*|tecrübe\w*|tecrube\w*)\b", re.IGNORECASE),
    re.compile(
        r"\b(\d{1,2})\s*[-–]\s*(\d{1,2})\s*(?:years?|yrs?|yıl|yil)\s*(?:of\s+)?(?:experience|deneyim\w*|tecrübe\w*|tecrube\w*)\b",
        re.IGNORECASE,
    ),
]

_REMOTE_MARKERS = ("remote", "uzaktan", "work from home", "anywhere", "worldwide", "distributed")
_GLOBAL_REMOTE_MARKERS = ("worldwide", "anywhere", "global", "emea", "europe", "turkey", "turkiye", "türkiye")
_US_ONLY_LOCATION_PATTERN = re.compile(
    r"(?:,\s*(?:al|ak|az|ar|ca|co|ct|de|dc|fl|ga|hi|id|il|in|ia|ks|ky|la|me|md|ma|mi|mn|ms|mo|mt|ne|nv|nh|nj|nm|ny|nc|nd|oh|ok|or|pa|ri|sc|sd|tn|tx|ut|vt|va|wa|wv|wi|wy)\b"
    r"|\bunited\s+states\b|\busa\b|\bsan\s+francisco\b|\bbay\s+area\b|\bnew\s+york\b|\bhonolulu\b|\bsalt\s+lake\b|\bseattle\b|\baustin\b|\bboston\b|\bchicago\b)",
    re.IGNORECASE,
)


def _extract_min_required_years(text: str) -> int | None:
    if not text:
        return None
    found: list[int] = []
    for pattern in _HIGH_EXP_PATTERNS:
        for match in pattern.finditer(text):
            try:
                years = int(match.group(1))
                if 1 <= years <= 20:
                    found.append(years)
            except (ValueError, IndexError):
                continue
    return min(found) if found else None


def _is_location_eligible(job: RawJobListing, rules: FilterRules) -> PreFilterResult:
    """İstanbul/Türkiye içi veya Türkiye'den başvurulabilir gerçek Remote ilanları geçirir."""
    loc_raw = (job.location or "").strip()
    loc_folded = _ascii_fold(loc_raw)
    title_folded = _ascii_fold(job.title)

    # Kariyer.net ilanları Türkiye yerel pazarıdır; lokasyon boşsa geçer
    if job.source == "kariyernet" and not loc_raw:
        return PreFilterResult(True, "passed")

    # 1. İstanbul / Türkiye içi ofis, hibrit veya uzaktan ilanlar doğrudan geçer
    for region in rules.allowed_onsite_regions:
        reg_folded = _ascii_fold(region)
        if reg_folded and (reg_folded in loc_folded or reg_folded in title_folded):
            return PreFilterResult(True, "passed")

    # 2. Açıkça Remote / Uzaktan mı?
    has_remote_marker = any(m in loc_folded or m in title_folded for m in _REMOTE_MARKERS)
    if has_remote_marker:
        # "Remote - San Francisco, CA" / "USA Remote" gibi ABD-içi kısıtlı remote ilanları ele
        if _US_ONLY_LOCATION_PATTERN.search(loc_raw) and not any(g in loc_folded for g in _GLOBAL_REMOTE_MARKERS):
            return PreFilterResult(False, f"us_restricted_remote:{loc_raw[:60]}")
        return PreFilterResult(True, "passed")

    # 3. Lokasyon belirtilmiş ama ne İstanbul/Türkiye ne de Remote -> yurtdışı ofis/hibrit ilanı!
    if loc_raw:
        return PreFilterResult(False, f"non_target_onsite_location:{loc_raw[:60]}")

    return PreFilterResult(True, "passed")


def evaluate_prefilter(job: RawJobListing, rules: FilterRules) -> PreFilterResult:
    """İlanı LLM çağrısından önce kural tabanlı olarak değerlendirir."""
    if not job.title.strip() or not job.url.strip():
        return PreFilterResult(False, "missing_title_or_url")

    title_norm = _turkish_lower(job.title)
    title_folded = _ascii_fold(job.title)
    company_norm = _ascii_fold(job.company)

    # 1. Kara listedeki şirketler
    for blocked in rules.excluded_companies:
        if blocked.strip() and _ascii_fold(blocked) in company_norm:
            return PreFilterResult(False, f"excluded_company:{blocked}")

    # 2. Başlıkta kıdem / yöneticilik anahtar kelimesi kontrolü
    _TR_SUFFIX_ROOTS = {"müdür", "mudur", "direktör", "direktor", "yönetici", "yonetici", "kıdemli", "kidemli"}

    for kw in rules.excluded_title_keywords:
        kw_clean = kw.strip()
        if not kw_clean:
            continue
        kw_norm = _turkish_lower(kw_clean)
        kw_folded = _ascii_fold(kw_clean)

        suffix_guard = "" if (kw_norm in _TR_SUFFIX_ROOTS or kw_folded in _TR_SUFFIX_ROOTS) else r"(?!\w)"
        pattern_norm = rf"(?<!\w){re.escape(kw_norm)}{suffix_guard}"
        pattern_folded = rf"(?<!\w){re.escape(kw_folded)}{suffix_guard}"
        if re.search(pattern_norm, title_norm) or re.search(pattern_folded, title_folded):
            return PreFilterResult(False, f"excluded_title_keyword:{kw_clean}")

    # 3. Lokasyon ve Remote uygunluk kontrolü
    if rules.enforce_location_eligibility:
        loc_verdict = _is_location_eligible(job, rules)
        if not loc_verdict.passed:
            return loc_verdict

    # 4. Vatandaşlık / Güvenlik İzni / Vize sponsorluk engeli kontrolü
    if job.description:
        desc_lower = job.description.lower()
        for phrase in rules.disqualifying_description_phrases:
            if phrase.strip() and phrase.lower() in desc_lower:
                return PreFilterResult(False, f"work_auth_disqualifier:{phrase}")

    # 5. Açıkça giriş seviyesi üstü deneyim şartı (max_experience_years üstü kesin elenir)
    # Örn: max_experience_years=2 iken 3 yıl / en az 3 yıl / 3+ years kesin elenir.
    hard_cap = rules.max_experience_years + 1
    min_years_title = _extract_min_required_years(job.title)
    if min_years_title is not None and min_years_title >= hard_cap:
        return PreFilterResult(False, f"high_experience_title:{min_years_title}y")

    if job.description:
        min_years_desc = _extract_min_required_years(job.description[:6000])
        if min_years_desc is not None and min_years_desc >= hard_cap:
            return PreFilterResult(False, f"high_experience_desc:{min_years_desc}y")

    return PreFilterResult(True, "passed")
