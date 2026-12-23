from functools import lru_cache
from pydantic import ValidationInfo, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql+psycopg://minimind:minimind@localhost:5432/minimind"
    secret_key: str = ""
    app_env: str = "development"
    frontend_url: str = "http://localhost:3000"
    cohere_api_key: str = ""
    cohere_model: str = ""
    embedding_model: str = "sentence-transformers/all-MiniLM-L6-v2"
    similarity_threshold: float = 0.35
    duplicate_similarity_threshold: float = 0.78
    search_dedupe_similarity_threshold: float = 0.94
    memory_max_length: int = 10000
    cookie_secure: bool = False

    @field_validator("secret_key")
    @classmethod
    def require_strong_secret(cls, value: str):
        if len(value) < 32 or value.startswith("replace-with-"):
            raise ValueError("Set SECRET_KEY to a unique random value of at least 32 characters before starting the backend")
        return value

    @field_validator("similarity_threshold", "duplicate_similarity_threshold", "search_dedupe_similarity_threshold")
    @classmethod
    def validate_threshold(cls, value: float):
        if not 0 <= value <= 1:
            raise ValueError("SIMILARITY_THRESHOLD must be between 0 and 1")
        return value

    @field_validator("memory_max_length")
    @classmethod
    def validate_memory_max_length(cls, value: int):
        if not 1 <= value <= 100000:
            raise ValueError("MEMORY_MAX_LENGTH must be between 1 and 100000")
        return value

    @field_validator("cookie_secure")
    @classmethod
    def require_secure_production_cookies(cls, value: bool, info: ValidationInfo):
        if info.data.get("app_env") == "production" and not value:
            raise ValueError("COOKIE_SECURE must be true in production")
        return value


@lru_cache
def get_settings() -> Settings:
    return Settings()
