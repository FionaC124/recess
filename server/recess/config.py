"""Settings, read from environment variables."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

GOOGLE_SCOPES = [
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/calendar.events",
    "https://www.googleapis.com/auth/contacts.readonly",
]

# Event platforms whose emails are read wherever they land in Gmail.
EVENT_PLATFORM_SENDERS = [
    "lu.ma", "luma.com", "eventbrite.com", "partiful.com", "dice.fm",
    "meetup.com", "ticketmaster.com", "axs.com", "resy.com", "posh.vip",
    "seetickets.us", "songkick.com", "bandsintown.com",
]


@dataclass(frozen=True)
class Settings:
    home: Path
    model: str
    user_id: str

    @property
    def db_path(self) -> Path:
        return self.home / "recess.db"

    @property
    def client_secrets_path(self) -> Path:
        return self.home / "credentials.json"

    @property
    def token_path(self) -> Path:
        return self.home / "token.json"


def load_settings() -> Settings:
    home = Path(os.environ.get("RECESS_HOME", Path.home() / ".recess")).expanduser()
    home.mkdir(parents=True, exist_ok=True)
    return Settings(
        home=home,
        model=os.environ.get("RECESS_MODEL", "claude-opus-5-5"),
        user_id=os.environ.get("RECESS_USER", "local"),
    )


def gmail_query(days: int) -> str:
    """Zero-setup Gmail search: the Promotions tab plus known event platforms anywhere."""
    senders = " OR ".join(EVENT_PLATFORM_SENDERS)
    return f"newer_than:{days}d (category:promotions OR from:({senders}))"
