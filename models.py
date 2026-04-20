import os
import time
import uuid
from datetime import datetime, timezone
from typing import Optional, List, Literal

from pydantic import BaseModel, ConfigDict, field_validator
from sqlalchemy import Column, String, Float, Integer, DateTime, UniqueConstraint, Index, CheckConstraint
from sqlalchemy.sql import func

from config import Base


def generate_uuid7() -> str:
    """
    Generate RFC 9562 compliant UUID v7.
    Uses os.urandom for cryptographically secure randomness.
    """
    timestamp_ms = int(time.time() * 1000)
    random_bytes = bytearray(os.urandom(10))

    uuid_bytes = bytearray(16)
    uuid_bytes[0:6] = timestamp_ms.to_bytes(6, byteorder='big')
    uuid_bytes[6:16] = random_bytes

    uuid_bytes[6] = (uuid_bytes[6] & 0x0F) | 0x70
    uuid_bytes[8] = (uuid_bytes[8] & 0x3F) | 0x80

    return str(uuid.UUID(bytes=bytes(uuid_bytes)))


class ProfileModel(Base):
    __tablename__ = "profiles"

    id = Column(String(36), primary_key=True, default=generate_uuid7)
    name = Column(String(255), nullable=False, index=True)
    gender = Column(String(6), nullable=False, index=True)
    gender_probability = Column(Float, nullable=False)
    age = Column(Integer, nullable=False, index=True)
    age_group = Column(String(20), nullable=False, index=True)
    country_id = Column(String(2), nullable=False, index=True)
    country_name = Column(String(100), nullable=False)
    country_probability = Column(Float, nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    __table_args__ = (
        UniqueConstraint('name', name='uq_profile_name'),
        Index('idx_gender_age', 'gender', 'age'),
        Index('idx_country', 'country_id'),
        Index('idx_age_group', 'age_group'),
        CheckConstraint("gender IN ('male', 'female')", name='ck_gender_valid'),
        CheckConstraint('gender_probability >= 0 AND gender_probability <= 1', name='ck_gender_prob_range'),
        CheckConstraint('country_probability >= 0 AND country_probability <= 1', name='ck_country_prob_range'),
        CheckConstraint('age >= 0', name='ck_age_positive'),
    )


class CreateProfileRequest(BaseModel):
    name: str

    @field_validator('name')
    @classmethod
    def validate_name(cls, v: str) -> str:
        if not v or not v.strip():
            raise ValueError("Name cannot be empty")
        return v.strip().lower()


class ProfileResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    gender: Literal["male", "female"]
    gender_probability: float
    age: int
    age_group: Literal["child", "teenager", "adult", "senior"]
    country_id: str
    country_name: str
    country_probability: float
    created_at: datetime

    @field_validator('gender_probability', 'country_probability')
    @classmethod
    def validate_probability(cls, v: float) -> float:
        if not 0 <= v <= 1:
            raise ValueError("Probability must be between 0 and 1")
        return v

    @field_validator('age')
    @classmethod
    def validate_age(cls, v: int) -> int:
        if v < 0:
            raise ValueError("Age cannot be negative")
        return v


class ProfileSummaryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    gender: str
    gender_probability: float
    age: int
    age_group: str
    country_id: str
    country_name: str
    country_probability: float
    created_at: datetime


class PaginatedListResponse(BaseModel):
    status: str = "success"
    page: int
    limit: int
    total: int
    data: List[ProfileSummaryResponse]


class CreateSuccessResponse(BaseModel):
    status: str = "success"
    data: ProfileResponse
    message: Optional[str] = None


class ExistingSuccessResponse(BaseModel):
    status: str = "success"
    message: str
    data: ProfileResponse


class GetSuccessResponse(BaseModel):
    status: str = "success"
    data: ProfileResponse


class ErrorResponse(BaseModel):
    status: str = "error"
    message: str


def get_age_group(age: int) -> str:
    if 0 <= age <= 12:
        return "child"
    elif 13 <= age <= 19:
        return "teenager"
    elif 20 <= age <= 59:
        return "adult"
    else:
        return "senior"


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def validate_uuid7(uuid_str: str) -> bool:
    """Validate that string matches UUID format (basic validation)."""
    try:
        uuid.UUID(uuid_str)
        return True
    except ValueError:
        return False

