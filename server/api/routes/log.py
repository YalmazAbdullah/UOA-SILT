import logging
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi import WebSocket, WebSocketDisconnect

from server.api.dependencies import get_logging_service
from server.schemas.log import EnterLogRequest, EnterLogResponse
from server.services.logging_service import LoggingService
import server.common.exceptions as exceptions

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/logs/{session_id:uuid}", tags=["logs"])

@router.post("", status_code=status.HTTP_201_CREATED, response_model=EnterLogResponse)
def enter_log(
    session_id: UUID,
    request: EnterLogRequest,
    service: LoggingService = Depends(get_logging_service)
):
    try:
        saved = service.enter_log(session_id, request)
        return EnterLogResponse(log_id=saved.log_id)
    except exceptions.SessionNotFound as e:
        raise HTTPException(status_code=404, detail="Unknown session.") from e
    except exceptions.LogWriteFailed as e:
        logger.exception("Failed to write log for session %s", session_id)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Database failed to write log entry.",
        ) from e

# @router.websocket("/ws")
# async def stream_logs(
#     session_id: UUID,
#     websocket: WebSocket,
#     service: LoggingService = Depends(get_logging_service)
# ):
#     await service.stream_manager.connect(
#         session_id,
#         websocket
#     )
#     try:
#         while True:
#             await websocket.receive_text()
#     except WebSocketDisconnect:
#         service.stream_manager.disconnect(
#             session_id,
#             websocket
#         )
