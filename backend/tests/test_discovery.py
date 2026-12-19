"""Faz 3 İlan Keşif Motoru, Ön-Filtre, ATS/URL ve Tekilleştirme testleri."""

from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy.orm import sessionmaker

from app.db.models import Base
from app.db.session import build_engine
from app.discovery.filters import detect_ats_type, evaluate_prefilter
from app.discovery.kariyernet_adapter import _parse_kariyernet_cards
from app.discovery.models import FilterRules, RawJobListing
from app.discovery.service import DiscoveryService
from app.discovery.universal_url_adapter import BotProtectionError, _parse_html_to_listing


@pytest.mark.parametrize(
    "title,should_pass",
    [
        ("Forward Deployed Engineer", True),
        ("Junior Software Engineer (Python / C#)", True),
        ("Yeni Mezun Bilgisayar Mühendisi", True),
        ("Junior SOC Analyst", True),
        ("Bilgi Güvenliği Uzman Yardımcısı", True),
        ("Solutions Engineer (0-2 Years)", True),
        ("Senior Backend Developer", False),
        ("Sr. Python Developer", False),
        ("Lead Solutions Engineer", False),
        ("Principal Software Engineer", False),
        ("Staff Engineer", False),
        ("Engineering Manager", False),
        ("Kıdemli Yazılım Mühendisi", False),
        ("KIDEMLİ SİBER GÜVENLİK UZMANI", False),
        ("Bilgi İşlem Müdürü", False),
        ("IT Takım Lideri", False),
    ],
)
def test_prefilter_title_seniority_rules(title: str, should_pass: bool):
    rules = FilterRules()
    job = RawJobListing(
        source="linkedin",
        company="TestCo",
        title=title,
        location="Istanbul, Turkey",
        url="https://example.com/jobs/1",
        description="Great entry-level role with Python and .NET.",
    )
    verdict = evaluate_prefilter(job, rules)
    assert verdict.passed is should_pass, f"title={title!r}, verdict={verdict}"


def test_prefilter_rejects_explicit_high_years_experience():
    rules = FilterRules(max_experience_years=2)
    senior_desc_job = RawJobListing(
        source="indeed",
        company="BigBank",
        title="Backend Developer",
        location="Istanbul",
        url="https://example.com/jobs/2",
        description="Aranan nitelikler: En az 3 yıl C# .NET deneyimi zorunludur.",
    )
    three_year_tr = RawJobListing(
        source="kariyernet",
        company="TechCo",
        title="Yazılım Geliştirme Uzmanı",
        location="İstanbul",
        url="https://example.com/jobs/2b",
        description="Alanında 3 yıl deneyimli yazılım geliştirici arıyoruz.",
    )
    junior_desc_job = RawJobListing(
        source="indeed",
        company="StartupCo",
        title="Backend Developer",
        location="Istanbul",
        url="https://example.com/jobs/3",
        description="0-2 years of experience in Python or C#. New grads welcome!",
    )
    assert evaluate_prefilter(senior_desc_job, rules).passed is False
    assert evaluate_prefilter(three_year_tr, rules).passed is False
    assert evaluate_prefilter(junior_desc_job, rules).passed is True


def test_prefilter_rejects_non_turkey_onsite_and_us_citizenship_jobs():
    rules = FilterRules()
    sf_hybrid = RawJobListing(
        source="linkedin",
        company="FlairX",
        title="FDE (Forward-Deployed Engineer)",
        location="San Francisco Bay Area",
        url="https://linkedin.com/jobs/view/1",
        description="Work with customers in SF.",
    )
    honolulu_clearance = RawJobListing(
        source="linkedin",
        company="ConductorAI",
        title="Forward Deployed Software Engineer",
        location="Honolulu, HI, USA",
        url="https://linkedin.com/jobs/view/2",
        description="Active DoD TS/SCI clearance required. US citizenship required.",
    )
    istanbul_job = RawJobListing(
        source="linkedin",
        company="QNB Türkiye",
        title="Junior AI Engineer",
        location="Istanbul, Türkiye",
        url="https://linkedin.com/jobs/view/3",
        description="Python and LLM role in Istanbul.",
    )
    global_remote = RawJobListing(
        source="greenhouse",
        company="GlobalAI",
        title="Forward Deployed Engineer",
        location="Remote (EMEA / Worldwide)",
        url="https://boards.greenhouse.io/globalai/jobs/4",
        description="Fully remote across EMEA.",
    )
    us_remote_only = RawJobListing(
        source="indeed",
        company="USOnlyCo",
        title="Junior Backend Developer",
        location="Remote, United States",
        url="https://indeed.com/viewjob?jk=5",
        description="Must reside in the US.",
    )

    assert evaluate_prefilter(sf_hybrid, rules).passed is False
    assert evaluate_prefilter(honolulu_clearance, rules).passed is False
    assert evaluate_prefilter(us_remote_only, rules).passed is False
    assert evaluate_prefilter(istanbul_job, rules).passed is True
    assert evaluate_prefilter(global_remote, rules).passed is True


