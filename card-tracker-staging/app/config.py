"""Configuration from environment, with NAS-friendly defaults.

Everything tunable lives here so the design doc's "config knob" promises
(§3 token budget, §5b formula parameters, §4b quiet window) are real.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


def _int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, "") or default)
    except ValueError:
        return default


def _float(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, "") or default)
    except ValueError:
        return default


@dataclass
class Config:
    # Paths
    data_dir: Path = field(default_factory=lambda: Path(os.environ.get("DATA_DIR", "data")))
    db_path: Path | None = None
    screenshots_dir: Path | None = None

    # Quiet window (24h local clock, TZ from container env)
    quiet_start_hour: int = field(default_factory=lambda: _int("QUIET_START_HOUR", 1))
    quiet_end_hour: int = field(default_factory=lambda: _int("QUIET_END_HOUR", 6))

    # Claude brain (headless Claude Code on subscription auth)
    claude_bin: str = field(default_factory=lambda: os.environ.get("CLAUDE_BIN", "claude"))
    claude_model: str = field(default_factory=lambda: os.environ.get("CLAUDE_MODEL", "haiku"))
    brain_mode: str = field(default_factory=lambda: os.environ.get("BRAIN_MODE", "cli"))  # cli | mock
    nightly_llm_token_budget: int = field(
        default_factory=lambda: _int("NIGHTLY_LLM_TOKEN_BUDGET", 300_000)
    )
    titles_per_prompt: int = field(default_factory=lambda: _int("TITLES_PER_PROMPT", 25))
    min_confidence: float = field(default_factory=lambda: _float("MIN_MATCH_CONFIDENCE", 0.8))

    # eBay Browse API (client-credentials)
    ebay_app_id: str = field(default_factory=lambda: os.environ.get("EBAY_APP_ID", ""))
    ebay_cert_id: str = field(default_factory=lambda: os.environ.get("EBAY_CERT_ID", ""))
    ebay_env: str = field(default_factory=lambda: os.environ.get("EBAY_ENV", "production"))

    # Market-value formula (§5b) — pinned defaults, all overridable
    comp_window_days: int = field(default_factory=lambda: _int("COMP_WINDOW_DAYS", 90))
    comp_max: int = field(default_factory=lambda: _int("COMP_MAX", 10))
    comp_min: int = field(default_factory=lambda: _int("COMP_MIN", 3))
    trim_threshold: int = field(default_factory=lambda: _int("TRIM_THRESHOLD", 5))
    stale_max_days: int = field(default_factory=lambda: _int("STALE_MAX_DAYS", 30))

    # Telegram digest (optional — empty disables)
    telegram_token: str = field(default_factory=lambda: os.environ.get("TELEGRAM_BOT_TOKEN", ""))
    telegram_chat_id: str = field(default_factory=lambda: os.environ.get("TELEGRAM_CHAT_ID", ""))

    # Web
    web_port: int = field(default_factory=lambda: _int("WEB_PORT", 8130))

    def __post_init__(self) -> None:
        self.data_dir = Path(self.data_dir)
        if self.db_path is None:
            self.db_path = self.data_dir / "cards.db"
        if self.screenshots_dir is None:
            self.screenshots_dir = self.data_dir / "screenshots"


def load() -> Config:
    return Config()
