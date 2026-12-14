import collections
import re
import sys
import threading

from imgui_bundle import imgui, immapp

from client.main_headless import initialize

SIDE_BY_SIDE = True   # False = stack the two panes vertically instead
START_EVENT = "start"  # event name logged by the marker button
SESSION_RE = re.compile(r" for session [0-9a-fA-F-]{36}")


class LogBuffer:
    """Bounded, thread-safe log buffer: written by forwarder threads, read by the GUI thread."""

    def __init__(self, maxlen: int = 500) -> None:
        self._lines: collections.deque[str] = collections.deque(maxlen=maxlen)
        self._lock = threading.Lock()
        self._version = 0
        self._cache = (0, "")
        self.total = 0                      # lines ever received (the buffer itself is capped)

    def append(self, line: str) -> None:
        with self._lock:
            self._lines.append(line)
            self._version += 1
            self.total += 1

    def text(self) -> str:
        with self._lock:
            if self._cache[0] != self._version:          # rebuild only when something changed
                self._cache = (self._version, "\n".join(self._lines))
            return self._cache[1]

    def tail(self, n: int) -> str:
        with self._lock:
            lines = list(self._lines)[-n:]
        return "\n".join([" "] * (n - len(lines)) + lines)


target_log = LogBuffer()
os_log = LogBuffer()
system_log = LogBuffer(100)                 # session start/stop, lifecycle, errors


def handle_log(message: str) -> None:
    """Runs on forwarder threads. Must never touch imgui."""
    message = SESSION_RE.sub("", message)
    if "[TARGET]" in message:
        target_log.append(message)
    elif "[OS]" in message:
        os_log.append(message)
    else:
        system_log.append(message)


def in_worker(fn, *args, on_done=None) -> None:
    """Run a forwarder call off the GUI thread: some of them take its lock or wait for the queue."""
    def work() -> None:
        try:
            fn(*args)
        except Exception as exc:
            handle_log(f"[MAIN] {getattr(fn, '__name__', 'action')} failed: {exc}")
        finally:
            if on_done is not None:
                on_done()

    threading.Thread(target=work, name="GuiAction", daemon=True).start()


def log_pane(title: str, buffer: LogBuffer, size: imgui.ImVec2) -> None:
    imgui.begin_child(f"{title}##pane", size)
    imgui.text(f"{title}  ({buffer.total} events)")
    imgui.separator()
    imgui.begin_child(f"{title}##log", imgui.ImVec2(0, 0))     # fills the rest, scrolls
    imgui.text_unformatted(buffer.text())
    if imgui.get_scroll_y() >= imgui.get_scroll_max_y():       # follow the newest line
        imgui.set_scroll_here_y(1.0)                           # unless the user scrolled up
    imgui.end_child()
    imgui.end_child()


def make_gui(args, done_event, forwarder):
    stopping = threading.Event()          # set while an End click is being processed

    def gui() -> None:
        state = getattr(forwarder, "state", None)
        if state is None:                                      # forwarder has no state property yet
            state = "ENDED" if done_event.is_set() else "RUNNING"
        session = getattr(forwarder, "session_id", None)

        imgui.text(f"Subject: {args.subject_id}    State: {state}    Session: {session or '-'}")
        imgui.text(
            f"Stop key: '{args.stop_key}'    Pause/resume key: '{args.pause_key}'    "
            f"{imgui.get_io().framerate:.0f} FPS"
        )
        recording = state in ("RECORDING", "RUNNING")
        active = state in ("RECORDING", "PAUSED", "RUNNING")

        imgui.begin_disabled(not recording)
        if imgui.button(f'Log "{START_EVENT}"'):
            in_worker(forwarder.log_marker, START_EVENT)
        imgui.end_disabled()
        imgui.same_line()
        imgui.begin_disabled(not active or stopping.is_set())
        if imgui.button(f"End session ({args.stop_key})"):      # same action as the stop key
            stopping.set()
            in_worker(forwarder.stop, on_done=stopping.clear)
        imgui.end_disabled()

        imgui.text_unformatted(system_log.tail(3))
        imgui.separator()

        avail = imgui.get_content_region_avail()
        spacing = imgui.get_style().item_spacing
        if SIDE_BY_SIDE:
            size = imgui.ImVec2((avail.x - spacing.x) / 2, avail.y)
        else:
            size = imgui.ImVec2(avail.x, (avail.y - spacing.y) / 2)

        log_pane("TARGET", target_log, size)
        if SIDE_BY_SIDE:
            imgui.same_line()
        log_pane("OS", os_log, size)

    return gui


def main() -> int:
    args, done_event, forwarder = initialize(handle_log)
    handle_log(
        f"[MAIN] Starting session for subject '{args.subject_id}'. "
        f"Close the window or press '{args.stop_key}' to stop."
    )
    start_failed = threading.Event()

    def start_session() -> None:
        # start() makes an HTTP call, so it runs off the GUI thread and the window opens at once
        try:
            if forwarder.start(args.subject_id) is False:      # None (old style) counts as OK
                start_failed.set()
        except Exception as exc:
            handle_log(f"[MAIN] Start failed: {exc}")
            start_failed.set()

    threading.Thread(target=start_session, name="SessionStart", daemon=True).start()

    try:
        immapp.run(
            make_gui(args, done_event, forwarder),
            window_title=f"SILT Logger - {args.subject_id}",
            window_size=(1000, 650),
            fps_idle=0,
        )
    except KeyboardInterrupt:
        handle_log("[MAIN] Interrupt received, stopping...")
    finally:
        forwarder.shutdown()                                   # flush queue and end the session

    return 1 if start_failed.is_set() else 0


if __name__ == "__main__":
    sys.exit(main())