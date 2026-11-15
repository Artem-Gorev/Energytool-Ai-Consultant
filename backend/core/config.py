

import os
import math
from dataclasses import dataclass


def env(name: str, default: str = "") -> str:
    value = os.getenv(name, "").strip()
    return default if not value or value == name else value


def number(name, default, lower, upper, kind=int):
    try:
        value = kind(env(name))
        return max(lower, min(upper, value)) if math.isfinite(value) else default
    except (ValueError, OverflowError):
        return default


@dataclass(frozen=True)
class Config:
    LLM_BASE_URL: str = os.getenv("LLM_BASE_URL", "")
    LLM_API_KEY: str = os.getenv("LLM_API_KEY", "")
    LLM_MODEL: str = os.getenv("LLM_MODEL", "qwen3.8-27b")
    DB_PATH: str = os.getenv("DB_PATH", "energy_bot.db")
    DATA_DIR: str = os.getenv("DATA_DIR", "./data")
    INDEX_PATH: str = os.getenv("INDEX_PATH", "./data/index.faiss")
    CONFIDENCE_THRESHOLD: float = 0.65
    HISTORY_LIMIT: int = 10
