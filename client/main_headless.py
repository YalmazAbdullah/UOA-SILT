import argparse
import sys
import threading
import time
from uuid import UUID

from client.forwarder import ForwarderConfig, LogForwarder

def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Headless research log forwarder")
    parser.add_argument("subject_id", help="Participant / subject ID for the session")
    parser.add_argument(
        "--api-url",
        default="http://127.0.0.1:8000",
        help="Backend API base URL (default: http://127.0.0.1:8000)",
    )
    parser.add_argument(
        "--target-host",
        default="127.0.0.1",
        help="Local UDP host to listen on for target events (default: 127.0.0.1)",
    )
    parser.add_argument(
        "--target-port",
        type=int,
        default=5000,
        help="Local UDP port to listen on for target events (default: 5000)",
    )
    parser.add_argument(
        "--stop-key",
        default=".",
        help="Key name that triggers session stop (default: .)",
    )
    parser.add_argument(
        "--pause-key",
        default=",",
        help="Key name that triggers session pause (default: ,)",
    )
    parser.add_argument(
        "--mouse-interval",
        type=float,
        default=0.05,
        help="Minimum seconds between mouse_move events (default: 0.05)",
    )
    parser.add_argument(
        "--min-move-pixels",
        type=float,
        default=5.0,
        help="Minimum cursor distance in pixels before logging mouse_move (default: 5.0)",
    )
    parser.add_argument(
        "--no-video", 
        action="store_true",
        help="Disable local screen recording")
    parser.add_argument(
        "--video-dir", 
        default="data/recordings",
        help="Folder for screen recordings (default: recordings)")
    parser.add_argument(
        "--video-fps", 
        type=int,
        default=15,
        help="Screen recording frame rate (default: 15)")
    parser.add_argument(
        "--video-monitor", 
        type=int, 
        default=1,
        help="1-based monitor index to record (default: 1)")
    return parser.parse_args()


def initialize(handle_log):
    args = parse_args()
    done_event = threading.Event()

    def handle_state_change(state: str, session_id: UUID | None, stop_key: str) -> None:
        print(
            f"[STATE] status={state} session_id={session_id} stop_key={stop_key}",
            flush=True,
        )
        if state == "IDLE" and session_id is None:
            done_event.set()

    config = ForwarderConfig(
        api_url=args.api_url,
        target_host=args.target_host,
        target_port=args.target_port,
        stop_key=args.stop_key,
        pause_key=args.pause_key,
        mouse_move_interval_sec=args.mouse_interval,
        min_move_pixels=args.min_move_pixels,
        enable_screen_recording=not args.no_video,
        video_output_dir=args.video_dir,
        video_fps=args.video_fps,
        video_monitor_number=args.video_monitor,
    )

    forwarder = LogForwarder(
        config=config,
        on_log=handle_log,
        on_state_change=handle_state_change,
    )

    return args, done_event, forwarder

def main() -> int:

    def handle_log(message: str) -> None:
        print(message, flush=True)

    args, done_event, forwarder = initialize(handle_log)
    print(
        f"[MAIN] Starting session for subject '{args.subject_id}'. "
        f"Press '{args.stop_key}' or Ctrl+C to stop.",
        flush=True,
    )
    forwarder.start(args.subject_id)

    # If start() failed and stayed IDLE, exit immediately
    if done_event.is_set():
        forwarder.shutdown()
        return 1

    try:
        while not done_event.is_set():
            time.sleep(0.2)
    except KeyboardInterrupt:
        print("\n[MAIN] Interrupt received, stopping...", flush=True)
    finally:
        forwarder.shutdown()

    return 0

if __name__ == "__main__":
    sys.exit(main())