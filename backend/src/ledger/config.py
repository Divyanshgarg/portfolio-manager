from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_env: str = "dev"
    database_url: str = "postgresql+psycopg://ledger:change-me-locally@localhost:5432/ledger"
    # No env prefix, so the env var is IMPORT_BACKFILL.
    import_backfill: bool = True


settings = Settings()
