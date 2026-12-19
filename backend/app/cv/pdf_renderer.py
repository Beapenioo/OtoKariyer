"""Deterministik HTML/CSS -> ATS-Uyumlu PDF CV Üreticisi (Jinja2 + Playwright)."""

from __future__ import annotations

import re
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape
from playwright.async_api import async_playwright

from app.config import get_settings
from app.cv.schemas import ContactInfo, TailoredCV

SECTION_LABELS: dict[str, dict[str, str]] = {
    "en": {
        "summary": "Professional Summary",
        "skills": "Technical Skills",
        "experience": "Experience",
        "projects": "Selected Projects",
        "education": "Education",
        "additional": "Languages & Certifications",
        "languages": "Languages",
        "certifications": "Certifications",
        "tech": "Tech Stack",
    },
    "tr": {
        "summary": "Profesyonel Özet",
        "skills": "Teknik Yetenekler",
        "experience": "Deneyim",
        "projects": "Öne Çıkan Projeler",
        "education": "Eğitim",
        "additional": "Diller ve Sertifikalar",
        "languages": "Yabancı Diller",
        "certifications": "Sertifikalar",
        "tech": "Teknolojiler",
    },
}


def _safe_slug(text: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9_-]+", "_", text.strip()).strip("_")
    return slug[:80] or "cv"


class CVRenderer:
    """Yapısal TailoredCV nesnesini deterministik biçimde HTML ve ATS-uyumlu PDF'e çevirir."""

    def __init__(self, templates_dir: Path | None = None) -> None:
        self.templates_dir = templates_dir or get_settings().templates_dir
        self._env = Environment(
            loader=FileSystemLoader(str(self.templates_dir)),
            autoescape=select_autoescape(["html", "xml"]),
        )

    def render_html(self, *, contact: ContactInfo, cv: TailoredCV, template_name: str = "cv_ats.html") -> str:
        template = self._env.get_template(template_name)
        labels = SECTION_LABELS.get(cv.language, SECTION_LABELS["en"])
        return template.render(contact=contact, cv=cv, labels=labels)

    async def render_pdf(
        self,
        *,
        contact: ContactInfo,
        cv: TailoredCV,
        output_stem: str,
        output_dir: Path | None = None,
        template_name: str = "cv_ats.html",
    ) -> tuple[Path, Path]:
        target_dir = output_dir or get_settings().generated_cvs_dir
        target_dir.mkdir(parents=True, exist_ok=True)

        safe_name = _safe_slug(output_stem)
        html_path = target_dir / f"{safe_name}.html"
        pdf_path = target_dir / f"{safe_name}.pdf"

        html_content = self.render_html(contact=contact, cv=cv, template_name=template_name)
        html_path.write_text(html_content, encoding="utf-8")

        async with async_playwright() as p:
            browser = await p.chromium.launch(headless=True)
            try:
                page = await browser.new_page()
                await page.set_content(html_content, wait_until="load")
                await page.pdf(
                    path=str(pdf_path),
                    format="A4",
                    print_background=True,
                    prefer_css_page_size=True,
                )
            finally:
                await browser.close()

        return pdf_path, html_path
