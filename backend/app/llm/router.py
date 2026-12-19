"""
Sağlayıcıdan bağımsız (Provider-Agnostic) Ücretsiz Bulut LLM Yönlendiricisi.

Mimari Desenler (FDE):
- Task-Based Routing: Hızlı eleme işleri -> FAST tier, kritik CV/ajan işleri -> SMART tier.
- Automatic Fallback: 429 (rate limit), timeout veya 5xx hatasında otomatik sıradaki ücretsiz sağlayıcıya geçer.
- Strict Structured Outputs + Self-Repair: Yanıtı Pydantic şemasıyla doğrular; şema bozuksa 1 kez düzeltme ister.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Protocol, TypeVar

from openai import APIConnectionError, APIStatusError, APITimeoutError, AsyncOpenAI, RateLimitError
from pydantic import BaseModel, ValidationError

from app.config import Settings, get_settings

logger = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)


class TaskTier(str, Enum):
    FAST = "fast"
    SMART = "smart"


@dataclass(frozen=True)
class LLMProviderConfig:
    name: str
    base_url: str
    api_key: str
    smart_model: str
    fast_model: str
    extra_headers: dict[str, str] = field(default_factory=dict)

    def model_for(self, tier: TaskTier) -> str:
        return self.smart_model if tier == TaskTier.SMART else self.fast_model


@dataclass(frozen=True)
class LLMCallMetadata:
    provider: str
    model: str
    latency_ms: int
    attempts: int
    fallback_used: bool


class LLMRouterError(RuntimeError):
    """Tüm ücretsiz sağlayıcılar başarısız olduğunda veya yapılandırılmadığında fırlatılır."""


class LLMClientProtocol(Protocol):
    name: str

    def model_for(self, tier: TaskTier) -> str: ...

    async def complete_json(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        tier: TaskTier,
        temperature: float = 0.2,
    ) -> str: ...


def _extract_json_block(raw_text: str) -> str:
    """Ücretsiz modellerin bazen eklediği ```json ... ``` sarmalayıcılarını güvenli biçimde temizler."""
    text = raw_text.strip()
    fenced = re.search(r"```(?:json)?\s*(\{.*\}|\[.*\])\s*```", text, flags=re.DOTALL)
    if fenced:
        return fenced.group(1).strip()

    first_brace = text.find("{")
    last_brace = text.rfind("}")
    if first_brace != -1 and last_brace != -1 and last_brace > first_brace:
        return text[first_brace : last_brace + 1]
    return text


class OpenAICompatibleProvider:
    """Gemini, Groq ve OpenRouter'ın hepsini tek bir OpenAI-uyumlu arayüzle yönetir."""

    def __init__(self, config: LLMProviderConfig, timeout_seconds: float = 25.0) -> None:
        self.config = config
        self.name = config.name
        self._client = AsyncOpenAI(
            api_key=config.api_key,
            base_url=config.base_url,
            timeout=timeout_seconds,
            max_retries=0,  # Retry ve fallback kararını Router'da kendimiz yönetiyoruz.
            default_headers=config.extra_headers or None,
        )

    def model_for(self, tier: TaskTier) -> str:
        return self.config.model_for(tier)

    async def complete_json(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        tier: TaskTier,
        temperature: float = 0.2,
    ) -> str:
        model = self.model_for(tier)
        kwargs: dict = {
            "model": model,
            "temperature": temperature,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        # OpenRouter üzerindeki bazı :free modeller json_object bayrağını desteklemeyebilir.
        if self.name in {"gemini", "groq"}:
            kwargs["response_format"] = {"type": "json_object"}

        response = await self._client.chat.completions.create(**kwargs)
        content = response.choices[0].message.content if response.choices else ""
        if not content:
            raise ValueError(f"{self.name}/{model} boş yanıt döndürdü.")
        return content


class LLMRouter:
    """Ücretsiz bulut LLM sağlayıcıları arasında görev tabanlı yönlendirme ve otomatik yedekleme."""

    def __init__(self, providers: list[LLMClientProtocol] | None = None, settings: Settings | None = None) -> None:
        self._settings = settings or get_settings()
        self._providers: list[LLMClientProtocol] = (
            providers if providers is not None else self._build_providers_from_settings(self._settings)
        )

    @staticmethod
    def _build_providers_from_settings(settings: Settings) -> list[LLMClientProtocol]:
        providers: list[LLMClientProtocol] = []

        if settings.gemini_api_key.strip():
            providers.append(
                OpenAICompatibleProvider(
                    LLMProviderConfig(
                        name="gemini",
                        base_url="https://generativelanguage.googleapis.com/v1beta/openai/",
                        api_key=settings.gemini_api_key.strip(),
                        smart_model=settings.gemini_smart_model,
                        fast_model=settings.gemini_fast_model,
                    )
                )
            )

        if settings.groq_api_key.strip():
            providers.append(
                OpenAICompatibleProvider(
                    LLMProviderConfig(
                        name="groq",
                        base_url="https://api.groq.com/openai/v1",
                        api_key=settings.groq_api_key.strip(),
                        smart_model=settings.groq_smart_model,
                        fast_model=settings.groq_fast_model,
                    )
                )
            )

        if settings.openrouter_api_key.strip():
            providers.append(
                OpenAICompatibleProvider(
                    LLMProviderConfig(
                        name="openrouter",
                        base_url="https://openrouter.ai/api/v1",
                        api_key=settings.openrouter_api_key.strip(),
                        smart_model=settings.openrouter_smart_model,
                        fast_model=settings.openrouter_fast_model,
                        extra_headers={
                            "HTTP-Referer": "https://otokariyer.local",
                            "X-Title": "OtoKariyer",
                        },
                    )
                )
            )

        return providers

    @property
    def active_provider_names(self) -> list[str]:
        return [p.name for p in self._providers]

    def _ordered_providers(self, tier: TaskTier) -> list[LLMClientProtocol]:
        # Gerçek telemetriye dayalı sıralama: Gemini Free Tier çok daha yüksek TPM kotasına
        # sahip olduğu için hem FAST hem SMART katmanında birincil, Groq anlık yedek (#2).
        priority = {"gemini": 0, "groq": 1, "openrouter": 2}
        return sorted(self._providers, key=lambda p: priority.get(p.name, 99))

    async def complete_structured(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        response_model: type[T],
        tier: TaskTier = TaskTier.SMART,
        temperature: float = 0.2,
    ) -> tuple[T, LLMCallMetadata]:
        if not self._providers:
            raise LLMRouterError(
                "Hiçbir ücretsiz LLM API anahtarı yapılandırılmamış. "
                "Lütfen .env dosyasına GEMINI_API_KEY, GROQ_API_KEY veya OPENROUTER_API_KEY ekleyin."
            )

        schema_json = json.dumps(response_model.model_json_schema(), ensure_ascii=False, separators=(",", ":"))
        enriched_system = (
            f"{system_prompt.strip()}\n\n"
            "CRITICAL OUTPUT RULE:\n"
            "Return ONLY a single valid JSON object matching this exact JSON Schema. "
            "Do not include markdown commentary outside the JSON.\n"
            f"JSON Schema:\n{schema_json}"
        )

        ordered = self._ordered_providers(tier)
        errors: list[str] = []
        total_attempts = 0

        # Tüm sağlayıcılar anlık 429 verirse kısa soğuma (6 sn) sonrası 1 kez daha dene
        for cooldown_round in range(2):
            saw_rate_limit = False
            for idx, provider in enumerate(ordered):
                model_name = provider.model_for(tier)
                start = time.perf_counter()
                current_prompt = user_prompt

                # Aynı sağlayıcıda yalnızca JSON şema hatası için 1 self-repair hakkı ver.
                for repair_attempt in range(2):
                    total_attempts += 1
                    try:
                        raw = await provider.complete_json(
                            system_prompt=enriched_system,
                            user_prompt=current_prompt,
                            tier=tier,
                            temperature=temperature,
                        )
                        cleaned = _extract_json_block(raw)
                        parsed = response_model.model_validate_json(cleaned)
                        latency_ms = int((time.perf_counter() - start) * 1000)
                        return parsed, LLMCallMetadata(
                            provider=provider.name,
                            model=model_name,
                            latency_ms=latency_ms,
                            attempts=total_attempts,
                            fallback_used=idx > 0 or cooldown_round > 0,
                        )
                    except (ValidationError, ValueError) as exc:
                        if repair_attempt == 0:
                            logger.warning(
                                "Şema doğrulama hatası (%s/%s), self-repair deneniyor: %s",
                                provider.name,
                                model_name,
                                exc,
                            )
                            current_prompt = (
                                f"{user_prompt}\n\n"
                                f"PREVIOUS RESPONSE FAILED VALIDATION WITH ERROR:\n{exc}\n"
                                "Fix the error and return ONLY valid JSON matching the schema."
                            )
                            continue
                        errors.append(f"{provider.name}/{model_name} validation error: {exc}")
                        break
                    except RateLimitError as exc:
                        saw_rate_limit = True
                        logger.warning(
                            "Sağlayıcı hız sınırı 429 (%s/%s), yedek sağlayıcıya geçiliyor: %s",
                            provider.name,
                            model_name,
                            exc,
                        )
                        errors.append(f"{provider.name}/{model_name} API error: {exc}")
                        break
                    except (APITimeoutError, APIConnectionError, APIStatusError) as exc:
                        if isinstance(exc, APIStatusError) and exc.status_code == 429:
                            saw_rate_limit = True
                        logger.warning(
                            "Sağlayıcı hatası (%s/%s), yedek sağlayıcıya geçiliyor: %s",
                            provider.name,
                            model_name,
                            exc,
                        )
                        errors.append(f"{provider.name}/{model_name} API error: {exc}")
                        break
                    except Exception as exc:  # pragma: no cover - beklenmedik SDK hatası koruması
                        logger.exception("Beklenmedik LLM hatası (%s/%s)", provider.name, model_name)
                        errors.append(f"{provider.name}/{model_name} unexpected error: {exc}")
                        break

            if saw_rate_limit and cooldown_round == 0:
                logger.info("Tüm sağlayıcılar 429 verdi; 6 saniye soğuma sonrası tekrar deneniyor...")
                await asyncio.sleep(6.0)
                continue
            break

        raise LLMRouterError("Tüm LLM sağlayıcıları başarısız oldu:\n- " + "\n- ".join(errors))
