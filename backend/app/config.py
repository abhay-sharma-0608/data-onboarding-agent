from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    gemini_api_key: str = ""
    gemini_model: str = "gemini-helium"
    gemini_url: str = "https://generativelanguage.googleapis.com/v1beta/interactions"
    ollama_url: str = "http://localhost:11434"
    ollama_model: str = "qwen2.5:3b"
    allowed_origins: str = "http://localhost:3000"
    cache_path: str = "cache.sqlite"
    database_path: str = "orders.sqlite"
    turso_database_url: str = ""  # the online database; empty means the local file above
    turso_auth_token: str = ""
    max_upload_mb: int = 5
    # Online limits, counted over 24 hours
    max_import_rows: int = 5000
    visitor_imports: int = 10
    network_imports: int = 30  # one internet connection, so a classroom or office can share it
    daily_rows: int = 50_000  # everyone together
    vercel: bool = False  # Vercel sets VERCEL=1

    @property
    def demo(self) -> bool:
        """Online without a database there is no lasting disk, so imports are checked but never stored."""
        return self.vercel and not self.turso_database_url


settings = Settings()
if settings.vercel:
    settings.cache_path = "/tmp/cache.sqlite"  # the only writable folder there
    settings.max_upload_mb = 4  # Vercel refuses requests over 4.5 MB
