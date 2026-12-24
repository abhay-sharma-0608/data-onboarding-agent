"""AI providers. Each takes a prompt and JSON schema and returns parsed JSON."""
import json
import re

import httpx

from .config import settings


class ProviderError(RuntimeError):
    """An AI failure, worded for the user. The app falls back to rules."""


def mask(value: str) -> str:
    """Hide emails and digits before a sample leaves this computer."""
    value = re.sub(r"[^@\s]+@[^@\s]+", "name@example.com", value)
    return re.sub(r"\d", "9", value)


def _post(name: str, url: str, timeout: float, **kwargs) -> dict:
    try:
        r = httpx.post(url, timeout=timeout, **kwargs)
        r.raise_for_status()
        return r.json()
    except httpx.TimeoutException as e:
        raise ProviderError(f"{name} took too long to answer.") from e
    except httpx.HTTPStatusError as e:
        code = e.response.status_code
        if code == 429:
            raise ProviderError(f"{name}'s free limit is used up for now. Try later or use Ollama.") from e
        if code in (400, 401, 403) and name == "Gemini":
            raise ProviderError(f"Gemini rejected the request ({code}). Check GEMINI_API_KEY and GEMINI_MODEL.") from e
        if code == 404 and name == "Ollama":
            raise ProviderError(f"Ollama doesn't have the model. Run: ollama pull {settings.ollama_model}") from e
        raise ProviderError(f"{name} returned an error ({code}).") from e
    except (httpx.HTTPError, ValueError) as e:
        raise ProviderError(f"Could not reach {name}.") from e


def _loads(name: str, text) -> dict:
    try:
        out = json.loads(text)
    except (TypeError, ValueError) as e:
        raise ProviderError(f"{name} did not return valid JSON.") from e
    if not isinstance(out, dict):
        raise ProviderError(f"{name} returned an unexpected answer.")
    return out


class Gemini:
    name, hosted = "gemini", True

    @property
    def model(self) -> str:
        return settings.gemini_model

    def available(self) -> bool:
        return bool(settings.gemini_api_key)

    def ask(self, prompt: str, schema: dict) -> dict:
        data = _post(
            "Gemini", settings.gemini_url, 45,
            headers={"x-goog-api-key": settings.gemini_api_key, "Api-Revision": "2026-05-20"},
            json={
                "model": self.model,
                "input": prompt,
                "store": False,
                "response_format": {"type": "text", "mime_type": "application/json", "schema": schema},
            },
        )
        text = "".join(
            part.get("text", "")
            for step in data.get("steps", []) if step.get("type") == "model_output"
            for part in step.get("content", []) if part.get("type") == "text"
        )
        return _loads("Gemini", text)


class Ollama:
    name, hosted = "ollama", False

    @property
    def model(self) -> str:
        return settings.ollama_model

    def available(self) -> bool:
        try:
            r = httpx.get(f"{settings.ollama_url}/api/tags", timeout=1)
            names = {m["name"] for m in r.json()["models"]}
        except (httpx.HTTPError, ValueError, KeyError, TypeError):
            return False
        return self.model in names or f"{self.model}:latest" in names

    def ask(self, prompt: str, schema: dict) -> dict:
        data = _post(
            "Ollama", f"{settings.ollama_url}/api/chat", 180,
            json={
                "model": self.model,
                "messages": [{"role": "user", "content": prompt}],
                "stream": False,
                "format": schema,
                "options": {"temperature": 0},
            },
        )
        return _loads("Ollama", (data.get("message") or {}).get("content"))


PROVIDERS = {"gemini": Gemini(), "ollama": Ollama()}
