import time

from client.main_headless import intialize

# def handle_log(message: str) -> None:
#     print(message, flush=True)

def main() -> int:
    args, done_event, forwarder = intialize()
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