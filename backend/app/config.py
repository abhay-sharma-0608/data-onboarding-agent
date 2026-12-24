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
    max_upload_mb: int = 5
    vercel: bool = False  # Vercel sets VERCEL=1

    @property
    def demo(self) -> bool:
        """Online there is no sign-in and no lasting disk, so imports are checked but never stored."""
        return self.vercel


settings = Settings()
if settings.demo:
    settings.cache_path = "/tmp/cache.sqlite"  # the only writable folder there
    settings.max_upload_mb = 4  # Vercel refuses requests over 4.5 MB
