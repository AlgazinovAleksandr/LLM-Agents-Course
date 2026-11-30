"""Small OpenRouter adapter with an explicit budget shared by both agents."""

import os
import time
from dataclasses import dataclass, field

import httpx

VISION = "nvidia/nemotron-3.5-super-vl:free"
SEARCH = "nvidia/nemotron-3-ultra-550b-a55b:free"
BASE_URL = "https://openrouter.ai/api/v1/"


class RunStopped(Exception):
    def __init__(self, status, detail):
        super().__init__(detail)
        self.status = status


@dataclass
class Budget:
    max_attempts: int = 8
    max_tools: int = 6
    max_seconds: float = 240
    start: float = field(default_factory=time.monotonic)
    attempts: int = 0
    tools: int = 0

    def remaining(self):
        remaining = self.max_seconds - (time.monotonic() - self.start)
        if remaining <= 0:
            raise RunStopped("Budget reached", "The run reached its time limit.")
        return remaining

    def attempt(self):
        self.remaining()
        if self.attempts >= self.max_attempts:
            raise RunStopped("Budget reached", "The run reached its model attempt limit.")
        self.attempts += 1

    def tool(self):
        self.remaining()
        if self.tools >= self.max_tools:
            raise RunStopped("Budget reached", "The run reached its tool call limit.")
        self.tools += 1


def configured_keys():
    seen = set()
    keys = []
    for index, name in enumerate(("OPENROUTER_API_KEY", "OPENROUTER_API_KEY_2", "OPENROUTER_API_KEY_3"), 1):
        value = os.getenv(name, "").strip()
        if value and value not in seen:
            keys.append((index, value))
            seen.add(value)
    return keys


class OpenRouter:
    def __init__(self, client, keys, vision=VISION, search=SEARCH, sleep=time.sleep):
        self.client = client
        self.keys = keys
        self.models = {"photo": vision, "search": search}
        self.slot = 0
        self.sleep = sleep

    def complete(self, role, messages, budget, emit, *, purpose="Request model completion", **options):
        if not self.keys:
            raise RunStopped("Configuration error", "Set an OpenRouter key or open Replay.")
        model = self.models[role]
        if not model.endswith(":free"):
            raise RunStopped("Configuration error", "Select an OpenRouter model with the :free suffix.")
        body = {
            "model": model, "messages": messages,
            "provider": {"require_parameters": True},
            "max_tokens": 8192 if role == "search" else 2000,
            **options,
        }
        transient_retry = False
        while self.slot < len(self.keys):
            budget.attempt()
            index, key = self.keys[self.slot]
            headers = {"Authorization": f"Bearer {key}"}
            emit(f"Model call {budget.attempts} · {purpose}", role, f"{model} · Key slot {index}")
            try:
                response = self.client.post("chat/completions", headers=headers, json=body,
                                            timeout=min(120, budget.remaining()))
                payload = response.json()
                error = payload.get("error") or {}
                if response.is_success and not error and payload.get("choices"):
                    choice = payload["choices"][0]
                    message = choice.get("message")
                    if isinstance(message, dict):
                        budget.remaining()
                        if choice.get("finish_reason") == "length":
                            raise RunStopped("Output limit reached", "The model reached its output token limit before finishing.")
                        return message
                code = str(error.get("code", response.status_code))
            except (httpx.RequestError, ValueError, AttributeError):
                response, error, code = None, {}, "503"

            metadata = error.get("metadata") or {}
            if code == "401" and not metadata.get("provider_name"):
                emit("Credential rejected", role, f"OpenRouter rejected key slot {index} on model call {budget.attempts}.")
                self.slot += 1
                continue
            if code == "429" and self._daily_limit(error, headers, budget):
                raise RunStopped("Quota exhausted", "The account's daily free-model quota is exhausted.")
            if code in {"400", "401", "402", "403", "404", "422"}:
                raise RunStopped("Configuration error", f"OpenRouter rejected the request ({code}).")
            if (code == "429" or code.startswith("5")) and not transient_retry:
                delay = self._retry_delay(response)
                if delay >= budget.remaining():
                    raise RunStopped("Budget reached", "The provider retry would exceed the run deadline.")
                transient_retry = True
                emit("Provider retry", role, f"Model call {budget.attempts} did not complete. Retrying in {delay:g} s.")
                self.sleep(delay)
                continue
            raise RunStopped("Provider unavailable", "OpenRouter did not return a usable completion.")
        raise RunStopped("Configuration error", "OpenRouter rejected the configured credentials.")

    def _daily_limit(self, error, headers, budget):
        message = str(error.get("message", "")).casefold()
        if any(word in message for word in ("daily", "per day", "free-models-per-day")):
            return True
        try:
            response = self.client.get("key", headers=headers, timeout=min(3, budget.remaining()))
            counter = response.json().get("data", {}).get("free_model_daily_requests", {})
            return response.is_success and counter.get("remaining") == 0
        except (httpx.RequestError, ValueError, AttributeError):
            return False

    @staticmethod
    def _retry_delay(response):
        if response is not None:
            try:
                return max(0.0, float(response.headers.get("Retry-After", 1)))
            except ValueError:
                pass
        return 1.0
