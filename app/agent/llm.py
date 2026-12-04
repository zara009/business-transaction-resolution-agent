"""Local open-source LLM client wrapper using LangChain (Ollama / OpenAI-compatible)."""

from __future__ import annotations

import json
import urllib.request
from functools import lru_cache
from typing import Optional, Type, TypeVar

from langchain_openai import ChatOpenAI
from pydantic import BaseModel

from app.config import settings

T = TypeVar("T", bound=BaseModel)


def is_ollama_available() -> bool:
    """Quickly probe local Ollama / OpenAI-compatible endpoint without blocking."""
    if settings.llm_provider == "local_nlp":
        return False
    url = settings.ollama_base_url.rstrip("/") + "/models"
    try:
        req = urllib.request.Request(url, method="GET")
        with urllib.request.urlopen(req, timeout=1.0) as resp:
            return resp.status == 200
    except Exception:
        return False


def get_local_llm(temperature: float = 0.0) -> Optional[ChatOpenAI]:
    """Return a LangChain ChatOpenAI client targeting local Ollama if available."""
    if settings.llm_provider == "local_nlp":
        return None
    if settings.llm_provider == "auto" and not is_ollama_available():
        return None
    return ChatOpenAI(
        model=settings.ollama_model,
        base_url=settings.ollama_base_url,
        api_key="ollama",
        temperature=temperature,
        timeout=settings.llm_timeout_seconds,
        max_retries=1,
    )


def invoke_structured_llm(
    system_prompt: str,
    user_prompt: str,
    schema: Type[T],
) -> Optional[T]:
    """Invoke local open-source LLM with structured output; returns None if offline or parsing fails."""
    llm = get_local_llm(temperature=0.0)
    if llm is None:
        return None
    try:
        structured = llm.with_structured_output(schema)
        return structured.invoke(
            [
                ("system", system_prompt),
                ("human", user_prompt),
            ]
        )
    except Exception:
        # Fallback: ask for JSON directly in case the local model lacks tool-calling support
        try:
            resp = llm.invoke(
                [
                    (
                        "system",
                        system_prompt
                        + "\nReturn ONLY valid JSON matching the schema keys: "
                        + ", ".join(schema.model_fields.keys()),
                    ),
                    ("human", user_prompt),
                ]
            )
            raw = str(resp.content).strip()
            start = raw.find("{")
            end = raw.rfind("}")
            if start != -1 and end != -1:
                data = json.loads(raw[start : end + 1])
                return schema.model_validate(data)
        except Exception:
            return None
    return None


def invoke_text_llm(system_prompt: str, user_prompt: str) -> Optional[str]:
    """Invoke local open-source LLM for plain-text reasoning or bilingual drafting."""
    llm = get_local_llm(temperature=0.1)
    if llm is None:
        return None
    try:
        resp = llm.invoke(
            [
                ("system", system_prompt),
                ("human", user_prompt),
            ]
        )
        content = str(resp.content).strip()
        return content or None
    except Exception:
        return None