def test_detect_ats_type():
    assert detect_ats_type("https://boards.greenhouse.io/stripe/jobs/123") == "greenhouse"
    assert detect_ats_type("https://jobs.lever.co/acme/abc") == "lever"
    assert detect_ats_type("https://jobs.ashbyhq.com/linear/xyz") == "ashby"
    assert detect_ats_type("https://company.wd3.myworkdayjobs.com/en-US/Careers/job/1") == "workday"
    assert detect_ats_type("https://www.kariyer.net/is-ilani/test-123") == "kariyernet"
    assert detect_ats_type("https://careers.mycustomcompany.com/jobs/42") == "company_site"


def test_universal_url_jsonld_extraction():
    sample_html = """
    <html><head>
      <script type="application/ld+json">
      {
        "@context": "https://schema.org/",
        "@type": "JobPosting",
        "title": "Forward Deployed Software Engineer",
        "hiringOrganization": {"@type": "Organization", "name": "Acme Robotics"},
        "jobLocation": {"@type": "Place", "address": {"addressLocality": "Istanbul", "addressCountry": "TR"}},
        "description": "<p>Build Python and C# integrations for enterprise robotics clients. 0-2 years experience.</p>"
      }
      </script>
    </head><body><h1>Ignored</h1></body></html>
    """
    listing = _parse_html_to_listing("https://careers.acmerobotics.com/jobs/fde-1", sample_html)
    assert listing.company == "Acme Robotics"
    assert listing.title == "Forward Deployed Software Engineer"
    assert listing.location == "Istanbul, TR"
    assert listing.ats_type == "company_site"
    assert "enterprise robotics clients" in listing.description


def test_universal_url_raises_on_bot_challenge():
    cf_html = "<html><head><title>Just a moment...</title></head><body>Verify you are human</body></html>"
    with pytest.raises(BotProtectionError):
        _parse_html_to_listing("https://protected.example.com/job/1", cf_html)


def test_kariyernet_html_card_parser():
    sample_html = """
    <html><body>
      <a href="/is-ilani/ornek-sirket-yeni-mezun-yazilim-muhendisi-123456?ref=abc">
        <h3 class="k-ad-card-title">Yeni Mezun Yazılım Mühendisi</h3>
        <div class="k-ad-card-company">Örnek Teknoloji A.Ş.</div>
        <div class="k-ad-card-location">İstanbul(Avr.)</div>
      </a>
    </body></html>
    """
    cards = _parse_kariyernet_cards(sample_html, default_location="İstanbul")
    assert len(cards) == 1
    assert cards[0].source == "kariyernet"
    assert cards[0].title == "Yeni Mezun Yazılım Mühendisi"
    assert cards[0].company == "Örnek Teknoloji A.Ş."
    assert cards[0].url == "https://www.kariyer.net/is-ilani/ornek-sirket-yeni-mezun-yazilim-muhendisi-123456"


def test_discovery_service_filters_and_deduplicates(tmp_path: Path):
    engine = build_engine(f"sqlite:///{tmp_path / 'disc.db'}")
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine)

    listings = [
        RawJobListing(
            source="linkedin",
            company="AlphaTech",
            title="Junior Python Developer",
            location="Istanbul",
            url="https://linkedin.com/jobs/view/111?utm_source=abc",
            description="Great role for new grads.",
        ),
        RawJobListing(
            source="linkedin",
            company="AlphaTech",
            title="Junior Python Developer",
            location="Istanbul",
            url="https://linkedin.com/jobs/view/111",  # Aynı ilan (duplicate)
            description="Great role for new grads.",
        ),
        RawJobListing(
            source="kariyernet",
            company="MegaCorp",
            title="Kıdemli Backend Developer",  # Senior -> filtrelenmeli
            location="İstanbul",
            url="https://www.kariyer.net/is-ilani/222",
            description="5+ yıl deneyim.",
        ),
        RawJobListing(
            source="greenhouse",
            company="CloudAI",
            title="Forward Deployed Engineer",
            location="Remote",
            url="https://boards.greenhouse.io/cloudai/jobs/333",
            description="Entry level FDE role.",
        ),
    ]

    service = DiscoveryService()
    with Session() as db:
        stats = service.ingest_listings(db, listings, FilterRules())
        assert stats.fetched == 4
        assert stats.filtered_out == 1
        assert stats.duplicates == 1
        assert stats.inserted == 2
        assert len(stats.inserted_job_ids) == 2

        # İkinci kez aynı liste gelirse hepsi duplicate sayılmalı
        stats2 = service.ingest_listings(db, listings, FilterRules())
        assert stats2.inserted == 0
        assert stats2.duplicates == 3
