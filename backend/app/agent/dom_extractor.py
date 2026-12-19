"""
DOM-to-Schema Form Analizcisi (Playwright Frame-Aware).

FDE Optimizasyonu:
Tüm sayfa HTML'ini (200-400 KB) LLM'e göndermek yerine yalnızca görünür
<input>, <select>, <textarea> ve rich-text [contenteditable="true"] (Quill vb.)
elemanlarını etiketleri ve seçenekleriyle ~1-2 KB'lık yapısal JSON olarak çıkarır.
Her elemana deterministik `data-otokariyer-id` damgası basar.
"""

from __future__ import annotations

import logging

from playwright.async_api import Frame, Page

from app.agent.schemas import FormFieldSnapshot

logger = logging.getLogger(__name__)

_EXTRACT_JS = """
(startIndex) => {
  // Çok adımlı sihirbazlarda önceki (artık gizli) adımların eski damgalarını temizle
  document.querySelectorAll('[data-otokariyer-id]').forEach((el) => el.removeAttribute('data-otokariyer-id'));

  const results = [];
  let idx = startIndex;

  const isVisible = (el) => {
    if (!el) return false;
    const style = window.getComputedStyle(el);
    const isFileInput = el.tagName.toLowerCase() === 'input' && (el.type || '').toLowerCase() === 'file';

    if (isFileInput) {
      // File input CSS ile gizlenmiş olabilir ama kapsayıcı ebeveyni gerçekten ekranda görünür olmalı
      // (Kariyer.net'in kapalı akordeon adımlarındaki gizli file input'ları atlamak için)
      let parent = el.parentElement;
      for (let depth = 0; depth < 4 && parent; depth++) {
        const ps = window.getComputedStyle(parent);
        if (ps.display === 'none' || ps.visibility === 'hidden') return false;
        const pr = parent.getBoundingClientRect();
        if (pr.width > 10 && pr.height > 10) return true;
        parent = parent.parentElement;
      }
      return false;
    }

    if (style.display === 'none' || style.visibility === 'hidden' || Number(style.opacity) === 0) {
      return false;
    }
    const rect = el.getBoundingClientRect();
    return rect.width > 0 && rect.height > 0;
  };

  const getLabelText = (el) => {
    const parts = [];
    if (el.id) {
      const lbl = document.querySelector(`label[for="${CSS.escape(el.id)}"]`);
      if (lbl && lbl.innerText) parts.push(lbl.innerText.trim());
    }
    const parentLabel = el.closest('label');
    if (parentLabel && parentLabel.innerText) {
      parts.push(parentLabel.innerText.trim());
    }
    const ariaLabel = el.getAttribute('aria-label');
    if (ariaLabel) parts.push(ariaLabel.trim());

    const labelledBy = el.getAttribute('aria-labelledby');
    if (labelledBy) {
      for (const refId of labelledBy.split(/\\s+/)) {
        const refEl = document.getElementById(refId);
        if (refEl && refEl.innerText) parts.push(refEl.innerText.trim());
      }
    }

    const dataPlaceholder = el.getAttribute('data-placeholder');
    if (dataPlaceholder) parts.push(dataPlaceholder.trim());

    if (parts.length === 0) {
      const container = el.closest('.field, .form-group, .application-question, .question-item, fieldset, li, .modal-body, div');
      if (container) {
        const heading = container.querySelector('label, legend, .label, .field-label, .question-title, h3, h4, p, span');
        if (heading && heading.innerText && heading.innerText.length < 180) {
          parts.push(heading.innerText.trim());
        }
      }
    }

    const joined = [...new Set(parts.filter(Boolean))].join(' | ').replace(/\\s+/g, ' ').trim();
    return joined.slice(0, 220);
  };

  const elements = document.querySelectorAll('input, textarea, select, [contenteditable="true"]');
  for (const el of elements) {
    const tag = el.tagName.toLowerCase();
    const isContentEditable = el.getAttribute('contenteditable') === 'true';
    const inputType = isContentEditable
      ? 'textarea'
      : tag === 'input'
        ? (el.type || 'text').toLowerCase()
        : tag;

    if (['hidden', 'submit', 'button', 'image', 'reset', 'search'].includes(inputType)) continue;
    if (el.disabled || el.readOnly) continue;
    // Üst menü, navigasyon, altbilgi ve arama çubuğu alanlarını başvuru formu sanma
    if (el.closest('header, nav, footer, [role="search"]')) continue;
    if (!isVisible(el)) continue;

    const label = getLabelText(el);
    const labelLow = label.toLowerCase();
    if (inputType === 'checkbox' && (labelLow.includes('iş alarmı') || labelLow.includes('job alert'))) {
      continue;
    }

    const fieldId = `ok_${idx++}`;
    el.setAttribute('data-otokariyer-id', fieldId);

    const options = [];
    if (tag === 'select') {
      for (const opt of el.options) {
        const txt = (opt.text || '').trim();
        if (txt) options.push(txt.slice(0, 100));
        if (options.length >= 40) break;
      }
    }

    results.push({
      field_id: fieldId,
      tag: isContentEditable ? 'contenteditable' : tag,
      input_type: inputType,
      label: label || (isContentEditable ? 'Ön Yazı / Metin Editörü' : ''),
      name: (el.name || el.id || (isContentEditable ? 'rich_text_editor' : '')).slice(0, 120),
      placeholder: (el.placeholder || el.getAttribute('data-placeholder') || '').slice(0, 120),
      required: Boolean(el.required || el.getAttribute('aria-required') === 'true'),
      options,
      current_value:
        inputType === 'file'
          ? ''
          : String(isContentEditable ? el.innerText || '' : el.value || '').slice(0, 120),
    });
  }

  return { results, nextIndex: idx };
}
"""

