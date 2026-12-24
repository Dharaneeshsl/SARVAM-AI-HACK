"""Settings, read from the environment or the repo's .env file."""

import os
from dataclasses import dataclass, field
from pathlib import Path
from zoneinfo import ZoneInfo

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / ".env")


def _env(name: str, default: str = ""):
    return field(default_factory=lambda: os.getenv(name, default).strip())


def _int(name: str, default: int):
    return field(default_factory=lambda: int(os.getenv(name) or default))


@dataclass
class Settings:
    sarvam_api_key: str = _env("SARVAM_API_KEY")
    app_password: str = _env("APP_PASSWORD")
    public_url: str = field(default_factory=lambda: os.getenv("PUBLIC_URL", "").strip().rstrip("/"))
    data_dir: Path = field(default_factory=lambda: Path(os.getenv("DATA_DIR") or ROOT / "data"))

    twilio_account_sid: str = _env("TWILIO_ACCOUNT_SID")
    twilio_auth_token: str = _env("TWILIO_AUTH_TOKEN")
    twilio_from_number: str = _env("TWILIO_FROM_NUMBER")

    turn_url: str = _env("TURN_URL")
    turn_username: str = _env("TURN_USERNAME")
    turn_credential: str = _env("TURN_CREDENTIAL")

    allowed_prefixes: str = _env("ALLOWED_PHONE_PREFIXES", "+91")
    call_hour_start: int = _int("CALL_HOUR_START", 9)
    call_hour_end: int = _int("CALL_HOUR_END", 20)
    max_calls_per_day: int = _int("MAX_CALLS_PER_DAY", 20)
    max_call_seconds: int = _int("MAX_CALL_SECONDS", 360)
    approval_timeout: int = _int("APPROVAL_TIMEOUT_SECONDS", 45)
    tz: ZoneInfo = field(default_factory=lambda: ZoneInfo(os.getenv("TIMEZONE") or "Asia/Kolkata"))

    @property
    def phone_ready(self) -> bool:
        return bool(
            self.twilio_account_sid
            and self.twilio_auth_token
            and self.twilio_from_number
            and self.public_url.startswith("https://")
        )
