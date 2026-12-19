"""Faz 5 HITL Tarayıcı Başvuru Ajanı uçtan uca testleri (gerçek Playwright + PDF yükleme)."""

from __future__ import annotations

from pathlib import Path

from app.agent.browser_agent import HITLBrowserAgent
from app.agent.schemas import FormFillInstruction, FormFillPlan
from app.config import BACKEND_DIR
from app.cv.services import load_master_profile
from app.llm.router import LLMRouter, TaskTier


class _StaticFormLLM:
    name = "gemini"

    def __init__(self, plan: FormFillPlan) -> None:
        self._plan = plan

    def model_for(self, tier: TaskTier) -> str:
        return "gemini-test"

    async def complete_json(self, *, system_prompt: str, user_prompt: str, tier: TaskTier, temperature: float = 0.2) -> str:
        return self._plan.model_dump_json()


async def test_hitl_agent_fills_ats_form_uploads_pdf_and_never_submits(tmp_path: Path):
    form_html = tmp_path / "mock_ats_form.html"
    form_html.write_text(
        """
        <!doctype html>
        <html lang="en">
        <body>
          <h1>Apply — Forward Deployed Engineer</h1>
          <form onsubmit="event.preventDefault(); window.__submitted = true;">
            <label for="first_name">First Name *</label>
            <input id="first_name" name="first_name" type="text" required />

            <label for="last_name">Last Name *</label>
            <input id="last_name" name="last_name" type="text" required />

            <label for="email">Email *</label>
            <input id="email" name="email" type="email" required />

            <label for="linkedin">LinkedIn Profile</label>
            <input id="linkedin" name="linkedin" type="url" />

            <label for="work_auth">Are you authorized to work in Turkey?</label>
            <select id="work_auth" name="work_auth">
              <option value="">Please select</option>
              <option value="yes">Yes, authorized</option>
              <option value="no">No</option>
            </select>

            <label for="resume">Resume / CV (PDF) *</label>
            <input id="resume" name="resume" type="file" accept=".pdf" required />

            <label for="cover">Cover Letter</label>
            <textarea id="cover" name="cover"></textarea>

            <label for="salary">Expected Salary (Optional)</label>
            <input id="salary" name="salary" type="text" />

            <button id="submit-btn" type="submit">Submit Application</button>
          </form>
          <script>window.__submitted = false;</script>
        </body>
        </html>
        """,
        encoding="utf-8",
    )

    sample_pdf = tmp_path / "candidate_tailored.pdf"
    sample_pdf.write_bytes(b"%PDF-1.4\n%Mock ATS PDF\n%%EOF\n")

    plan = FormFillPlan(
        instructions=[
            FormFillInstruction(field_id="ok_0", action="fill", value="Ada"),
            FormFillInstruction(field_id="ok_1", action="fill", value="Lovelace"),
            FormFillInstruction(field_id="ok_2", action="fill", value="ada.lovelace@example.com"),
            FormFillInstruction(field_id="ok_3", action="fill", value="https://linkedin.com/in/ada-lovelace"),
            FormFillInstruction(field_id="ok_4", action="select", value="Yes, authorized"),
            FormFillInstruction(field_id="ok_5", action="upload_cv", value=""),
            FormFillInstruction(field_id="ok_6", action="fill", value="Excited to apply for the FDE role."),
            FormFillInstruction(field_id="ok_7", action="skip", value="", reason="Maaş beklentisi kullanıcıya bırakıldı"),
        ],
        needs_user_attention=["Beklenen maaş (Expected Salary) alanını göndermeden önce kontrol et."],
    )

    profile = load_master_profile(BACKEND_DIR / "data" / "master_profile.example.json")
    agent = HITLBrowserAgent(profile_dir=tmp_path / "browser_profile", headless=True)

    try:
        res = await agent.fill_application_form(
            job_id=99,
            job_url=form_html.as_uri(),
            company="MockATS Corp",
            title="Forward Deployed Engineer",
            profile=profile,
            router=LLMRouter(providers=[_StaticFormLLM(plan)]),
            pdf_path=sample_pdf,
            cover_letter="Excited to apply for the FDE role.",
        )

        assert res.status == "AWAITING_SUBMIT"
        assert res.fields_detected == 8
        assert res.fields_filled == 7
        assert res.cv_uploaded is True
        assert len(res.needs_user_attention) == 1

        # Gerçek DOM değerlerini ve Submit butonuna ASLA basılmadığını doğrula
        page = agent._active_page
        assert page is not None
        dom_state = await page.evaluate(
            """() => ({
                first: document.getElementById('first_name').value,
                last: document.getElementById('last_name').value,
                email: document.getElementById('email').value,
                linkedin: document.getElementById('linkedin').value,
                workAuth: document.getElementById('work_auth').value,
                resumeName: document.getElementById('resume').files[0]?.name || '',
                cover: document.getElementById('cover').value,
                salary: document.getElementById('salary').value,
                submitted: window.__submitted
            })"""
        )

        assert dom_state["first"] == "Ada"
        assert dom_state["last"] == "Lovelace"
        assert dom_state["email"] == "ada.lovelace@example.com"
        assert dom_state["linkedin"] == "https://linkedin.com/in/ada-lovelace"
        assert dom_state["workAuth"] == "yes"
        assert dom_state["resumeName"] == "candidate_tailored.pdf"
        assert dom_state["cover"] == "Excited to apply for the FDE role."
        assert dom_state["salary"] == ""
        assert dom_state["submitted"] is False
    finally:
        await agent.close()