_BLOCKER_CHECK_JS = """
() => {
  const isActuallyVisible = (el) => {
    if (!el) return false;
    const style = window.getComputedStyle(el);
    if (style.display === 'none' || style.visibility === 'hidden' || Number(style.opacity) === 0) {
      return false;
    }
    const r = el.getBoundingClientRect();
    return r.width > 10 && r.height > 10;
  };

  const text = (document.body ? document.body.innerText : '').slice(0, 5000).toLowerCase();
  const hasCaptchaText =
    text.includes('verify you are human') ||
    text.includes('i am not a robot') ||
    text.includes('ben robot değilim') ||
    text.includes('just a moment...') ||
    text.includes('help us protect glassdoor') ||
    text.includes('security check');

  // Arka plandaki görünmez reCAPTCHA v3 rozetlerini yanlış pozitif olarak sayma
  const captchaFrames = document.querySelectorAll(
    'iframe[src*="recaptcha/api2/bframe"], iframe[src*="hcaptcha"], iframe[src*="turnstile"], .cf-turnstile'
  );
  const hasVisibleCaptchaWidget = Array.from(captchaFrames).some((el) => {
    if (!isActuallyVisible(el)) return false;
    const src = (el.getAttribute('src') || '').toLowerCase();
    if (src.includes('size=invisible')) return false;
    const r = el.getBoundingClientRect();
    return r.width >= 150 && r.height >= 60;
  });

  if (hasCaptchaText || hasVisibleCaptchaWidget) return 'CAPTCHA';

  const pwInputs = Array.from(document.querySelectorAll('input[type="password"]'));
  const hasVisiblePassword = pwInputs.some(isActuallyVisible);
  const looksLikeLogin =
    hasVisiblePassword &&
    (text.includes('sign in') ||
      text.includes('log in') ||
      text.includes('giriş yap') ||
      text.includes('oturum aç'));

  if (looksLikeLogin) return 'LOGIN';
  return null;
}
"""

_APPLY_BUTTON_LABELS = [
    ("Başvur", True),
    ("Hemen Başvur", True),
    ("Kolay Başvuru", False),
    ("Şirket sitesinde başvur", False),
    ("Şirket web sitesinde başvur", False),
    ("İşveren sitesinde başvur", False),
    ("Apply on employer site", False),
    ("Apply on company site", False),
    ("Apply on company website", False),
    ("Apply for this job", False),
    ("Apply Now", False),
    ("Easy Apply", False),
    ("Start application", False),
    ("Continue to application", False),
    ("Apply", True),
]

_COVER_LETTER_LABELS = [
    "Ön Yazı Ekle",
    "+ Ön Yazı Ekle",
    "Add Cover Letter",
]

_MODAL_SAVE_LABELS = [
    "Kaydet",
    "Ekle",
    "Save",
]

_WIZARD_NEXT_LABELS = [
    "Devam Et",
    "Sonraki",
    "İleri",
    "Next",
    "Continue",
    "Review",
    "İncele",
]

_FINAL_SUBMIT_GUARD_WORDS = (
    "başvurunu tamamla",
    "başvuruyu tamamla",
    "başvuruyu gönder",
    "submit application",
    "send application",
    "complete application",
)


def has_real_application_form(fields: list[FormFieldSnapshot]) -> bool:
    """Sayfada sadece toggle/checkbox yerine gerçek başvuru form alanları olup olmadığını kontrol eder."""
    meaningful = [
        f
        for f in fields
        if f.input_type in {"text", "email", "tel", "url", "file", "textarea", "select", "number", "radio"}
    ]
    return len(meaningful) >= 1


