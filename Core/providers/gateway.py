"""
Model Provider Gateway
Coordinates the free high-end multi-provider swarm with automated quota failover,
cooldown tracking, and context preservation across limits.
"""

import os
import re
import json
import time
import threading
from concurrent.futures import Future
import requests
from typing import List, Dict, Optional, Any

from .base import BaseProvider, ProviderResponse
from .tracker import QuotaTracker
from Core.security import get_secret


class OpenAiCompatibleProvider(BaseProvider):
    """Generic provider for OpenAI-compatible REST endpoints (NVIDIA NIM, OpenRouter, Groq, etc.)."""
    def __init__(self, name: str, base_url: str, api_key_env: str, default_model: str):
        super().__init__(name=name, default_model=default_model)
        self.base_url = base_url.rstrip("/")
        self.api_key_env = api_key_env

    def complete(
        self,
        messages: List[Dict[str, str]],
        temperature: float = 0.2,
        tools: Optional[List[Dict[str, Any]]] = None,
        model: Optional[str] = None,
        *, timeout: Optional[float] = None, max_output_tokens: Optional[int] = None,
    ) -> ProviderResponse:
        api_key = get_secret(self.api_key_env)
        if not api_key:
            raise RuntimeError(f"Missing API key for provider {self.name} ({self.api_key_env})")

        use_model = model or self.default_model
        payload: Dict[str, Any] = {
            "model": use_model,
            "messages": messages,
            "temperature": temperature,
        }
        if max_output_tokens is not None:
            payload["max_completion_tokens"] = max_output_tokens
            if self.name.startswith("groq") and use_model == "qwen/qwen3.8-27b":
                payload["reasoning_effort"] = "none"
        if tools:
            payload["tools"] = tools

        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json"
        }

        url = f"{self.base_url}/chat/completions"
        response = requests.post(url, json=payload, headers=headers, timeout=45 if timeout is None else timeout)
        
        if response.status_code in (429, 402, 503):
            error=RuntimeError(f"HTTP {response.status_code}: Provider {self.name} rate limit or quota exceeded")
            wait=response.headers.get("retry-after")
            if isinstance(wait,str) and wait.isdigit():
                error.retry_after=max(1,int(wait))
            raise error
        
        response.raise_for_status()
        data = response.json()
        
        choice = data["choices"][0]
        content = choice["message"].get("content") or ""
        tool_calls = choice["message"].get("tool_calls")
        usage = data.get("usage", {})

        return ProviderResponse(
            content=content,
            model=data.get("model", use_model),
            provider=self.name,
            usage=usage,
            raw_response=data,
            tool_calls=tool_calls
        )


