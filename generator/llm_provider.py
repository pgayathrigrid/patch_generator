# awcp-patch-generator/generator/llm_provider.py

import logging
import os
from abc import ABC, abstractmethod
from typing import Any, Dict, Optional, Tuple


class LLMProvider(ABC):
    """Abstract base class for all LLM providers."""

    def __init__(self, api_key: str, model_name: str, base_url: Optional[str] = None):
        self.api_key    = api_key
        self.model_name = model_name
        self.base_url   = base_url
        self.token_usage: Dict[str, int] = {
            "prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0
        }

    @abstractmethod
    def generate_content(self, prompt: str, config: Dict[str, Any]) -> Tuple[str, Dict[str, int]]:
        """Generate text from a prompt. Returns (generated_text, token_usage)."""

    def get_model_name(self) -> str:
        return self.model_name

    def get_token_usage(self) -> Dict[str, int]:
        return self.token_usage


# ── Gemini ────────────────────────────────────────────────────────────────────

class GeminiProvider(LLMProvider):
    def __init__(self, api_key: str, model_name: str, base_url: Optional[str] = None):
        super().__init__(api_key, model_name, base_url)
        try:
            import google.generativeai as genai
        except ImportError:
            raise ImportError(
                "google-generativeai not installed. Run: pip install google-generativeai"
            )
        self._genai = genai
        self._genai.configure(
            api_key=self.api_key,
            transport="rest",
            client_options={"api_endpoint": self.base_url} if self.base_url else None,
        )
        try:
            self.model = self._genai.GenerativeModel(self.model_name)
            logging.info("Initialized Gemini model: %s", self.model_name)
        except Exception as exc:
            raise RuntimeError(
                f"Failed to initialize Gemini model '{self.model_name}': {exc}"
            ) from exc

    def generate_content(self, prompt: str, config: Dict[str, Any]) -> Tuple[str, Dict[str, int]]:
        generation_config = self._genai.GenerationConfig(
            temperature=config.get("temperature", 0.1),
            max_output_tokens=config.get("max_output_tokens", 4096),
        )
        try:
            response = self.model.generate_content(
                prompt,
                generation_config=generation_config,
                safety_settings=config.get("safety_settings", []),
            )
            if not response.parts:
                raise RuntimeError(
                    f"Gemini returned empty/blocked response. Feedback: {response.prompt_feedback}"
                )
            text = response.text.strip()
            try:
                meta = response.usage_metadata
                if meta:
                    self.token_usage["prompt_tokens"]     = meta.prompt_token_count
                    self.token_usage["completion_tokens"] = meta.candidates_token_count
                    self.token_usage["total_tokens"]      = (
                        self.token_usage["prompt_tokens"] + self.token_usage["completion_tokens"]
                    )
            except Exception as exc:
                logging.warning("Could not read Gemini token usage: %s", exc)
            return text, self.token_usage
        except Exception as exc:
            logging.error("Gemini API error: %s", exc)
            raise


# ── OpenAI ────────────────────────────────────────────────────────────────────

class OpenAIProvider(LLMProvider):
    def __init__(self, api_key: str, model_name: str, base_url: Optional[str] = None):
        super().__init__(api_key, model_name, base_url)
        try:
            from openai import OpenAI
        except ImportError:
            raise ImportError(
                "openai not installed. Run: pip install openai"
            )
        self.client = OpenAI(api_key=api_key, base_url=base_url or None)
        logging.info("Initialized OpenAI provider. Model: %s", self.model_name)

    def generate_content(self, prompt: str, config: Dict[str, Any]) -> Tuple[str, Dict[str, int]]:
        try:
            response = self.client.chat.completions.create(
                model=self.model_name,
                messages=[{"role": "user", "content": prompt}],
                temperature=config.get("temperature", 0.1),
                max_tokens=config.get("max_output_tokens", 4096),
            )
            text = response.choices[0].message.content.strip()
            if response.usage:
                self.token_usage["prompt_tokens"]     = response.usage.prompt_tokens
                self.token_usage["completion_tokens"] = response.usage.completion_tokens
                self.token_usage["total_tokens"]      = response.usage.total_tokens
            return text, self.token_usage
        except Exception as exc:
            logging.error("OpenAI API error: %s", exc)
            raise


# ── Claude (Anthropic) ────────────────────────────────────────────────────────

class ClaudeProvider(LLMProvider):
    def __init__(self, api_key: str, model_name: str, base_url: Optional[str] = None):
        super().__init__(api_key, model_name, base_url)
        try:
            import anthropic
        except ImportError:
            raise ImportError(
                "anthropic not installed. Run: pip install anthropic"
            )
        self.client = anthropic.Anthropic(api_key=api_key)
        logging.info("Initialized Claude provider. Model: %s", self.model_name)

    def generate_content(self, prompt: str, config: Dict[str, Any]) -> Tuple[str, Dict[str, int]]:
        try:
            import anthropic
            message = self.client.messages.create(
                model=self.model_name,
                max_tokens=config.get("max_output_tokens", 4096),
                messages=[{"role": "user", "content": prompt}],
                temperature=config.get("temperature", 0.1),
            )
            text = message.content[0].text.strip()
            self.token_usage["prompt_tokens"]     = message.usage.input_tokens
            self.token_usage["completion_tokens"] = message.usage.output_tokens
            self.token_usage["total_tokens"]      = (
                message.usage.input_tokens + message.usage.output_tokens
            )
            return text, self.token_usage
        except Exception as exc:
            logging.error("Claude API error: %s", exc)
            raise


# ── Factory ───────────────────────────────────────────────────────────────────

_GEMINI_DEFAULT_MODEL = "gemini-1.5-pro-latest"
_OPENAI_DEFAULT_MODEL = "gpt-4o"
_CLAUDE_DEFAULT_MODEL = "claude-sonnet-4-6"


def get_llm_provider(config_obj: Any) -> LLMProvider:
    """Returns the appropriate LLMProvider based on config."""
    api_key    = config_obj.LLM_API_KEY
    model_name = config_obj.LLM_MODEL
    base_url   = config_obj.LLM_BASE_URL

    if not api_key:
        raise ValueError(
            "LLM_API_KEY is not set. Add it to your .env file."
        )

    provider_type   = os.environ.get("LLM_PROVIDER", "").lower()
    normalized_model = (model_name or "").lower()

    if provider_type in ("openai",) or "gpt" in normalized_model:
        logging.info("Selected OpenAI provider. Model: %s", model_name or _OPENAI_DEFAULT_MODEL)
        return OpenAIProvider(
            api_key=api_key,
            model_name=model_name or _OPENAI_DEFAULT_MODEL,
            base_url=base_url,
        )

    if provider_type in ("claude", "anthropic") or "claude" in normalized_model:
        logging.info("Selected Claude provider. Model: %s", model_name or _CLAUDE_DEFAULT_MODEL)
        return ClaudeProvider(
            api_key=api_key,
            model_name=model_name or _CLAUDE_DEFAULT_MODEL,
            base_url=base_url,
        )

    if (
        provider_type == "gemini"
        or (base_url and "gemini" in base_url.lower())
        or "gemini" in normalized_model
    ):
        logging.info("Selected Gemini provider. Model: %s", model_name or _GEMINI_DEFAULT_MODEL)
        return GeminiProvider(
            api_key=api_key,
            model_name=model_name or _GEMINI_DEFAULT_MODEL,
            base_url=base_url,
        )

    raise NotImplementedError(
        f"Unrecognized LLM provider. Set LLM_PROVIDER to 'gemini', 'openai', or 'claude'. "
        f"Got: provider='{provider_type}', model='{model_name}'."
    )