async def _click_first_visible(locator, *, guard_words: tuple[str, ...] = ()) -> str | None:
    """Bir Playwright locator koleksiyonundaki ilk GÖRÜNÜR ve AKTİF elemana güvenli tıklar."""
    try:
        count = await locator.count()
    except Exception:
        return None

    for i in range(min(count, 8)):
        item = locator.nth(i)
        try:
            if not await item.is_visible(timeout=250):
                continue
            if await item.is_disabled():
                continue
            txt = (await item.inner_text()).strip()
            low = txt.lower()
            if "hızlı başvuru" in low:
                continue
            if any(g in low for g in guard_words):
                continue
            await item.scroll_into_view_if_needed(timeout=2000)
            await item.click(timeout=3500)
            return txt
        except Exception:
            continue
    return None


async def detect_blocker(page: Page) -> str | None:
    """CAPTCHA veya giriş ekranı varsa bunu tespit eder (asla atlamaya çalışmaz)."""
    try:
        return await page.evaluate(_BLOCKER_CHECK_JS)
    except Exception:
        return None


async def extract_form_fields(page: Page) -> list[FormFieldSnapshot]:
    """Ana sayfa ve gömülü iframe'lerdeki (Greenhouse/Lever/Ashby) tüm form alanlarını çıkarır."""
    collected: list[FormFieldSnapshot] = []
    next_index = 0

    for frame_idx, frame in enumerate(page.frames):
        try:
            payload = await frame.evaluate(_EXTRACT_JS, next_index)
        except Exception:
            continue

        raw_fields = payload.get("results", [])
        next_index = payload.get("nextIndex", next_index)
        for item in raw_fields:
            collected.append(FormFieldSnapshot(frame_index=frame_idx, **item))

    return collected


async def click_apply_button_if_present(page: Page) -> str | None:
    """Başvuru formu henüz görünmüyorsa sayfadaki 'Başvur / Apply' butonuna tek seferlik tıklar."""
    # 1. Öncelik: Platformların bilinen kararlı data-test / id seçicileri (Kariyer.net, Glassdoor, Indeed)
    for direct_sel in (
        '[data-test="apply-button"]',
        '[data-test="applyButton"]',
        '[data-test="easyApply"]',
        '#indeedApplyButton',
        '.jobs-apply-button',
    ):
        clicked = await _click_first_visible(page.locator(direct_sel))
        if clicked:
            await page.wait_for_timeout(1500)
            return f"{direct_sel} ({clicked})"

    # 2. Playwright resmi role/link locator'ları (CSS :visible zincirleme hatasından bağışık)
    for label, exact in _APPLY_BUTTON_LABELS:
        for role in ("button", "link"):
            clicked = await _click_first_visible(page.get_by_role(role, name=label, exact=exact))
            if clicked:
                await page.wait_for_timeout(1500)
                return f"{role}:{label} ({clicked})"
    return None


async def click_cover_letter_trigger_if_present(page: Page) -> bool:
    """Kariyer.net gibi sihirbazlarda gizli ön yazı kutusunu açan '+ Ön Yazı Ekle' kutusuna tıklar."""
    # Kariyer.net'te `.cover-letter-none-box` bir <div> elemanıdır
    clicked = await _click_first_visible(page.locator(".cover-letter-none-box"))
    if clicked:
        await page.wait_for_timeout(1000)
        return True

    for label in _COVER_LETTER_LABELS:
        clicked = await _click_first_visible(page.get_by_text(label, exact=False))
        if clicked:
            await page.wait_for_timeout(1000)
            return True
    return False


async def click_modal_save_if_present(page: Page) -> str | None:
    """Ön yazı modalı (Kariyer.net 'Kaydet' gibi) doldurulduktan sonra kaydet butonuna basar."""
    for label in _MODAL_SAVE_LABELS:
        clicked = await _click_first_visible(
            page.get_by_role("button", name=label, exact=True),
            guard_words=_FINAL_SUBMIT_GUARD_WORDS,
        )
        if clicked:
            await page.wait_for_timeout(1000)
            return clicked
    return None


async def click_wizard_next_if_present(page: Page) -> str | None:
    """
    Çok adımlı sihirbazlarda (Kariyer.net 'Devam Et', LinkedIn 'Next/İleri') görünür olan sonraki
    adım butonuna basar. GÜVENLİK KURALI: Son gönderim ('Başvurunu Tamamla' / 'Submit') butonlarına ASLA basmaz.
    """
    for label in _WIZARD_NEXT_LABELS:
        for role in ("button", "link"):
            clicked = await _click_first_visible(
                page.get_by_role(role, name=label, exact=True),
                guard_words=_FINAL_SUBMIT_GUARD_WORDS,
            )
            if clicked:
                await page.wait_for_timeout(1500)
                return clicked
    return None


def find_frame_by_index(page: Page, frame_index: int) -> Frame:
    frames = page.frames
    if 0 <= frame_index < len(frames):
        return frames[frame_index]
    return page.main_frame
