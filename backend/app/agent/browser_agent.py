"""
Human-in-the-Loop (HITL) Kalıcı Tarayıcı Başvuru Ajanı (Playwright).

Güvenlik ve Mimari İlkeleri:
1. Persistent Context (`backend/data/browser_profile`): Kullanıcının kendi gerçek
   tarayıcı oturumları (LinkedIn, Kariyer.net, Indeed) kalıcı olarak saklanır.
2. Asla CAPTCHA veya giriş duvarını atlamaya çalışmaz: Tespit ettiğinde durur,
   açık tarayıcı penceresini kullanıcıya bırakır. Kullanıcı giriş/CAPTCHA işlemini
   kendisi tamamladıktan sonra "Devam Et (Açık Sekmeyi Doldur)" diyebilir.
3. Asla son "Başvur / Submit" butonuna basmaz: Tüm alanları doldurur, o ilana özel
   üretilen PDF CV'yi yükler ve kontrolü kullanıcıya devreder (`AWAITING_SUBMIT`).
"""

from __future__ import annotations

import logging
from pathlib import Path
from urllib.parse import urlparse

from playwright.async_api import BrowserContext, Page, Playwright, async_playwright

from app.agent.dom_extractor import (
    click_apply_button_if_present,
    click_cover_letter_trigger_if_present,
    click_modal_save_if_present,
    click_wizard_next_if_present,
    detect_blocker,
    extract_form_fields,
    find_frame_by_index,
    has_real_application_form,
)
from app.agent.form_planner import FormPlannerService
from app.agent.schemas import AgentSessionResult, FilledFieldOutcome, FormFieldSnapshot
from app.config import get_settings
from app.cv.schemas import MasterProfile
from app.llm.router import LLMRouter

logger = logging.getLogger(__name__)


