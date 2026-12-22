# backend/app/agent/llm.py
from __future__ import annotations

import asyncio
import json
import re
from dataclasses import dataclass
from typing import Any

from google import genai
from google.genai import types as genai_types
from openai import AsyncOpenAI

from app.config import get_settings

# Blended commercial API rate (USD -> INR at ₹85/USD): ~$0.10/1M in, ~$0.40/1M out
INR_PER_1K_PROMPT_TOKENS = 0.0085
INR_PER_1K_COMPLETION_TOKENS = 0.0340


@dataclass
class LLMResult:
    data: dict[str, Any]
    provider: str
    model: str
    prompt_tokens: int
    completion_tokens: int
    estimated_cost_inr: float


def _extract_json(raw: str) -> dict[str, Any]:
    text = (raw or "").strip()
    if not text:
        raise ValueError("Empty LLM response")
    # Strip markdown fences if present
    text = re.sub(r"^```(?:json)?\s*", "", text)
    text = re.sub(r"\s*```$", "", text)
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        start = text.find("{")
        end = text.rfind("}")
        if start != -1 and end != -1 and end > start:
            return json.loads(text[start : end + 1])
        raise


def _estimate_inr(prompt_tokens: int, completion_tokens: int) -> float:
    return round(
        (prompt_tokens / 1000.0) * INR_PER_1K_PROMPT_TOKENS
        + (completion_tokens / 1000.0) * INR_PER_1K_COMPLETION_TOKENS,
        6,
    )


class LLMRouter:
    """
    Provider-agnostic async LLM client for structured JSON extraction + reply generation.
    Primary: Google Gemini (best Hindi/Tamil/Hinglish).
    Fallback: Groq Open-Weight models on 429/5xx.
    """

    def __init__(self) -> None:
        settings = get_settings()
        self.gemini_api_key = settings.gemini_api_key.strip()
        self.gemini_model = settings.gemini_model.strip()
        self.groq_api_key = settings.groq_api_key.strip()
        self.groq_models = settings.groq_model_list

        self._gemini = genai.Client(api_key=self.gemini_api_key) if self.gemini_api_key else None
        self._groq = (
            AsyncOpenAI(api_key=self.groq_api_key, base_url="https://api.groq.com/openai/v1")
            if self.groq_api_key
            else None
        )

    async def _call_gemini(self, system_prompt: str, user_prompt: str) -> LLMResult:
        if not self._gemini:
            raise RuntimeError("Gemini not configured")

        def _sync_call():
            return self._gemini.models.generate_content(
                model=self.gemini_model,
                contents=user_prompt,
                config=genai_types.GenerateContentConfig(
                    system_instruction=system_prompt,
                    temperature=0.1,
                    max_output_tokens=600,
                    response_mime_type="application/json",
                ),
            )

        resp = await asyncio.to_thread(_sync_call)
        parsed = _extract_json(resp.text or "")
        usage = getattr(resp, "usage_metadata", None)
        p_tok = int(getattr(usage, "prompt_token_count", 0) or 0)
        c_tok = int(getattr(usage, "candidates_token_count", 0) or 0)
        return LLMResult(
            data=parsed,
            provider="gemini",
            model=self.gemini_model,
            prompt_tokens=p_tok,
            completion_tokens=c_tok,
            estimated_cost_inr=_estimate_inr(p_tok, c_tok),
        )

    async def _call_groq(self, model: str, system_prompt: str, user_prompt: str) -> LLMResult:
        if not self._groq:
            raise RuntimeError("Groq not configured")

        kwargs: dict[str, Any] = {
            "model": model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": 0.1,
            "max_tokens": 700,
            "response_format": {"type": "json_object"},
        }
        # Groq reasoning models consume output tokens unless reasoning_effort is low
        if "gpt-oss" in model or "qwen3" in model:
            kwargs["extra_body"] = {"reasoning_effort": "low"}

        resp = await self._groq.chat.completions.create(**kwargs)
        content = resp.choices[0].message.content or ""
        parsed = _extract_json(content)
        usage = resp.usage
        p_tok = int(getattr(usage, "prompt_tokens", 0) or 0)
        c_tok = int(getattr(usage, "completion_tokens", 0) or 0)
        return LLMResult(
            data=parsed,
            provider="groq",
            model=model,
            prompt_tokens=p_tok,
            completion_tokens=c_tok,
            estimated_cost_inr=_estimate_inr(p_tok, c_tok),
        )

    async def generate_json(self, system_prompt: str, user_prompt: str) -> LLMResult:
        errors: list[str] = []

        if self._gemini:
            try:
                return await self._call_gemini(system_prompt, user_prompt)
            except Exception as exc:
                errors.append(f"gemini({self.gemini_model}): {exc}")

        if self._groq:
            for model in self.groq_models:
                try:
                    return await self._call_groq(model, system_prompt, user_prompt)
                except Exception as exc:
                    errors.append(f"groq({model}): {exc}")

        raise RuntimeError("All LLM providers failed: " + " | ".join(errors))