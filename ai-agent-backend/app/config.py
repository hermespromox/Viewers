import os
from typing import Literal

from pydantic import BaseModel, Field, SecretStr, field_validator


class Settings(BaseModel):
    app_name: str = "OHIF AI Agent Backend"
    environment: str = "development"
    openrouter_api_key: SecretStr | None = None
    openrouter_url: str = "https://openrouter.ai/api/v1/chat/completions"
    model: Literal["google/gemini-3.7-flash"] = "google/gemini-3.7-flash"
    cors_origins: list[str] = Field(default_factory=lambda: ["http://localhost:3000"])
    max_steps: int = Field(24, ge=1, le=100)
    max_images: int = Field(32, ge=1, le=128)
    max_cost_usd: float = Field(0.25, gt=0, le=10)
    max_repetitions: int = Field(3, ge=1, le=10)
    max_tokens: int = Field(2048, ge=128, le=16384)
    request_timeout_seconds: float = Field(60, gt=0, le=300)
    tool_timeout_seconds: float = Field(30, gt=0, le=300)
    max_image_bytes: int = Field(5_000_000, ge=1024, le=20_000_000)
    max_total_image_bytes: int = Field(20_000_000, ge=1024, le=100_000_000)
    max_json_bytes: int = Field(100_000, ge=1024, le=1_000_000)

    @field_validator("cors_origins")
    @classmethod
    def explicit_origins(cls, value: list[str]) -> list[str]:
        if "*" in value:
            raise ValueError("wildcard CORS origins are not permitted")
        return value

    @classmethod
    def from_env(cls) -> "Settings":
        origins = os.getenv("CORS_ORIGINS", "http://localhost:3000")
        return cls(
            environment=os.getenv("ENVIRONMENT", "development"),
            openrouter_api_key=os.getenv("OPENROUTER_API_KEY"),
            cors_origins=[item.strip() for item in origins.split(",") if item.strip()],
            max_steps=int(os.getenv("AGENT_MAX_STEPS", "24")),
            max_images=int(os.getenv("AGENT_MAX_IMAGES", "32")),
            max_cost_usd=float(os.getenv("AGENT_MAX_COST_USD", "0.25")),
            max_repetitions=int(os.getenv("AGENT_MAX_REPETITIONS", "3")),
            max_tokens=int(os.getenv("OPENROUTER_MAX_TOKENS", "2048")),
            request_timeout_seconds=float(os.getenv("OPENROUTER_TIMEOUT_SECONDS", "60")),
            tool_timeout_seconds=float(os.getenv("AGENT_TOOL_TIMEOUT_SECONDS", "30")),
            max_image_bytes=int(os.getenv("AGENT_MAX_IMAGE_BYTES", "5000000")),
            max_total_image_bytes=int(os.getenv("AGENT_MAX_TOTAL_IMAGE_BYTES", "20000000")),
            max_json_bytes=int(os.getenv("AGENT_MAX_JSON_BYTES", "100000")),
        )
