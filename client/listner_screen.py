import logging
import threading
import time
from pathlib import Path
from typing import Callable

import cv2
import mss
import numpy as np

logger = logging.getLogger(__name__)


class LocalScreenRecorder:
    """Records a monitor locally to an MP4 file using mss and OpenCV."""

    def __init__(
        self,
        output_dir: str | Path = "recordings",
        fps: int = 15,
        monitor_number: int = 1,
        on_status: Callable[[str], None] | None = None,
    ) -> None:
        self.output_dir = Path(output_dir)
        self.fps = max(1, fps)
        self.monitor_number = monitor_number
        self._on_status = on_status or (lambda msg: logger.info(msg))

        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._stop_event = threading.Event()
        self._current_file: Path | None = None

    def start(self, subject_id: str, session_id: str) -> Path | None:
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return self._current_file

            self.output_dir.mkdir(parents=True, exist_ok=True)
            safe_subject = "".join(
                ch if ch.isalnum() or ch in ("-", "_") else "_"
                for ch in subject_id.strip()
            ) or "subject"
            output_path = self.output_dir / f"{safe_subject}_{session_id}.mp4"

            self._stop_event.clear()
            self._current_file = output_path
            self._thread = threading.Thread(
                target=self._record_loop,
                args=(output_path,),
                name="LocalScreenRecorder",
                daemon=True,
            )
            self._thread.start()
            return output_path

    def stop(self) -> Path | None:
        self._stop_event.set()
        with self._lock:
            thread = self._thread
            saved_path = self._current_file

        if thread is not None and thread.is_alive():
            thread.join(timeout=5.0)

        with self._lock:
            self._thread = None
            self._current_file = None

        if saved_path is not None:
            self._on_status(f"[VIDEO] Stopped recording: {saved_path}")
        return saved_path

    def _record_loop(self, output_path: Path) -> None:
        frame_interval = 1.0 / self.fps
        writer: cv2.VideoWriter | None = None

        try:
            with mss.mss() as sct:
                monitors = sct.monitors
                mon_idx = (
                    self.monitor_number
                    if 1 <= self.monitor_number < len(monitors)
                    else 1
                )
                monitor = monitors[mon_idx]
                width = monitor["width"]
                height = monitor["height"]

                fourcc = cv2.VideoWriter_fourcc(*"mp4v")
                writer = cv2.VideoWriter(
                    str(output_path), fourcc, float(self.fps), (width, height)
                )
                if not writer.isOpened():
                    self._on_status(
                        f"[VIDEO] Failed to open VideoWriter for {output_path}"
                    )
                    return

                self._on_status(
                    f"[VIDEO] Recording monitor {mon_idx} ({width}x{height} @ {self.fps} FPS) -> {output_path}"
                )

                while not self._stop_event.is_set():
                    loop_start = time.monotonic()
                    shot = sct.grab(monitor)
                    frame = np.array(shot, dtype=np.uint8)[:, :, :3]  # BGRA -> BGR
                    writer.write(frame)

                    elapsed = time.monotonic() - loop_start
                    sleep_for = frame_interval - elapsed
                    if sleep_for > 0:
                        self._stop_event.wait(timeout=sleep_for)
        except Exception as exc:
            self._on_status(f"[VIDEO] Recording error: {exc}")
        finally:
            if writer is not None:
                writer.release()