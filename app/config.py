from functools import lru_cache

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    bot_token: str = Field("", alias="BOT_TOKEN")
    database_url: str = Field(..., alias="DATABASE_URL")
    admin_telegram_ids: list[int] = Field(default_factory=list, alias="ADMIN_TELEGRAM_IDS")
    log_level: str = Field("INFO", alias="LOG_LEVEL")
    cancel_free_hours_before_start: int = Field(24, alias="CANCEL_FREE_HOURS_BEFORE_START")
    waitlist_offer_hours: int = Field(2, alias="WAITLIST_OFFER_HOURS")
    telegram_proxy: str | None = Field(None, alias="TELEGRAM_PROXY")
    telegram_request_timeout: float = Field(120.0, alias="TELEGRAM_REQUEST_TIMEOUT")

    rating_points_shift: int = Field(50, alias="RATING_POINTS_SHIFT")
    rating_points_checkin: int = Field(50, alias="RATING_POINTS_CHECKIN")
    rating_points_help_request: int = Field(30, alias="RATING_POINTS_HELP_REQUEST")
    rating_points_help_review_helper: int = Field(20, alias="RATING_POINTS_HELP_REVIEW_HELPER")
    rating_points_help_review_author: int = Field(10, alias="RATING_POINTS_HELP_REVIEW_AUTHOR")
    rating_points_shift_survey: int = Field(5, alias="RATING_POINTS_SHIFT_SURVEY")
    shift_survey_delay_seconds: int = Field(3600, alias="SHIFT_SURVEY_DELAY_SECONDS")
    coord_checkin_code_length: int = Field(6, alias="COORD_CHECKIN_CODE_LENGTH")
    slots_near_radius_km: float = Field(5.0, alias="SLOTS_NEAR_RADIUS_KM")
    support_contact: str = Field(
        "Свяжитесь с координатором вашей организации.",
        alias="SUPPORT_CONTACT",
    )
    @field_validator("telegram_proxy", mode="before")
    @classmethod
    def empty_proxy_to_none(cls, v: str | None) -> str | None:
        if v is None or (isinstance(v, str) and not v.strip()):
            return None
        return v.strip()

    @field_validator("admin_telegram_ids", mode="before")
    @classmethod
    def parse_admins(cls, v: str | list[int] | int | None) -> list[int]:
        if v is None or v == "":
            return []
        if isinstance(v, list):
            return [int(x) for x in v]
        if isinstance(v, int):
            return [v]
        return [int(x.strip()) for x in str(v).split(",") if x.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
