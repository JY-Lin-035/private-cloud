from pydantic import BaseModel, Field


class FeatureFlagUpdate(BaseModel):
    enabled: bool


class InviteQuotaUpdate(BaseModel):
    limit: int = Field(..., ge=0, le=1000)
