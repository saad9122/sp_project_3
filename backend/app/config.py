from pathlib import Path
from typing import Literal

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=BACKEND_DIR / ".env", extra="ignore")

    checkpointer: Literal["postgres", "redis"] = "redis"
    database_url: SecretStr = SecretStr("")
    store_path: Path = BACKEND_DIR / "data" / "store.db"
    table_prefix: str = "desk_"  # for the shop's tables in Neon


settings = Settings()
