"""Application configuration loaded from environment variables and .env."""

from functools import lru_cache
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Typed settings for the indexing service."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    pinecone_api_key: str = ""
    pinecone_index_name: str = "chat-with-github"
    pinecone_index_host: str = ""
    pinecone_cloud: str = "aws"
    pinecone_region: str = "us-east-1"
    pinecone_embed_model: str = "llama-text-embed-v2"

    # OpenRouter configuration for POST /ask
    openrouter_api_key: str = ""
    openrouter_model: str = "openai/gpt-4o-mini"
    openrouter_base_url: str = "https://openrouter.ai/api/v1"
    openrouter_timeout_seconds: int = 60
    ask_top_k: int = 6
    ask_min_score: float = 0.25

    # Per-IP hourly rate limits (set to 0 to disable)
    rate_limit_index_per_hour: int = 5
    rate_limit_ask_per_hour: int = 30

    # Safety & chunking limits
    max_file_size_bytes: int = 500 * 1024  # 500 KB
    max_repo_size_bytes: int = 100 * 1024 * 1024  # 100 MB
    chunk_size_lines: int = 60
    chunk_overlap_lines: int = 10
    pinecone_batch_size: int = 96  # Pinecone max records per batch for integrated embeddings
    git_clone_timeout_seconds: int = 120


@lru_cache
def get_settings() -> Settings:
    """Return a cached Settings instance."""
    return Settings()
