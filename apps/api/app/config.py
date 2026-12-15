from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_PARENTS = Path(__file__).resolve().parents
REPO_ROOT = _PARENTS[3] if len(_PARENTS) > 3 else _PARENTS[1]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(str(REPO_ROOT / ".env"), ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Runtime
    env: Literal["development", "staging", "production"] = "development"
    # TODO(pre-release): Remove DEV_DISABLE_INIT_DATA_EXPIRY before release (only honored in ENV=development).
    dev_disable_init_data_expiry: bool = False
    app_base_url: str = "http://localhost:5173"
    cors_origins: str = "http://localhost:5173"
    jwt_secret: str = "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"
    jwt_ttl_seconds: int = 7200

    # Database
    database_url: str = (
        "postgresql+psycopg://stampingbot:stampingbot_dev_password@localhost:5432/stampingbot"
    )
    direct_database_url: str = (
        "postgresql+psycopg://stampingbot:stampingbot_dev_password@localhost:5432/stampingbot"
    )

    # Telegram
    telegram_bot_token: str = "123456789:DEV_TEST_BOT_TOKEN_REPLACE_ME"
    telegram_bot_username: str = "CafeStampBot"
    telegram_webhook_secret: str = "dev_webhook_secret_replace_me"
    platform_admin_telegram_ids: str = ""

    # NTAG 424 DNA & Key Management
    sdm_meta_keys_json: str = '{"v1":"00112233445566778899AABBCCDDEEFF"}'
    kek_keys_json: str = (
        '{"1":"0123456789ABCDEF0123456789ABCDEF0123456789ABCDEF0123456789ABCDEF"}'
    )
    active_kek_version: int = 1

    @field_validator("sdm_meta_keys_json")
    @classmethod
    def _validate_sdm_meta_keys(cls, v: str) -> str:
        raw = json.loads(v)
        if not isinstance(raw, dict) or not raw:
            raise ValueError("SDM_META_KEYS_JSON must be a non-empty JSON object")
        for ver, hex_key in raw.items():
            key_bytes = bytes.fromhex(hex_key)
            if len(key_bytes) != 16:
                raise ValueError(f"SDM meta key '{ver}' must be exactly 16 bytes (32 hex chars)")
        return v

    @field_validator("kek_keys_json")
    @classmethod
    def _validate_kek_keys(cls, v: str) -> str:
        raw = json.loads(v)
        if not isinstance(raw, dict) or not raw:
            raise ValueError("KEK_KEYS_JSON must be a non-empty JSON object")
        for ver, hex_key in raw.items():
            int(ver)
            key_bytes = bytes.fromhex(hex_key)
            if len(key_bytes) != 32:
                raise ValueError(f"KEK key '{ver}' must be exactly 32 bytes (64 hex chars)")
        return v

    @property
    def sdm_meta_keys(self) -> dict[str, bytes]:
        raw: dict[str, str] = json.loads(self.sdm_meta_keys_json)
        return {ver: bytes.fromhex(hex_key) for ver, hex_key in raw.items()}

    @property
    def kek_keys(self) -> dict[int, bytes]:
        raw: dict[str, str] = json.loads(self.kek_keys_json)
        return {int(ver): bytes.fromhex(hex_key) for ver, hex_key in raw.items()}

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def init_data_max_age_seconds(self) -> int | None:
        if self.env == "development" and self.dev_disable_init_data_expiry:
            return None
        return 300

    @property
    def platform_admin_ids(self) -> set[int]:
        return {
            int(part.strip())
            for part in self.platform_admin_telegram_ids.split(",")
            if part.strip()
        }


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
