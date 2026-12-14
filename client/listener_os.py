import math
import threading
import time
from datetime import datetime, timezone
from typing import Callable

from pynput import keyboard, mouse

def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _key_to_name(key) -> str:
    char = getattr(key, "char", None)
    if char:
        return str(char)
    return str(key).split(".")[-1]


class OSInputListener:
    def __init__(
        self,
        on_event: Callable[[dict], None],
        on_stop_key: Callable[[], None] | None = None,
        on_pause_key: Callable[[], None] | None = None,
        on_marker_key: Callable[[], None] | None = None,
        stop_key: str | None = ".",
        pause_key: str | None = ",",
        marker_key: str | None = "/",
        mouse_move_interval_sec: float = 0.03,
        min_move_pixels: float = 3.0,
    ) -> None:
        self._on_event = on_event
        self._on_stop_key = on_stop_key
        self._on_pause_key = on_pause_key
        self._on_marker_key = on_marker_key
        self._stop_key = stop_key
        self._pause_key = pause_key
        self._marker_key = marker_key
        self._mouse_move_interval = mouse_move_interval_sec
        self._min_move_pixels = min_move_pixels

        self._enabled = threading.Event()
        self._lock = threading.Lock()
        self._last_mouse_send = 0.0
        self._last_mouse_pos: tuple[float, float] | None = None

        self._mouse_listener: mouse.Listener | None = None
        self._kb_listener: keyboard.Listener | None = None

    def set_stop_key(self, stop_key: str | None) -> None:
        with self._lock:
            self._stop_key = stop_key

    def set_marker_key(self, marker_key: str | None) -> None:
        with self._lock:
            self._marker_key = marker_key

    def get_stop_key(self) -> str | None:
        with self._lock:
            return self._stop_key

    def set_pause_key(self, pause_key: str | None) -> None:
        with self._lock:
            self._pause_key = pause_key

    def get_pause_key(self) -> str | None:
        with self._lock:
            return self._pause_key

    def enable(self) -> None:
        self._enabled.set()

    def disable(self) -> None:
        self._enabled.clear()

    def is_enabled(self) -> bool:
        return self._enabled.is_set()

    def start(self) -> None:
        with self._lock:
            if self._mouse_listener is not None or self._kb_listener is not None:
                return
            self._enabled.set()
            self._mouse_listener = mouse.Listener(
                on_click=self._on_click,
                on_move=self._on_move,
            )
            self._kb_listener = keyboard.Listener(
                on_press=self._on_press,
                on_release=self._on_release,
            )
            self._mouse_listener.start()
            self._kb_listener.start()

    def stop(self) -> None:
        self._enabled.clear()
        with self._lock:
            mouse_listener = self._mouse_listener
            kb_listener = self._kb_listener
            self._mouse_listener = None
            self._kb_listener = None

        if mouse_listener is not None:
            mouse_listener.stop()
        if kb_listener is not None:
            kb_listener.stop()

    def _emit(self, payload: dict) -> None:
        if not self._enabled.is_set():
            return
        try:
            self._on_event(payload)
        except Exception:
            pass

    def _on_click(self, x: float, y: float, button, pressed: bool) -> None:
        if not pressed or not self._enabled.is_set():
            return
        button_name = getattr(button, "name", str(button))
        self._emit(
            {
                "client_time": _utc_now_iso(),
                "source": "client",
                "target": "os",
                "event": f"mouse_click_{button_name}",
                "data": {"x": x, "y": y, "button": button_name},
            }
        )

    def _on_move(self, x: float, y: float) -> None:
        if not self._enabled.is_set():
            return

        now = time.monotonic()
        if now - self._last_mouse_send < self._mouse_move_interval:
            return

        if self._last_mouse_pos is not None:
            last_x, last_y = self._last_mouse_pos
            if math.hypot(x - last_x, y - last_y) < self._min_move_pixels:
                return

        self._last_mouse_send = now
        self._last_mouse_pos = (x, y)

        self._emit(
            {
                "client_time": datetime.now(timezone.utc).isoformat(),
                "source": "client",
                "target": "os",
                "event": "mouse_move",
                "data": {"x": x, "y": y},
            }
        )

    def _on_press(self, key) -> None:
        key_name = _key_to_name(key)
        with self._lock:
            stop_key = self._stop_key
            pause_key = self._pause_key
            marker_key = self._marker_key

        if pause_key and key_name.lower() == pause_key.lower():
            if self._on_pause_key is not None:
                threading.Thread(
                    target=self._on_pause_key, name="PauseKeyTrigger", daemon=True
                ).start()
            return

        if not self._enabled.is_set():
            return

        if stop_key and key_name.lower() == stop_key.lower():
            if self._on_stop_key is not None:
                threading.Thread(
                    target=self._on_stop_key, name="StopKeyTrigger", daemon=True
                ).start()
            return

        if marker_key and key_name.lower() == marker_key.lower():
            if self._on_marker_key is not None:
                threading.Thread(
                    target=self._on_marker_key, name="MarkerKeyTrigger", daemon=True
                ).start()
            return

        self._emit(
            {
                "client_time": _utc_now_iso(),
                "source": "client",
                "target": "os",
                "event": f"keyboard_press_{key_name}",
                "data": {"key": key_name},
            }
        )

    def _on_release(self, key) -> None:
        if not self._enabled.is_set():
            return
        key_name = _key_to_name(key)
        self._emit(
            {
                "client_time": _utc_now_iso(),
                "source": "client",
                "target": "os",
                "event": f"keyboard_release_{key_name}",
                "data": {"key": key_name},
            }
        )