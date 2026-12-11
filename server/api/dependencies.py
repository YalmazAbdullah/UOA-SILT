from pathlib import Path

from server.services.sqlite_service import SQLiteDatabase
from server.services.logging_service import LoggingService#, StreamManager
from server.services.session_service import SessionService
from server.config import DATABASE_NAME, DATABASE_PATH

DB_FILE = Path(DATABASE_PATH) / f"{DATABASE_NAME}.db"
database = SQLiteDatabase(DB_FILE)

session_service = SessionService(
    database=database
)

#stream_manager = StreamManager()
log_service = LoggingService(
    database=database,
    fallback_path=DB_FILE.parent / "failed_logs.jsonl",
    #stream_manager= stream_manager
)

def get_session_service():
    return session_service

def get_logging_service():
    return log_service