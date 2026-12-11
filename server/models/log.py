from dataclasses import dataclass
from typing import Any
from uuid import UUID
from datetime import datetime

from server.models.enums import Source

@dataclass
class Log:
    session_id: UUID
    source: Source
    event: str
    server_time: datetime | None = None
    log_id: int | None = None
    client_time: datetime | None = None
    target_time: datetime | None = None
    target: str | None = None
    data: dict[str, Any] | None = None