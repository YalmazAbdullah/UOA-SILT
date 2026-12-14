import logging
import queue
import threading
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Callable
from uuid import UUID

import requests

from .listner_screen import LocalScreenRecorder
from .listener_os import OSInputListener
from .listener_target import TargetUDPListener

logger = logging.getLogger(__name__)

@dataclass(frozen=True)
class ForwarderConfig:
    api_url: str = "http://127.0.0.1:8000"
    target_host: str = "127.0.0.1"
    target_port: int = 5000
    request_timeout: float = 5.0
    mouse_move_interval_sec: float = 0.03
    min_move_pixels: float = 5.0
    stop_key: str | None = "."
    pause_key: str | None = ","
    marker_key: str | None = "/"
    queue_maxsize: int = 10_000
    enable_screen_recording: bool = True
    video_output_dir: str = "recordings"
    video_fps: int = 15
    video_monitor_number: int = 1


class LogForwarder:
    def __init__(
        self,
        config: ForwarderConfig,
        on_log: Callable[[str], None] | None = None,
        on_state_change: Callable[[str, UUID | None, str], None] | None = None,
    ) -> None:
        self.config = config
        self._base_url = config.api_url.rstrip("/")
        self._http = requests.Session()
        self._on_log = on_log or (lambda msg: logger.info(msg))
        self._on_state_change = on_state_change or (lambda *_: None)

        self._lock = threading.Lock()
        self._session_id: UUID | None = None
        self._state = "IDLE"  # IDLE | RECORDING | PAUSED
        self._stop_key = config.stop_key
        self._pause_key = config.pause_key
        self._marker_key = config.marker_key

        self._queue: queue.Queue[tuple[UUID, dict, str]] = queue.Queue(
            maxsize=config.queue_maxsize
        )
        self._worker_stop = threading.Event()
        self._worker = threading.Thread(
            target=self._send_loop, name="LogForwarderWorker", daemon=True
        )
        self._worker.start()

        self._os_listener = OSInputListener(
            on_event=lambda ev: self._enqueue_active(ev, "OS"),
            on_stop_key=self.stop,
            on_pause_key=self._toggle_pause,
            on_marker_key=self._handle_marker_key,
            stop_key=self._stop_key,
            pause_key=self._pause_key,
            marker_key=self._marker_key,
            mouse_move_interval_sec=config.mouse_move_interval_sec,
            min_move_pixels=config.min_move_pixels,
        )
        self._target_listener = TargetUDPListener(
            host=config.target_host,
            port=config.target_port,
            on_event=lambda ev: self._enqueue_active(ev, "TARGET"),
            on_status=self._emit_log,
        )
        self._screen_recorder = (
            LocalScreenRecorder(
                output_dir=config.video_output_dir,
                fps=config.video_fps,
                monitor_number=config.video_monitor_number,
                on_status=self._emit_log,
            )
            if config.enable_screen_recording
            else None
        )

    def _toggle_pause(self) -> None:
        with self._lock:
            current_state = self._state
        if current_state == "RECORDING":
            self.pause()
        elif current_state == "PAUSED":
            self.resume()

    def set_pause_key(self, key_name: str | None) -> None:
        with self._lock:
            self._pause_key = key_name
            self._os_listener.set_pause_key(key_name)
            self._notify_state()

    def _emit_log(self, message: str) -> None:
        ts = datetime.now(timezone.utc).strftime("%H:%M:%S")
        self._on_log(f"[{ts}] {message}")

    def _notify_state(self) -> None:
        self._on_state_change(self._state, self._session_id, self._stop_key)

    def _build_lifecycle_event(
        self, event_name: str, extra_data: dict | None = None
    ) -> dict:
        data: dict = {"stop_key": self._stop_key}
        if extra_data:
            data.update(extra_data)
        return {
            "target_time": None,
            "client_time": datetime.now(timezone.utc).isoformat(),
            "source": "client",
            "target": "lifecycle",
            "event": event_name,
            "data": data,
        }

    def _enqueue_for_session(
        self, session_id: UUID, payload: dict, source_label: str
    ) -> None:
        try:
            self._queue.put_nowait((session_id, payload, source_label))
        except queue.Full:
            self._emit_log(f"[{source_label}] Queue full; event dropped.")

    def _enqueue_active(self, payload: dict, source_label: str) -> None:
        with self._lock:
            if self._state != "RECORDING" or self._session_id is None:
                return
            session_id = self._session_id
        self._enqueue_for_session(session_id, payload, source_label)

    def start(self, subject_id: str) -> None:
        cleaned = subject_id.strip()
        if not cleaned:
            self._emit_log("[SESSION] Subject ID cannot be empty.")
            return

        with self._lock:
            if self._state != "IDLE":
                return
            try:
                resp = self._http.post(
                    f"{self._base_url}/sessions",
                    json={"subject_id": cleaned},
                    timeout=self.config.request_timeout,
                )
                resp.raise_for_status()
                session_id = UUID(str(resp.json()["session_id"]))
            except Exception as exc:
                self._emit_log(f"[SESSION] Failed to create session: {exc}")
                return

            self._session_id = session_id
            self._state = "RECORDING"
            video_path: str | None = None
            if self._screen_recorder is not None:
                started_path = self._screen_recorder.start(cleaned, str(session_id))
                if started_path is not None:
                    video_path = str(started_path)
            self._os_listener.set_stop_key(self._stop_key)
            self._os_listener.set_pause_key(self._pause_key)
            self._os_listener.start()
            self._os_listener.set_marker_key(self._marker_key)
            self._target_listener.start()

            extra = {"subject_id": cleaned}
            if video_path is not None:
                extra["video_path"] = video_path

            self._enqueue_for_session(
                session_id,
                self._build_lifecycle_event("session_started", extra),
                "LIFECYCLE",
            )
            self._emit_log(f"[SESSION] Started recording session {session_id}")
            self._notify_state()

    def pause(self) -> None:
        with self._lock:
            if self._state != "RECORDING" or self._session_id is None:
                return
            session_id = self._session_id
            self._os_listener.disable()
            self._target_listener.stop()
            self._state = "PAUSED"

            self._enqueue_for_session(
                session_id,
                self._build_lifecycle_event("session_paused"),
                "LIFECYCLE",
            )
            self._emit_log(f"[SESSION] Paused session {session_id}")
            self._notify_state()

    def resume(self) -> None:
        with self._lock:
            if self._state != "PAUSED" or self._session_id is None:
                return
            session_id = self._session_id
            self._target_listener.start()
            self._os_listener.enable()
            self._state = "RECORDING"

            self._enqueue_for_session(
                session_id,
                self._build_lifecycle_event("session_resumed"),
                "LIFECYCLE",
            )
            self._emit_log(f"[SESSION] Resumed session {session_id}")
            self._notify_state()

    def _handle_marker_key(self) -> None:
        with self._lock:
            marker_key = self._marker_key
        self.log_marker("start_marker", {"key": marker_key})

    def set_marker_key(self, key_name: str | None) -> None:
        with self._lock:
            self._marker_key = key_name
            self._os_listener.set_marker_key(key_name)
            self._notify_state()

    def log_marker(
        self, event_name: str = "manual_marker", data: dict | None = None
    ) -> None:
        # THIS IS A TEMP SOLUTION
        """Queue a manual client-side marker (appears in the OS stream) while recording."""
        self._enqueue_active(
            {
                "target_time": None,
                "client_time": datetime.now(timezone.utc).isoformat(),
                "source": "client",
                "target": "lifecycle",
                "event": event_name,
                "data": data or {},
            },
            "OS",
        )

    def stop(self) -> None:
        with self._lock:
            if self._state == "IDLE" and self._session_id is None:
                return
            self._os_listener.stop()
            self._target_listener.stop()
            if self._screen_recorder is not None:
                self._screen_recorder.stop()

            session_id = self._session_id
            if session_id is not None:
                self._enqueue_for_session(
                    session_id,
                    self._build_lifecycle_event("session_ended"),
                    "LIFECYCLE",
                )
            self._state = "IDLE"

        self._queue.join()
        with self._lock:
            self._session_id = None
            if session_id is not None:
                self._emit_log(f"[SESSION] Ended session {session_id}")
        self._notify_state()

    def set_stop_key(self, key_name: str) -> None:
        with self._lock:
            self._stop_key = key_name
            self._os_listener.set_stop_key(key_name)
            self._notify_state()

    def shutdown(self) -> None:
        self.stop()
        self._worker_stop.set()
        self._queue.join()
        self._http.close()

    def _post_log(self, session_id: UUID, payload: dict) -> None:
        normalized = {
            "target_time": payload.get("target_time"),
            "client_time": payload.get("client_time")
            or datetime.now(timezone.utc).isoformat(),
            "source": payload.get("source") or "client",
            "target": payload.get("target") or "os",
            "event": payload.get("event") or "unknown_event",
            "data": payload.get("data") if payload.get("data") is not None else {},
        }
        resp = self._http.post(
            f"{self._base_url}/logs/{session_id}",
            json=normalized,
            timeout=self.config.request_timeout,
        )
        resp.raise_for_status()

    def _send_loop(self) -> None:
        while not self._worker_stop.is_set() or not self._queue.empty():
            try:
                session_id, payload, label = self._queue.get(timeout=0.2)
            except queue.Empty:
                continue

            try:
                self._post_log(session_id, payload)
                self._emit_log(
                    f"[{label}] Sent {payload.get('event')} for session {session_id}"
                )
            except Exception as exc:
                self._emit_log(f"[{label}] Send failed: {exc}")
            finally:
                self._queue.task_done()