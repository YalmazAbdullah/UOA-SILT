import json
import logging
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path

from server.models.log import Log
from server.models.session import Session
from server.services.abs_database_service import DatabaseService
from server.common.exceptions import SessionNotFound

logger = logging.getLogger(__name__)

class SQLiteDatabase(DatabaseService):
    '''
    Utility function that is used to convert date and time into iso format
    '''
    @staticmethod
    def _to_iso(value: datetime | str | None) -> str | None:
        if value is None:
            return None
        if isinstance(value, datetime):
            return value.isoformat()
        return value

    '''
    Configuration Functions used to set up the database
    '''
    def _configure_pragmas(self) -> None:
            with self._lock:
                self._connection.execute("PRAGMA journal_mode=WAL;")
                self._connection.execute("PRAGMA synchronous=NORMAL;")
                self._connection.execute("PRAGMA busy_timeout=5000;")
                self._connection.execute("PRAGMA foreign_keys=ON;")
                self._connection.commit()

    def initialize_tables(self) -> None:
            with self._lock:
                self._connection.executescript(
                    """
                    CREATE TABLE IF NOT EXISTS sessions (
                        subject_id TEXT NOT NULL,
                        session_id TEXT PRIMARY KEY,
                        session_state TEXT NOT NULL,
                        created_at TEXT NOT NULL,
                        started_at TEXT,
                        ended_at TEXT
                    );
    
                    CREATE TABLE IF NOT EXISTS logs (
                        log_id INTEGER PRIMARY KEY AUTOINCREMENT,
                        session_id TEXT NOT NULL REFERENCES sessions(session_id),
                        target_time TEXT,
                        client_time TEXT,
                        server_time TEXT,
                        source TEXT NOT NULL,
                        target TEXT,
                        event TEXT NOT NULL,
                        data TEXT
                    );
    
                    CREATE INDEX IF NOT EXISTS idx_logs_session_id
                    ON logs(session_id);
                    """
                )
                self._connection.commit()

    '''
    Constructor
    '''
    def __init__(self, path: Path):
        # Setup the database file
        self._path = Path(path)
        if str(self._path) != ":memory:":
            self._path.parent.mkdir(parents=True, exist_ok=True)
        # Setup the threading lock
        self._lock = threading.RLock()
        # Connect to database
        connect_target = ":memory:" if str(self._path) == ":memory:" else self._path
        self._connection = sqlite3.connect(
            connect_target,
            check_same_thread=False,
            timeout=10.0
        )
        self._connection.row_factory = sqlite3.Row
        # Configure pragmas and initialize tables
        self._configure_pragmas()
        self.initialize_tables()
    
    '''
    Service Functions
    '''
    def create_session(self, session: Session) -> bool:
        state_val = (
            session.session_state.value
            if hasattr(session.session_state, "value")
            else session.session_state
        )
        with self._lock:
            try:
                self._connection.execute(
                    """
                    INSERT INTO sessions (
                        subject_id,
                        session_id,
                        session_state,
                        created_at,
                        started_at,
                        ended_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        session.subject_id,
                        str(session.session_id),
                        state_val,
                        self._to_iso(session.created_at),
                        self._to_iso(session.started_at),
                        self._to_iso(session.ended_at),
                    ),
                )
                self._connection.commit()
                return True
            except sqlite3.Error:
                self._connection.rollback()
                logger.exception("Failed to create session %s", session.session_id)
                return False

    def enter_log(self, log: Log) -> Log | None:
        server_ts = self._to_iso(getattr(log, "server_time", None))
        if server_ts is None:
            logger.warning("Log missing server_time (session %s, event %s)", log.session_id, log.event)
        
        serialized_data = (
            json.dumps(log.data, default=str) if log.data is not None else None
        )

        with self._lock:
            try:
                cursor = self._connection.execute(
                    """
                    INSERT INTO logs (
                        session_id,
                        target_time,
                        client_time,
                        server_time,
                        source,
                        target,
                        event,
                        data
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        str(log.session_id),
                        self._to_iso(log.target_time),
                        self._to_iso(log.client_time),
                        server_ts,
                        log.source,
                        log.target,
                        log.event,
                        serialized_data,
                    ),
                )
                self._connection.commit()
                log.log_id = cursor.lastrowid
                return log
            except sqlite3.IntegrityError:
                self._connection.rollback()
                logger.exception("Integrity error inserting log for session %s", log.session_id)
                raise SessionNotFound(str(log.session_id))
            except sqlite3.Error:
                self._connection.rollback()
                logger.exception("Failed to insert log for session %s", log.session_id)
                return None

    def close(self) -> None:
        with self._lock:
            try:
                self._connection.execute("PRAGMA wal_checkpoint(TRUNCATE);")
            except sqlite3.Error:
                logger.exception("Checkpoint failed on close")
            finally:
                self._connection.close()
            
    #<--------GET TO LATER-------->
    # def get_session(self, session_id: UUID):
    #     try:
    #         cursor = self._connection.execute(
    #             "SELECT * FROM sessions WHERE session_id=?",
    #             (str(session_id),)
    #         )
    #         row = cursor.fetchone()
    #         return row 
        
    #     except sqlite3.Error as e:
    #         self._connection.rollback()
    #         return
    # def get_sessions(self):
    #     cursor = self._connection.execute(
    #         "SELECT * FROM sessions"
    #     )
    #     rows = cursor.fetchall()
    #     return rows
    # def update_session(self, session_id:str, session_state:str):
    #     try:
    #         self._connection.execute(
    #             """
    #             UPDATE sessions
    #             SET session_state = ?, started_at = ?
    #             WHERE session_id = ?
    #             """,
    #             (
    #                 session_state,
    #                 datetime.now(timezone.utc).isoformat(),
    #                 session_id
    #             )
    #         )
    #         self._connection.commit()
    #         return True
        
    #     except sqlite3.Error as e:
    #         self._connection.rollback()
    #         return False 