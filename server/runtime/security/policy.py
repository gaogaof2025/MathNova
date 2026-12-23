from pydantic import BaseModel, ConfigDict, Field

class SecurityPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid")
    timeout_s: float = Field(8, gt=0, le=30)
    max_scan_chars: int = Field(200000, ge=4096, le=500000)
    version: int = Field(1, ge=1)


def policy() -> SecurityPolicy:
    from server.infrastructure.config.settings import settings
    return SecurityPolicy.model_validate(settings._config.get("security", {}))