class GeminiDirectProvider(BaseProvider):
    """Google Gemini Direct API (AI Studio)."""
    def __init__(self, name: str = "gemini_direct", default_model: str = "gemini-2.5-flash"):
        super().__init__(name=name, default_model=default_model)

    def complete(
        self,
        messages: List[Dict[str, str]],
        temperature: float = 0.2,
        tools: Optional[List[Dict[str, Any]]] = None,
        model: Optional[str] = None,
        *, timeout: Optional[float] = None, max_output_tokens: Optional[int] = None,
    ) -> ProviderResponse:
        api_key = get_secret("GEMINI_API_KEY")
        if not api_key:
            raise RuntimeError("Missing GEMINI_API_KEY for GeminiDirectProvider")

        use_model = model or self.default_model
        # Convert standard OpenAI messages to Gemini contents format
        contents = []
        system_instruction = None

        for msg in messages:
            role = msg.get("role", "user")
            content = msg.get("content", "")
            if role == "system":
                system_instruction = {"parts": [{"text": content}]}
            elif role == "assistant":
                contents.append({"role": "model", "parts": [{"text": content}]})
            else:
                contents.append({"role": "user", "parts": [{"text": content}]})

        url = f"https://generativelanguage.googleapis.com/v1beta/models/{use_model}:generateContent?key={api_key}"
        payload: Dict[str, Any] = {
            "contents": contents,
            "generationConfig": {
                "temperature": temperature
            }
        }
        if max_output_tokens is not None:
            payload["generationConfig"]["maxOutputTokens"] = max_output_tokens
        if tools:
            declarations = [entry["function"] for entry in tools]
            payload["tools"] = [{"functionDeclarations":declarations}]
        if system_instruction:
            payload["systemInstruction"] = system_instruction

        headers = {"Content-Type": "application/json"}
        response = requests.post(url, json=payload, headers=headers, timeout=45 if timeout is None else timeout)

        if response.status_code in (429, 402, 503):
            raise RuntimeError(f"HTTP {response.status_code}: Gemini quota exceeded ({response.text[:200]})")

        response.raise_for_status()
        data = response.json()

        calls = []
        try:
            candidate = data["candidates"][0]
            parts = candidate["content"]["parts"]
            content = "".join(part.get("text", "") for part in parts if not part.get("thought"))
            for part in parts:
                if "functionCall" in part:
                    fn = part["functionCall"]
                    calls.append({"type":"function","function":{"name":fn.get("name"),"arguments":fn.get("args",{})}})
        except (KeyError, IndexError):
            content = ""

        usage = data.get("usageMetadata", {})

        return ProviderResponse(
            content=content,
            model=use_model,
            provider=self.name,
            usage=usage,
            raw_response=data, tool_calls=calls or None
        )


_slots = threading.BoundedSemaphore(6)


def _complete_with_deadline(provider, **kwargs):
    """Network read timeouts reset on keepalives. Bound total caller wait too."""
    timeout = kwargs.get("timeout")
    if not timeout:
        return provider.complete(**kwargs)
    if not _slots.acquire(blocking=False):
        raise requests.Timeout("Provider capacity exhausted")
    result = Future()

    def request():
        try:
            result.set_result(provider.complete(**kwargs))
        except Exception as exc:
            result.set_exception(exc)
        finally:
            _slots.release()

    threading.Thread(target=request, daemon=True, name="friday-provider").start()
    try:
        return result.result(timeout=timeout)
    except TimeoutError as exc:
        raise requests.Timeout("Provider exceeded its time budget") from exc


class ModelProviderGateway:
    """
    Gateway that manages provider failover pools for different capability tiers.
    Preserves exact messages array across rotations.
    """
    def __init__(self, quota_tracker: Optional[QuotaTracker] = None):
        self.tracker = quota_tracker or QuotaTracker()
        self._providers: Dict[str, List[BaseProvider]] = {
            "fast": [],
            "complex": [],
            "vision": []
        }

    def register_provider(self, tier: str, provider: BaseProvider) -> None:
        if tier not in self._providers:
            self._providers[tier] = []
        self._providers[tier].append(provider)

    def complete(
        self,
        tier: str,
        messages: List[Dict[str, str]],
        temperature: float = 0.2,
        tools: Optional[List[Dict[str, Any]]] = None,
        model: Optional[str] = None,
        *, timeout: Optional[float] = None, max_output_tokens: Optional[int] = None,
    ) -> ProviderResponse:
        providers = self._providers.get(tier, [])
        if not providers:
            raise RuntimeError(f"No providers configured for tier '{tier}'")

        options = {}
        if timeout is not None:
            options["timeout"] = timeout
        if max_output_tokens is not None:
            options["max_output_tokens"] = max_output_tokens
        last_error = None
        attempted = 0

        deadline = time.monotonic() + timeout if timeout else None
        for provider in providers:
            if deadline:
                remaining = deadline - time.monotonic()
                if remaining < 0.15:
                    break
                options["timeout"] = min(remaining,8.0)
            if self.tracker.is_cooling_down(provider.name):
                continue

            attempted += 1
            try:
                response = _complete_with_deadline(provider,
                    messages=messages,
                    temperature=temperature,
                    tools=tools,
                    model=model,
                    **options,
                )
                self.tracker.record_success(provider.name)
                return response
            except Exception as e:
                err_str = str(e)
                status_code = None
                match = re.search(r'HTTP\s*(\d{3})', err_str)
                if match:
                    status_code = int(match.group(1))

                # If rate limit (429) or payment error (402) or overloaded (503), put provider on cooldown
                if isinstance(e,requests.Timeout):
                    self.tracker.record_failure(provider.name,custom_cooldown=30)
                elif status_code in (429, 402, 503) or "quota" in err_str.lower() or "rate limit" in err_str.lower():
                    self.tracker.record_failure(provider.name, status_code=status_code,custom_cooldown=getattr(e,"retry_after",None))

                last_error = e

        # If all available providers were cooling down, force try the one with the shortest remaining cooldown
        if attempted == 0 and (not deadline or deadline > time.monotonic()):
            best_provider = min(providers, key=lambda p: self.tracker.get_remaining_cooldown(p.name))
            try:
                response = _complete_with_deadline(best_provider,
                    messages=messages,
                    temperature=temperature,
                    tools=tools,
                    model=model,
                    **options,
                )
                self.tracker.record_success(best_provider.name)
                return response
            except Exception as e:
                last_error = e

        raise RuntimeError(f"All providers in tier '{tier}' failed. Last error: {last_error}")


