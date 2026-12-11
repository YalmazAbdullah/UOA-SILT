from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field

from server.models.enums import Source

class EnterLogRequest(BaseModel):
    target_time: datetime | None = None
    client_time: datetime | None = None
    source: Source
    target: str | None = None
    event: str = Field(min_length=1)
    data: dict[str, Any] = Field(default_factory=dict)

class EnterLogResponse(BaseModel):
    log_id: int

class GetLogResponse(BaseModel):
    log_id: int
    target_time: datetime | None
    client_time: datetime | None
    server_time: datetime | None
    source: str
    target: str
    event: str
    data: dict[str, Any] = Field(default_factory=dict)
