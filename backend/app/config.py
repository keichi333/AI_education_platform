from pathlib import Path
from typing import Literal

from pydantic import SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND = Path(__file__).resolve().parents[1]
DEEPSEEK_URL = "https://api.deepseek.com"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(BACKEND.parent / ".env", BACKEND / ".env"),
        env_file_encoding="utf-8-sig",
        extra="ignore",
        hide_input_in_errors=True,
    )

    llm_api_key: SecretStr = SecretStr("")
    deepseek_api_key: SecretStr = SecretStr("")
    llm_base_url: str = DEEPSEEK_URL
    llm_model: str = "deepseek-flash"
    llm_planner_model: str = ""
    llm_dag_thinking: bool = False
    embedding_provider: Literal["local", "openai", "disabled"] = "local"
    embedding_model: str = "BAAI/bge-small-zh-v1.5"
    embedding_cache_dir: str = "data/runtime/models"
    embedding_api_key: SecretStr = SecretStr("")
    embedding_base_url: str = ""
    database_path: str = "data/runtime/tutor.db"
    cors_origins: str = "http://localhost:3000,http://127.0.0.1:3000"

    @model_validator(mode="after")
    def resolve_local_settings(self) -> "Settings":
        # Only use the workspace's official key with the official endpoint.
        if not self.llm_api_key and self.llm_base_url.rstrip("/") == DEEPSEEK_URL:
            self.llm_api_key = self.deepseek_api_key
        self.embedding_cache_dir = str(BACKEND / self.embedding_cache_dir)
        if self.database_path != ":memory:":
            self.database_path = str(BACKEND / self.database_path)
        return self
