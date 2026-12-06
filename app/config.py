"""Application configuration for the Business Transaction Resolution Agent."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


@dataclass(frozen=True)
class Settings:
    base_dir: Path = BASE_DIR
    data_dir: Path = BASE_DIR / "data"
    upload_dir: Path = Path(os.getenv("UPLOAD_DIR") or str(BASE_DIR / "data" / "uploads"))
    sample_dir: Path = BASE_DIR / "sample_data"
    database_url: str = os.getenv("DATABASE_URL") or f"sqlite:///{(BASE_DIR / 'data' / 'resolution_agent.db').as_posix()}"

    # Superlinked Inference Engine (SIE) settings
    sie_base_url: str = os.getenv("SIE_BASE_URL", "https://api.superlinked.com").rstrip("/")
    sie_api_key: str = os.getenv("SIE_API_KEY", "").strip()
    sie_encode_model: str = os.getenv("SIE_ENCODE_MODEL", "BAAI/bge-m3")
    sie_score_model: str = os.getenv("SIE_SCORE_MODEL", "tencent/R3-rerank-0.6b")
    sie_extract_model: str = os.getenv("SIE_EXTRACT_MODEL", "fastino/gliner2-large-v1")
    sie_classify_model: str = os.getenv("SIE_CLASSIFY_MODEL", "fastino/GLiNER2.5-Decide")
    sie_guard_model: str = os.getenv("SIE_GUARD_MODEL", "fastino/gliguard-LLMGuardrails-300M")
    sie_audio_model: str = os.getenv("SIE_AUDIO_MODEL", "openai/whisper-large-v3-turbo")
    sie_vision_model: str = os.getenv("SIE_VISION_MODEL", "Qwen/Qwen3.5-4B")
    sie_timeout_seconds: float = float(os.getenv("SIE_TIMEOUT_SECONDS", "10"))

    # Local open-source LLM settings (Ollama / OpenAI-compatible local server)
    llm_provider: str = os.getenv("LLM_PROVIDER", "auto").lower()
    ollama_base_url: str = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434/v1")
    ollama_model: str = os.getenv("OLLAMA_MODEL", "qwen2.5:3b")
    ollama_embed_model: str = os.getenv("OLLAMA_EMBED_MODEL", "nomic-embed-text")
    llm_timeout_seconds: float = float(os.getenv("LLM_TIMEOUT_SECONDS", "12"))

    # Safety & confidence thresholds
    ocr_min_readability_score: float = float(os.getenv("OCR_MIN_READABILITY_SCORE", "0.45"))
    match_auto_confidence: float = float(os.getenv("MATCH_AUTO_CONFIDENCE", "0.72"))
    match_clarify_threshold: float = float(os.getenv("MATCH_CLARIFY_THRESHOLD", "0.50"))
    # All financial commitments require human approval by default (0.0)
    auto_approve_max_inr: float = float(os.getenv("AUTO_APPROVE_MAX_INR", "0.0"))


settings = Settings()
settings.data_dir.mkdir(parents=True, exist_ok=True)
settings.upload_dir.mkdir(parents=True, exist_ok=True)
