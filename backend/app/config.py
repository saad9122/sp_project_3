from pathlib import Path

from dotenv import load_dotenv
from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BACKEND_DIR / ".env")  # into the environment, because LangSmith looks for its settings there


class Settings(BaseSettings):
    model_config = SettingsConfigDict(extra="ignore")

    openrouter_api_key: SecretStr = SecretStr("")
    openrouter_model: str = "nvidia/nemotron-3.5-super-vl:free"
    database_url: SecretStr = SecretStr("")
    app_password: SecretStr = SecretStr("")
    demo_model: bool = False  # use the scripted model instead of OpenRouter
    max_steps: int = 8


settings = Settings()
