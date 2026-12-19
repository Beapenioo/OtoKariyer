"""Merkezi uygulama yapılandırması (12-Factor App prensibi)."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent
PROJECT_ROOT = BACKEND_DIR.parent


class Settings(BaseSettings):
    """Ortam değişkenlerinden ve .env dosyasından okunan sistem ayarları."""

    model_config = SettingsConfigDict(
        env_file=(str(PROJECT_ROOT / ".env"), str(BACKEND_DIR / ".env")),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Ücretsiz Bulut LLM Sağlayıcıları
    gemini_api_key: str = ""
    gemini_smart_model: str = "gemini-flash-latest"
    gemini_fast_model: str = "gemini-3.1-flash-lite"

    groq_api_key: str = ""
    groq_smart_model: str = "openai/gpt-oss-120b"
    groq_fast_model: str = "openai/gpt-oss-20b"

    openrouter_api_key: str = ""
    openrouter_smart_model: str = "google/gemma-4-31b-it:free"
    openrouter_fast_model: str = "google/gemma-4-26b-a4b-it:free"

    # Uygulama ve Veritabanı
    database_url: str = f"sqlite:///{BACKEND_DIR / 'data' / 'otokariyer.db'}"
    min_match_score: int = 65
    log_level: str = "INFO"
    enable_scheduler: bool = False

    # Dosya Yolları
    data_dir: Path = BACKEND_DIR / "data"
    templates_dir: Path = BACKEND_DIR / "templates"

    @property
    def generated_cvs_dir(self) -> Path:
        path = self.data_dir / "generated_cvs"
        path.mkdir(parents=True, exist_ok=True)
        return path

    @property
    def master_profile_path(self) -> Path:
        return self.data_dir / "master_profile.json"

    @property
    def search_profiles_path(self) -> Path:
        return self.data_dir / "search_profiles.json"

    def configured_providers(self) -> list[str]:
        providers: list[str] = []
        if self.gemini_api_key.strip():
            providers.append("gemini")
        if self.groq_api_key.strip():
            providers.append("groq")
        if self.openrouter_api_key.strip():
            providers.append("openrouter")
        return providers


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    settings = Settings()
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    return settings
