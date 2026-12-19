# OtoKariyer

Human-in-the-Loop (HITL) AI İş Arama, İlan Eşleştirme, ATS-Uyumlu CV Özelleştirme ve Başvuru Otomasyonu.

## Mimari Özet

- **Lokal-Öncelikli Modüler Monolit:** `FastAPI` + `SQLAlchemy 2.0` (`SQLite`, `PostgreSQL`'e doğrudan taşınabilir)
- **Çok Kaynaklı İlan Keşif Motoru (Faz 3):** LinkedIn / Indeed / Glassdoor (`JobSpy`), Kariyer.net, Şirket ATS açık JSON API'leri (`Greenhouse`, `Lever`, `Ashby`) ve herhangi bir şirket ilan linkini okuyan Evrensel URL Adaptörü + sıfır-token kıdem/deneyim ön-filtresi (`0–2 yıl`) + SHA-256 tekilleştirme + `APScheduler`.
- **Ücretsiz Bulut LLM Router:** Google AI Studio (Gemini), Groq ve OpenRouter ücretsiz katmanlarını tek OpenAI-uyumlu arayüzle yönetir; görev bazlı yönlendirme (`FAST` / `SMART`), otomatik `429` yedekleme ve Pydantic şema doğrulama + self-repair uygular.
- **Halüsinasyonsuz CV Motoru:** `MasterProfile` (Single Source of Truth) üzerinden yalnızca gerçek deneyim/projelerden seçim yapar ve **Jinja2 HTML/CSS → Playwright PDF** ile deterministik, ATS-uyumlu A4 PDF üretir.
- **Human-in-the-Loop Web Dashboard (Faz 4):** React + TypeScript + Vite + Tailwind paneli ile canlı ilan tarama, toplu puanlama, yan yana A4 CV önizleme, profil düzenleme ve LLM gözlemlenebilirliği.
- **Akıllı Tarayıcı Başvuru Ajanı (Faz 5):** Kalıcı Playwright profili (`backend/data/browser_profile/`) + DOM-to-Schema LLM form doldurma + otomatik özel PDF CV yükleme; CAPTCHA/giriş duvarında ve son Gönder (Submit) adımında güvenli şekilde durup kontrolü kullanıcıya devreder.

## Hızlı Başlangıç

1. `.env.example` dosyasını `.env` olarak kopyalayıp en az bir ücretsiz API anahtarı (`GEMINI_API_KEY`, `GROQ_API_KEY` veya `OPENROUTER_API_KEY`) ekleyin.
2. `backend/data/master_profile.json` dosyasını kendi CV bilgilerinizle güncelleyin.
3. Tek komutla hem Backend (`:8000`) hem de Web Dashboard'ı (`:5173`) başlatın:

```bash
./start.sh
```

4. Kontrol Paneli: `http://localhost:5173` — Swagger API: `http://127.0.0.1:8000/docs`

## Testleri Çalıştırma

```bash
cd backend
./.venv/bin/pytest -v
```
