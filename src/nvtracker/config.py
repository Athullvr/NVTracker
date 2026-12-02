from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_env: str = "development"
    log_level: str = "INFO"
    database_url: str = "postgresql+asyncpg://nvtracker:nvtracker@localhost:5432/nvtracker"
    admin_secret: str = "change-me-in-production"
    api_key_hmac_secret: str = "change-me-in-production"
    inference_provider: str = "mock"
    stripe_secret_key: str = ""
    stripe_mode: str = "test"
    stripe_webhook_secret: str = ""
    stripe_meter_input_tokens: str = "nvtracker_input_tokens"
    stripe_meter_output_tokens: str = "nvtracker_output_tokens"
    stripe_meter_cached_tokens: str = "nvtracker_cached_tokens"


settings = Settings()