async def test_hitl_agent_pauses_on_login_or_captcha_gate(tmp_path: Path):
    login_html = tmp_path / "login_gate.html"
    login_html.write_text(
        """
        <!doctype html>
        <html><body>
          <h1>Sign in to continue</h1>
          <form>
            <input type="email" name="email" />
            <input type="password" name="password" />
            <button type="submit">Sign In</button>
          </form>
        </body></html>
        """,
        encoding="utf-8",
    )

    profile = load_master_profile(BACKEND_DIR / "data" / "master_profile.example.json")
    agent = HITLBrowserAgent(profile_dir=tmp_path / "browser_profile_login", headless=True)

    try:
        res = await agent.fill_application_form(
            job_id=100,
            job_url=login_html.as_uri(),
            company="LockedSite",
            title="Software Engineer",
            profile=profile,
            router=LLMRouter(providers=[]),
        )
        assert res.status == "NEEDS_LOGIN_OR_CAPTCHA"
        assert res.fields_filled == 0
    finally:
        await agent.close()


async def test_hitl_agent_handles_kariyernet_multistep_wizard(tmp_path: Path):
    wizard_html = tmp_path / "kariyernet_wizard.html"
    wizard_html.write_text(
        """
        <!doctype html>
        <html lang="tr">
        <body>
          <h1>İlana Başvur</h1>
          <!-- Kapalı Adım 1 içinde gizli bir 'Devam Et' butonu (gerçek Kariyer.net akordeon davranışı!) -->
          <div id="step1" style="display:none;">
            <h2>Özgeçmiş (1/3)</h2>
            <button id="hidden-step1-next" type="button">Devam Et</button>
          </div>
          <div id="step2">
            <h2>Ön Yazı (2/3)</h2>
            <button id="add-cover" type="button" onclick="document.getElementById('cover-box').style.display='block'; this.style.display='none';">
              + Ön Yazı Ekle
            </button>
            <div id="cover-box" style="display:none;">
              <label for="cover_text">Ön Yazı</label>
              <textarea id="cover_text" name="cover_text"></textarea>
            </div>
            <button id="next-btn" type="button" onclick="document.getElementById('step2').style.display='none'; document.getElementById('step3').style.display='block';">
              Devam Et
            </button>
          </div>
          <div id="step3" style="display:none;">
            <h2>Şirket Soruları (3/3)</h2>
            <label for="salary_q">Aylık net maaş beklentiniz?</label>
            <input id="salary_q" name="salary_q" type="text" />
            <button id="final-submit" type="button" onclick="window.__submitted = true;">Başvuruyu Tamamla</button>
          </div>
          <script>window.__submitted = false;</script>
        </body>
        </html>
        """,
        encoding="utf-8",
    )

    class _SequenceLLM:
        name = "gemini"

        def __init__(self, plans: list[FormFillPlan]) -> None:
            self._plans = list(plans)

        def model_for(self, tier: TaskTier) -> str:
            return "gemini-test"

        async def complete_json(self, **kwargs) -> str:
            return self._plans.pop(0).model_dump_json()

    plans = [
        FormFillPlan(
            instructions=[FormFillInstruction(field_id="ok_0", action="fill", value="Merhaba, teknik destek pozisyonu için başvuruyorum.")]
        ),
        FormFillPlan(
            instructions=[FormFillInstruction(field_id="ok_0", action="fill", value="40.000 TL")]
        ),
    ]

    profile = load_master_profile(BACKEND_DIR / "data" / "master_profile.example.json")
    agent = HITLBrowserAgent(profile_dir=tmp_path / "browser_profile_wizard", headless=True)

    try:
        res = await agent.fill_application_form(
            job_id=204,
            job_url=wizard_html.as_uri(),
            company="Örnek Firma",
            title="Teknik Destek Mühendisi",
            profile=profile,
            router=LLMRouter(providers=[_SequenceLLM(plans)]),
            cover_letter="Merhaba, teknik destek pozisyonu için başvuruyorum.",
        )

        assert res.status == "AWAITING_SUBMIT"
        assert res.fields_filled == 2
        page = agent._active_page
        assert page is not None
        state = await page.evaluate(
            """() => ({
                cover: document.getElementById('cover_text').value,
                salary: document.getElementById('salary_q').value,
                submitted: window.__submitted
            })"""
        )
        assert "teknik destek" in state["cover"]
        assert state["salary"] == "40.000 TL"
        assert state["submitted"] is False
    finally:
        await agent.close()
