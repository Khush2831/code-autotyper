#!/usr/bin/env python3
"""
Cross-platform Desktop App launcher for Code Autotyper (macOS, Windows, Linux).

Starts the local-only (127.0.0.1) UI server and automatically opens the
interactive control panel in your default web browser.

Usage:
  python3 app.py              # Launch UI (default port 8765, auto-fallback if busy)
  python3 app.py --port 9000  # Use a specific port
  python3 app.py --no-browser # Start without opening a browser tab
"""

from __future__ import annotations

import argparse
import os
import platform
import threading
import time
import webbrowser
from typing import Optional, Sequence

from server import create_http_server


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Launch the Code Autotyper desktop app (macOS / Windows / Linux)."
    )
    parser.add_argument(
        "--port",
        type=int,
        default=8765,
        help="Preferred local port (default: 8765; falls back to an open port if busy).",
    )
    parser.add_argument(
        "--no-browser",
        action="store_true",
        help="Start server without automatically opening a browser window.",
    )
    return parser.parse_args(argv)


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = parse_args(argv)

    try:
        server = create_http_server(host="127.0.0.1", port=args.port)
    except OSError:
        # Preferred port is busy; let the OS pick a free port automatically.
        server = create_http_server(host="127.0.0.1", port=0)

    actual_port = server.server_address[1]
    url = f"http://127.0.0.1:{actual_port}"

    print("=" * 56, flush=True)
    print(f"  Code Autotyper ({platform.system()} | Python {platform.python_version()})", flush=True)
    print(f"  App URL: {url}", flush=True)
    print("  Controls: [F8] Pause/Resume | [F9] Emergency Stop", flush=True)
    print("  Press Ctrl+C or click 'Quit App' in the UI to exit.", flush=True)
    print("=" * 56, flush=True)

    if platform.system() == "Linux" and os.environ.get("XDG_SESSION_TYPE", "").lower() == "wayland":
        print(
            "Note: Wayland session detected. X11/XWayland is recommended for global "
            "keystroke injection with pynput.",
            flush=True,
        )

    if not args.no_browser:
        def _open() -> None:
            time.sleep(0.35)
            webbrowser.open(url)

        threading.Thread(target=_open, daemon=True).start()

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nExiting Code Autotyper.", flush=True)
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
