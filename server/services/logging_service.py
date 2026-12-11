import json
import logging
import threading
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from uuid import UUID
from datetime import datetime,timezone
from collections import defaultdict

from fastapi import WebSocket

from server.schemas.log import EnterLogRequest,GetLogResponse
from server.models.log import Log
import server.common.exceptions as exceptions
from server.services.abs_database_service import DatabaseService

logger = logging.getLogger(__name__)

class LoggingService:
    def __init__(self, database: DatabaseService, fallback_path: Path = Path("data/failed_logs.jsonl")) -> None:
        self._database = database
        self._fallback_path = Path(fallback_path)
        self._fallback_path.parent.mkdir(parents=True, exist_ok=True)
        self._fallback_lock = threading.Lock()
        # self.stream_manager = stream_manager

    def _write_fallback(self, entry: Log) -> None:
        try:
            line = json.dumps(asdict(entry), default=str)
            with self._fallback_lock:
                with open(self._fallback_path, "a", encoding="utf-8") as f:
                    f.write(line + "\n")
                    f.flush()
        except Exception:
            # Last resort: at least get it into the application log
            logger.critical("Fallback write failed, log entry lost: %r", entry, exc_info=True)

    # Convert request schema to model before writing to database
    def enter_log(self, session_id: UUID, request: EnterLogRequest) -> Log:
        parsed_session_id = (
            UUID(session_id) if isinstance(session_id, str) else session_id
        )
        entry = Log(
            log_id=None,
            session_id=parsed_session_id,
            target_time=request.target_time,
            client_time=request.client_time,
            server_time=datetime.now(timezone.utc),
            source=request.source,
            target=request.target,
            event=request.event,
            data=request.data,
        )
        saved_log = self._database.enter_log(entry)
        if not saved_log:
            self._write_fallback(entry)
            raise exceptions.LogWriteFailed(
                f"Failed to write log for session {parsed_session_id}"
            )
        return saved_log
        #<--------GET TO LATER-------->
        # await self.stream_manager.publish(
        #             session_id,
        #             GetLogResponse(
        #                 log_id=status.id,
        #                 target_time=entry.target_time,
        #                 client_time=entry.client_time,
        #                 server_time=entry.server_time,
        #                 source=entry.source,
        #                 target=entry.target,
        #                 event=entry.event,
        #                 data=entry.data,
        #             )

#<--------GET TO LATER-------->
# class StreamManager:
#     def __init__(self) -> None:
#         # Keeps track of subsrcibers for each session
#         self._connections: dict[UUID, set[WebSocket]] = defaultdict(set)

#     async def connect(self, session_id: UUID, websocket:WebSocket):
#         await websocket.accept()
#         self._connections[session_id].add(websocket)

#     def disconnect(self, session_id: UUID, websocket: WebSocket):
#         subscribers = self._connections.get(session_id)
#         # check if there are any subscribers
#         if subscribers is None:
#             return 
#         # remove specific subscriber
#         subscribers.discard(websocket)
#         # check again and remove session entery if empty.
#         if not subscribers:
#             del self._connections[session_id]

#     async def publish(self, session_id: UUID, log: GetLogResponse):
#         subscribers = self._connections.get(session_id)
#         # if no subscribers for this session then ignore
#         if subscribers is None:
#             return
#         disconnected = []
#         for subscriber in subscribers:
#             try:
#                 await subscriber.send_json(log.model_dump(mode = "json"))
#             except Exception as e:
#                 disconnected.append(subscriber)
#         for subscriber in disconnected:
#             subscribers.remove(subscriber)
#         # check again and remove session entery if empty.
#         if not subscribers:
#             del self._connections[session_id]
#         #         )