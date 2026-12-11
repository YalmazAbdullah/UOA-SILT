import json
import socket
import threading
from datetime import datetime, timezone
from typing import Callable

def _repackage_target_payload(raw: dict) -> dict:
    return {
        "target_time": raw.get("target_time"),
        "client_time": datetime.now(timezone.utc).isoformat(),
        "source": raw.get("source") or "target",
        "target": raw.get("target") or "target_app",
        "event": raw.get("event") or "unknown_event",
        "data": raw.get("data") if raw.get("data") is not None else {},
    }


class TargetUDPListener:
    def __init__(
        self,
        host: str,
        port: int,
        on_event: Callable[[dict], None],
        on_status: Callable[[str], None] | None = None,
        socket_timeout: float = 0.5,
        max_packet_size: int = 65535,
    ) -> None:
        self.host = host
        self.port = port
        self._on_event = on_event
        self._on_status = on_status or (lambda _: None)
        self._socket_timeout = socket_timeout
        self._max_packet_size = max_packet_size

        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._sock: socket.socket | None = None
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._stop_event.clear()
            self._thread = threading.Thread(
                target=self._run, name="TargetUDPListener", daemon=True
            )
            self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        with self._lock:
            sock = self._sock
            self._sock = None
            thread = self._thread
            self._thread = None

        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass

        if thread is not None and thread.is_alive():
            thread.join(timeout=1.0)

    def _run(self) -> None:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.settimeout(self._socket_timeout)
        try:
            sock.bind((self.host, self.port))
        except OSError as exc:
            sock.close()
            if not self._stop_event.is_set():
                self._on_status(f"[TARGET] Bind failed on {self.host}:{self.port}: {exc}")
            return

        with self._lock:
            self._sock = sock

        self._on_status(f"[TARGET] Listening on {self.host}:{self.port}")
        try:
            while not self._stop_event.is_set():
                try:
                    data, _ = sock.recvfrom(self._max_packet_size)
                except socket.timeout:
                    continue
                except OSError:
                    break

                try:
                    raw = json.loads(data.decode("utf-8"))
                    if not isinstance(raw, dict):
                        raise ValueError("Packet root must be a JSON object")
                except Exception as exc:
                    self._on_status(f"[TARGET] Invalid packet ignored: {exc}")
                    continue

                self._on_event(_repackage_target_payload(raw))
        finally:
            try:
                sock.close()
            except OSError:
                pass
            with self._lock:
                if self._sock is sock:
                    self._sock = None