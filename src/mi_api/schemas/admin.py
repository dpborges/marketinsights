"""Admin request and response contracts."""

from pydantic import BaseModel, ConfigDict, Field


class CacheStatusResponse(BaseModel):
    """Current response cache state for this server process."""

    model_config = ConfigDict(populate_by_name=True)

    enabled: bool
    redis_configured: bool = Field(alias="redisConfigured")


class CacheToggleRequest(BaseModel):
    """Turn the response cache on or off."""

    enabled: bool