class HITLBrowserAgent:
    """Kalıcı görünür Chromium oturumunu ve HITL form doldurma akışını yönetir."""

    def __init__(self, *, profile_dir: Path | None = None, headless: bool = False) -> None:
        settings = get_settings()
        self.profile_dir = profile_dir or (settings.data_dir / "browser_profile")
        self.headless = headless

        self._playwright: Playwright | None = None
        self._context: BrowserContext | None = None
        self._active_page: Page | None = None
        self._active_job_id: int | None = None

    def session_info(self) -> dict:
        is_open = self._active_page is not None and not self._active_page.is_closed()
        return {
            "browser_open": is_open,
            "active_job_id": self._active_job_id if is_open else None,
            "current_url": self._active_page.url if is_open and self._active_page else None,
        }

    async def _ensure_page(self) -> Page:
        if self._context is None:
            self.profile_dir.mkdir(parents=True, exist_ok=True)
            self._playwright = await async_playwright().start()
            self._context = await self._playwright.chromium.launch_persistent_context(
                user_data_dir=str(self.profile_dir),
                headless=self.headless,
                viewport={"width": 1320, "height": 900},
                args=["--disable-blink-features=AutomationControlled"],
            )

        if self._active_page is None or self._active_page.is_closed():
            pages = self._context.pages
            self._active_page = pages[0] if pages else await self._context.new_page()

        return self._active_page

    async def close(self) -> None:
        try:
            if self._context is not None:
                await self._context.close()
        finally:
            self._context = None
            self._active_page = None
            self._active_job_id = None
            if self._playwright is not None:
                await self._playwright.stop()
                self._playwright = None

    async def fill_application_form(
        self,
        *,
        job_id: int,
        job_url: str,
        company: str,
        title: str,
        profile: MasterProfile,
        router: LLMRouter,
        pdf_path: Path | None = None,
        cover_letter: str = "",
        resume_open_tab: bool = False,
    ) -> AgentSessionResult:
        page = await self._ensure_page()
        self._active_job_id = job_id

        if not resume_open_tab or page.url in {"about:blank", ""}:
            try:
                await page.goto(job_url, wait_until="domcontentloaded", timeout=30_000)
                await page.wait_for_timeout(2800)
            except Exception as exc:
                return AgentSessionResult(
                    job_id=job_id,
                    status="FAILED",
                    current_url=page.url,
                    message=f"İlan sayfası açılamadı: {exc}",
                )

        logger.info("[HITL Agent] job=%s url=%s resume=%s", job_id, page.url, resume_open_tab)

        # 1. Giriş ekranı veya CAPTCHA kontrolü (asla bypass etme, kullanıcıya devret)
        blocker = await detect_blocker(page)
        if blocker:
            logger.info("[HITL Agent] Blocker detected: %s on %s", blocker, page.url)
            return AgentSessionResult(
                job_id=job_id,
                status="NEEDS_LOGIN_OR_CAPTCHA",
                current_url=page.url,
                needs_user_attention=[
                    f"Sayfada {blocker} ekranı tespit edildi. Açık tarayıcı penceresinde kendin tamamla, "
                    "ardından panelden 'Açık Sekmede Devam Et' butonuna bas."
                ],
                message=f"{blocker} nedeniyle duraklatıldı — insan müdahalesi bekleniyor.",
            )

        # 2. Form alanlarını çıkar; ilan detay sayfasındaysak 'Başvur / Apply' butonuna tıkla
        # (Glassdoor/Indeed/LinkedIn -> Şirket sitesi -> Başvuru formu için en fazla 2 yönlendirme adımı)
        for hop in range(2):
            fields = await extract_form_fields(page)
            logger.info("[HITL Agent] Hop %d initial fields=%d on %s", hop, len(fields), page.url)
            if has_real_application_form(fields):
                break

            prev_host = urlparse(page.url).netloc.lower()
            pages_before = len(self._context.pages) if self._context else 1
            clicked_info = await click_apply_button_if_present(page)
            logger.info("[HITL Agent] Hop %d apply button click result: %s", hop, clicked_info)
            if not clicked_info:
                break

            if self._context and len(self._context.pages) > pages_before:
                page = self._context.pages[-1]
                self._active_page = page
                logger.info("[HITL Agent] Switched to newly opened apply tab: %s", page.url)
            try:
                await page.wait_for_load_state("domcontentloaded", timeout=10_000)
            except Exception:
                pass
            await page.wait_for_timeout(2500)

            blocker_after = await detect_blocker(page)
            if blocker_after:
                return AgentSessionResult(
                    job_id=job_id,
                    status="NEEDS_LOGIN_OR_CAPTCHA",
                    current_url=page.url,
                    needs_user_attention=[
                        f"'Başvur' sonrası {blocker_after} ekranı açıldı. Açık tarayıcıda tamamlayıp "
                        "'Açık Sekmede Devam Et' butonuna bas."
                    ],
                    message=f"{blocker_after} nedeniyle duraklatıldı.",
                )

            # Aynı domain'deysek 2. hop'a gerek yok; farklı şirket sitesine geçtiysek oradaki 'Apply' butonuna da basabiliriz
            new_host = urlparse(page.url).netloc.lower()
            if new_host == prev_host:
                break

        # 3. Çok adımlı sihirbaz (Kariyer.net 1/3->2/3->3/3, LinkedIn Easy Apply) + tek sayfa ATS döngüsü
        planner = FormPlannerService(router)
        all_outcomes: list[FilledFieldOutcome] = []
        all_attention: list[str] = []
        total_detected = 0
        total_filled = 0
        cv_uploaded = False
        last_provider = ""
        last_model = ""
        total_latency_ms = 0
        cover_trigger_clicked = False
        wizard_steps_advanced = 0
        seen_signatures: set[str] = set()

        for _step in range(4):
            # Kariyer.net 'Ön Yazı (2/3)' gibi gizli ön yazı alanı varsa ve ön yazımız hazırsa aç
            opened_cover_modal_this_step = False
            if cover_letter and not cover_trigger_clicked:
                if await click_cover_letter_trigger_if_present(page):
                    cover_trigger_clicked = True
                    opened_cover_modal_this_step = True
                    logger.info("[HITL Agent] Opened cover letter editor on step %d", _step)

            fields = await extract_form_fields(page)
            logger.info("[HITL Agent] Step %d extracted %d fields on %s", _step, len(fields), page.url)
            signature = "|".join(f"{f.tag}:{f.input_type}:{f.label}:{f.name}" for f in fields)

            if has_real_application_form(fields) and signature not in seen_signatures:
                seen_signatures.add(signature)
                total_detected += len(fields)

                plan, meta = await planner.plan_fill(
                    fields=fields,
                    profile=profile,
                    company=company,
                    title=title,
                    cover_letter=cover_letter,
                )
                last_provider = meta.provider
                last_model = meta.model
                total_latency_ms += meta.latency_ms
                all_attention.extend(plan.needs_user_attention)

                field_map: dict[str, FormFieldSnapshot] = {f.field_id: f for f in fields}
                for instr in plan.instructions:
                    field = field_map.get(instr.field_id)
                    if not field or instr.action == "skip":
                        continue

                    frame = find_frame_by_index(page, field.frame_index)
                    locator = frame.locator(f'[data-otokariyer-id="{field.field_id}"]').first
                    label_display = field.label or field.name or field.placeholder or field.field_id

                    try:
                        if instr.action == "upload_cv":
                            if pdf_path and pdf_path.exists():
                                await locator.set_input_files(str(pdf_path))
                                cv_uploaded = True
                                total_filled += 1
                                all_outcomes.append(
                                    FilledFieldOutcome(
                                        field_id=field.field_id,
                                        label=label_display,
                                        action="upload_cv",
                                        value_preview=pdf_path.name,
                                        success=True,
                                    )
                                )
                            else:
                                all_attention.append(
                                    f"'{label_display}' alanına yüklemek için önce bu ilana özel PDF CV üretmelisin."
                                )
                                all_outcomes.append(
                                    FilledFieldOutcome(
                                        field_id=field.field_id,
                                        label=label_display,
                                        action="upload_cv",
                                        value_preview="",
                                        success=False,
                                        error="PDF henüz üretilmedi",
                                    )
                                )

                        elif instr.action == "fill":
                            if field.tag == "contenteditable":
                                await locator.click(timeout=4000)
                                await locator.fill(instr.value, timeout=5000)
                            else:
                                await locator.fill(instr.value, timeout=5000)
                            total_filled += 1
                            all_outcomes.append(
                                FilledFieldOutcome(
                                    field_id=field.field_id,
                                    label=label_display,
                                    action="fill",
                                    value_preview=instr.value[:60],
                                    success=True,
                                )
                            )

                        elif instr.action == "select":
                            selected = await self._select_option_smart(locator, instr.value, field.options)
                            if selected:
                                total_filled += 1
                            else:
                                all_attention.append(
                                    f"'{label_display}' açılır menüsü elle seçilmeli (öneri: {instr.value})."
                                )
                            all_outcomes.append(
                                FilledFieldOutcome(
                                    field_id=field.field_id,
                                    label=label_display,
                                    action="select",
                                    value_preview=instr.value[:60],
                                    success=selected,
                                    error="" if selected else "Seçenek eşleşmedi",
                                )
                            )

                        elif instr.action == "check":
                            try:
                                await locator.check(timeout=4000)
                            except Exception:
                                await locator.check(force=True, timeout=4000)
                            total_filled += 1
                            all_outcomes.append(
                                FilledFieldOutcome(
                                    field_id=field.field_id,
                                    label=label_display,
                                    action="check",
                                    value_preview="checked",
                                    success=True,
                                )
                            )

                    except Exception as exc:
                        logger.warning("Alan doldurma hatası (%s): %s", field.field_id, exc)
                        all_outcomes.append(
                            FilledFieldOutcome(
                                field_id=field.field_id,
                                label=label_display,
                                action=instr.action,
                                value_preview=instr.value[:40],
                                success=False,
                                error=str(exc)[:140],
                            )
                        )

                # Ön yazı modalı açıldıysa doldurduktan sonra modalın 'Kaydet' butonuna bas
                if opened_cover_modal_this_step:
                    saved_btn = await click_modal_save_if_present(page)
                    logger.info("[HITL Agent] Cover modal save clicked: %s", saved_btn)

            # Çok adımlı sihirbazda 'Devam Et / Next / İleri' varsa bir sonraki adıma geç (ASLA Submit'e basma!)
            next_btn = await click_wizard_next_if_present(page)
            logger.info("[HITL Agent] Wizard next clicked: %s", next_btn)
            if not next_btn:
                break
            wizard_steps_advanced += 1
            blocker_mid = await detect_blocker(page)
            if blocker_mid:
                return AgentSessionResult(
                    job_id=job_id,
                    status="NEEDS_LOGIN_OR_CAPTCHA",
                    current_url=page.url,
                    fields_detected=total_detected,
                    fields_filled=total_filled,
                    cv_uploaded=cv_uploaded,
                    needs_user_attention=all_attention
                    + [f"'{next_btn}' sonrası {blocker_mid} açıldı; tamamlayıp 'Açık Sekmede Devam Et' de."],
                    filled_summary=all_outcomes,
                    message=f"{blocker_mid} nedeniyle duraklatıldı.",
                    llm_provider=last_provider,
                    llm_model=last_model,
                    latency_ms=total_latency_ms,
                )

        if total_detected == 0 and wizard_steps_advanced == 0:
            return AgentSessionResult(
                job_id=job_id,
                status="NO_FORM_FOUND",
                current_url=page.url,
                fields_detected=0,
                needs_user_attention=[
                    "Bu sayfada doldurulabilir bir başvuru formu bulunamadı. "
                    "Tarayıcıda başvuru formunu kendin açtıktan sonra 'Açık Sekmede Devam Et' butonuna basabilirsin."
                ],
                message="Sayfada form alanı bulunamadı.",
            )

        dedup_attention = list(dict.fromkeys(all_attention))
        wizard_note = f" ({wizard_steps_advanced} sihirbaz adımı geçildi)" if wizard_steps_advanced else ""
        return AgentSessionResult(
            job_id=job_id,
            status="AWAITING_SUBMIT",
            current_url=page.url,
            fields_detected=total_detected,
            fields_filled=total_filled,
            cv_uploaded=cv_uploaded,
            needs_user_attention=dedup_attention,
            filled_summary=all_outcomes,
            message=(
                f"{total_filled}/{total_detected} alan dolduruldu{wizard_note}"
                + (" ve özel PDF CV yüklendi." if cv_uploaded else ".")
                + " Son kontrolü yapıp tarayıcıda Başvuruyu Tamamla / Submit butonuna kendin basabilirsin."
            ),
            llm_provider=last_provider,
            llm_model=last_model,
            latency_ms=total_latency_ms,
        )

    @staticmethod
    async def _select_option_smart(locator, desired_value: str, options: list[str]) -> bool:
        try:
            await locator.select_option(label=desired_value, timeout=3000)
            return True
        except Exception:
            pass

        desired_lower = desired_value.strip().lower()
        for opt in options:
            if desired_lower and desired_lower in opt.lower():
                try:
                    await locator.select_option(label=opt, timeout=3000)
                    return True
                except Exception:
                    continue
        return False


# Uygulama ömrü boyunca tek kalıcı tarayıcı oturumu (FastAPI shutdown'da temiz kapatılır)
browser_agent = HITLBrowserAgent(headless=False)