def _build_default_gateway() -> ModelProviderGateway:
    tracker = QuotaTracker(default_cooldown_seconds=60.0)
    gw = ModelProviderGateway(quota_tracker=tracker)

    # 1. Groq Provider
    groq_provider = OpenAiCompatibleProvider(
        name="groq",
        base_url="https://api.groq.com/openai/v1",
        api_key_env="GROQ_API_KEY",
        default_model=os.getenv("GROQ_COMPLEX_MODEL", os.getenv("GROQ_MODEL", "qwen/qwen3.8-27b"))
    )

    # 2. Gemini Direct Provider
    gemini_provider = GeminiDirectProvider(
        name="gemini_direct",
        default_model=os.getenv("GEMINI_MODEL","gemini-3.1-flash-lite")
    )

    # 3. NVIDIA NIM Provider
    nim_provider = OpenAiCompatibleProvider(
        name="nvidia_nim",
        base_url="https://integrate.api.nvidia.com/v1",
        api_key_env="NIM_API_KEY",
        default_model="meta/llama-3.3-70b-instruct"
    )

    # 4. OpenRouter Free Provider
    openrouter_provider = OpenAiCompatibleProvider(
        name="openrouter_free",
        base_url="https://openrouter.ai/api/v1",
        api_key_env="OPENROUTER_API_KEY",
        default_model=os.getenv("OPENROUTER_FREE_MODEL","openrouter/free")
    )

    # Register in priority order
    # Keep separate cooldowns for models with independent request limits.
    def alternate_groq(model):
        return OpenAiCompatibleProvider(name="groq_"+model.rsplit("/",1)[-1],
            base_url=groq_provider.base_url,api_key_env="GROQ_API_KEY",default_model=model)

    gw.register_provider("complex", alternate_groq("openai/gpt-oss-120b"))
    gw.register_provider("complex", alternate_groq("openai/gpt-oss-20b"))
    gw.register_provider("complex", groq_provider)
    gw.register_provider("complex", gemini_provider)
    gw.register_provider("complex", nim_provider)
    gw.register_provider("complex", openrouter_provider)

    # Fast tier
    fast_groq = OpenAiCompatibleProvider(
        name="groq_fast",
        base_url="https://api.groq.com/openai/v1",
        api_key_env="GROQ_API_KEY",
        default_model=os.getenv("GROQ_MODEL", "qwen/qwen3.8-27b")
    )
    gw.register_provider("fast", fast_groq)
    gw.register_provider("fast", alternate_groq("openai/gpt-oss-20b"))
    gw.register_provider("fast", gemini_provider)

    # Vision tier: Gemini Direct -> OpenRouter / Groq
    gw.register_provider("vision", gemini_provider)

    return gw

default_gateway = _build_default_gateway()

