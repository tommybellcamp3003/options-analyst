"""One-click launcher: start the dashboard and open it in the browser.

Used by the double-click start files (start-windows.bat, start-mac.command).
Run by hand with ``python -m options_analyst.launch``.

- Works from the project folder, so the database, ``.env`` and ``var/`` are
  always found in the same place no matter where it was launched from.
- If the dashboard is already running, it only opens the browser tab.
- Listens on 127.0.0.1 only: the dashboard is not reachable from other
  computers on the network.
"""
from __future__ import annotations

import argparse
import os
import socket
import threading
import time
import webbrowser
from pathlib import Path

HOST = "127.0.0.1"
DEFAULT_PORT = 8000
PROJECT_ROOT = Path(__file__).resolve().parent.parent


def port_in_use(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex((host, port)) == 0


def open_when_ready(url: str, host: str, port: int, timeout: float = 60.0) -> threading.Thread:
    """Open the browser as soon as the server accepts connections."""

    def _wait_and_open() -> None:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if port_in_use(host, port):
                webbrowser.open(url)
                return
            time.sleep(0.3)

    t = threading.Thread(target=_wait_and_open, daemon=True)
    t.start()
    return t


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Start the Options Analyst dashboard and open it in the browser.")
    ap.add_argument("--port", type=int, default=int(os.environ.get("OA_PORT", DEFAULT_PORT)))
    ap.add_argument("--no-browser", action="store_true", help="start the server without opening a browser tab")
    args = ap.parse_args(argv)

    url = f"http://{HOST}:{args.port}"
    os.chdir(PROJECT_ROOT)

    if port_in_use(HOST, args.port):
        print(f"The dashboard is already running. Opening {url}")
        if not args.no_browser:
            webbrowser.open(url)
        return 0

    import uvicorn

    print("Starting Options Analyst (research and paper trading only)...")
    print(f"Dashboard: {url}")
    print("Keep this window open while you use the dashboard. Close it to stop the app.")
    if not args.no_browser:
        open_when_ready(url, HOST, args.port)
    uvicorn.run("options_analyst.api:app", host=HOST, port=args.port, log_level="warning")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
