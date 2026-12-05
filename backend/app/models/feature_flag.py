from sqlalchemy import Column, String, Boolean, Integer
from .base import BaseModel


class FeatureFlag(BaseModel):
    __tablename__ = "feature_flags"

    key = Column(String(64), unique=True, nullable=False, index=True)
    enabled = Column(Boolean, nullable=False, default=True)
    int_value = Column(Integer, nullable=True)
    description = Column(String(255), nullable=True)
