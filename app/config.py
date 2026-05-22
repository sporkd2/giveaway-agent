"""Load runtime config: env settings, the selected team yaml, and the profile."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

import yaml

CONFIG_DIR = Path(os.environ.get("CONFIG_DIR", "config"))
DATA_DIR = Path(os.environ.get("DATA_DIR", "data"))


@dataclass
class Settings:
    team: str
    anthropic_api_key: str
    anthropic_model: str
    telegram_bot_token: str
    telegram_chat_id: str
    poll_interval_minutes: int
    log_level: str
    team_config: dict = field(default_factory=dict)
    profile: dict = field(default_factory=dict)

    @property
    def display_name(self) -> str:
        return self.team_config.get("display_name", self.team)


def _load_yaml(path: Path) -> dict:
    if not path.exists():
        raise FileNotFoundError(f"Expected config file not found: {path}")
    with path.open("r", encoding="utf-8") as fh:
        return yaml.safe_load(fh) or {}


def load_settings() -> Settings:
    team = os.environ.get("TEAM", "cardinals").strip()
    team_path = CONFIG_DIR / "teams" / f"{team}.yaml"
    team_config = _load_yaml(team_path)

    # profile.yaml is the real one; fall back to the example so smoke tests work.
    profile_path = CONFIG_DIR / "profile.yaml"
    if not profile_path.exists():
        profile_path = CONFIG_DIR / "profile.example.yaml"
    profile = _load_yaml(profile_path)

    return Settings(
        team=team,
        anthropic_api_key=os.environ.get("ANTHROPIC_API_KEY", ""),
        anthropic_model=os.environ.get("ANTHROPIC_MODEL", "claude-sonnet-4-6"),
        telegram_bot_token=os.environ.get("TELEGRAM_BOT_TOKEN", ""),
        telegram_chat_id=os.environ.get("TELEGRAM_CHAT_ID", ""),
        poll_interval_minutes=int(os.environ.get("POLL_INTERVAL_MINUTES", "30")),
        log_level=os.environ.get("LOG_LEVEL", "INFO"),
        team_config=team_config,
        profile=profile,
    )
