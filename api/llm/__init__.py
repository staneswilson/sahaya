"""One LLM interface, swappable providers. Pick one with LLM_PROVIDER."""

from api.config import Settings
from api.llm.base import LLM, LLMError, LLMResponse, Message, ToolCall, ToolSpec

__all__ = ["LLM", "LLMError", "LLMResponse", "Message", "ToolCall", "ToolSpec", "get_llm"]


def get_llm(settings: Settings) -> LLM:
    if settings.llm_provider == "gemini":
        from api.llm.gemini import GeminiLLM

        if settings.gemini_api_key is None:
            raise RuntimeError("LLM_PROVIDER=gemini needs GEMINI_API_KEY")
        return GeminiLLM(
            settings.gemini_api_key.get_secret_value(),
            settings.gemini_model,
            timeout=settings.llm_timeout_s,
        )
    if settings.llm_provider == "groq":
        from api.llm.groq import GroqLLM

        if settings.groq_api_key is None:
            raise RuntimeError("LLM_PROVIDER=groq needs GROQ_API_KEY")
        return GroqLLM(
            settings.groq_api_key.get_secret_value(),
            settings.groq_model,
            timeout=settings.llm_timeout_s,
        )
    raise ValueError(f"unknown LLM provider {settings.llm_provider!r}")
