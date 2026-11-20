"""
Local-only (127.0.0.1) HTTP JSON API + Web UI server for the cross-platform
Code Autotyper app (macOS, Windows, Linux).

Endpoints:
  GET  /         - Built-in dark-mode desktop UI (ui.html)
  GET  /health   - Service health check
  GET  /info     - Host OS, available backends, and macOS Accessibility status
  GET  /status   - Live status, countdown, and % progress of active/last job
  POST /type     - Start typing a code payload asynchronously
  POST /pause    - Pause active typing job
  POST /resume   - Resume paused typing job
  POST /stop     - Abort active typing job
  POST /shutdown - Cleanly shut down the local app server
"""

from __future__ import annotations

import json
import platform
import sys
import threading
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from autotyper import MAX_WPM, SessionStatus, TyperConfig, TypingSession, timing_for_wpm
from backends import (
    AccessibilityPermissionError,
    check_macos_accessibility,
    create_backend,
    get_available_backends,
)

_BASE_DIR = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
UI_HTML_PATH = _BASE_DIR / "ui.html"


class JobManager:
    """Manages a single active TypingSession safely across HTTP handler threads."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._session: Optional[TypingSession] = None
        self._thread: Optional[threading.Thread] = None

    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def get_status(self) -> Dict[str, Any]:
        with self._lock:
            if self._session is None:
                return SessionStatus().to_dict()
            return self._session.status.to_dict()

    def start_job(self, payload: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        code = payload.get("code")
        if not isinstance(code, str) or not code:
            return HTTPStatus.BAD_REQUEST, {"error": "'code' must be a non-empty string."}

        mode = str(payload.get("mode", "vscode"))
        if mode not in ("vscode", "raw"):
            return HTTPStatus.BAD_REQUEST, {"error": "'mode' must be 'vscode' or 'raw'."}

        remote_os = str(payload.get("remote_os", "win"))
        if remote_os not in ("win", "mac"):
            return HTTPStatus.BAD_REQUEST, {"error": "'remote_os' must be 'win' or 'mac'."}

        backend_name = str(payload.get("backend", "auto"))
        if backend_name not in ("auto", "quartz", "win32", "pynput", "dryrun"):
            return HTTPStatus.BAD_REQUEST, {"error": "Invalid 'backend'."}

        if "wpm" in payload and payload["wpm"] is not None:
            wpm = float(payload["wpm"])
            if wpm <= 0 or wpm > MAX_WPM:
                return HTTPStatus.BAD_REQUEST, {
                    "error": f"'wpm' must be between 1 and {int(MAX_WPM)}."
                }
            char_delay, key_dwell, shift_settle, symbol_delay, key_step_delay = timing_for_wpm(wpm)
        else:
            cps = float(payload.get("cps", 16.0))
            if cps <= 0:
                return HTTPStatus.BAD_REQUEST, {"error": "'cps' must be > 0."}
            char_delay, key_dwell, shift_settle, symbol_delay, key_step_delay = timing_for_wpm(
                min(cps * 12.0, MAX_WPM)
            )

        config = TyperConfig(
            mode=mode,
            remote_os=remote_os,
            backend=backend_name,
            char_delay=char_delay,
            key_dwell=key_dwell,
            shift_settle=shift_settle,
            symbol_delay=symbol_delay,
            key_step_delay=key_step_delay,
            newline_delay=float(payload.get("newline_delay", 0.16)),
            natural_pacing=bool(payload.get("natural_pacing", True)),
            tab_size=int(payload.get("tab_size", 4)),
            keep_tabs=bool(payload.get("keep_tabs", False)),
            clear_auto_indent=bool(payload.get("clear_auto_indent", True)),
            dismiss_autocomplete=bool(payload.get("dismiss_autocomplete", True)),
            eof_strip_autoclose=bool(payload.get("eof_strip_autoclose", False)),
            normalize_ascii=bool(payload.get("normalize_ascii", True)),
            countdown=max(0, int(payload.get("countdown", 10))),
        )

        with self._lock:
            if self.is_running():
                return HTTPStatus.CONFLICT, {
                    "error": "A typing job is already running. Click Stop first."
                }

            try:
                backend = create_backend(config.backend)
            except (AccessibilityPermissionError, RuntimeError, ValueError) as exc:
                return HTTPStatus.BAD_REQUEST, {"error": str(exc)}

            session = TypingSession(config, backend=backend)
            self._session = session

            def _worker() -> None:
                try:
                    session.run_text(code, enable_hotkeys=True)
                except Exception as exc:
                    session.status.state = "error"
                    session.status.error = str(exc)

            thread = threading.Thread(target=_worker, daemon=True)
            self._thread = thread
            thread.start()

            return HTTPStatus.ACCEPTED, {
                "ok": True,
                "backend": backend.name,
                "status": session.status.to_dict(),
            }

    def pause(self) -> Dict[str, Any]:
        with self._lock:
            if self._session:
                self._session.pause()
            return self.get_status()

    def resume(self) -> Dict[str, Any]:
        with self._lock:
            if self._session:
                self._session.resume()
            return self.get_status()

    def stop(self) -> Dict[str, Any]:
        with self._lock:
            if self._session:
                self._session.stop()
            return self.get_status()


def create_http_server(
    host: str = "127.0.0.1",
    port: int = 8765,
    manager: Optional[JobManager] = None,
) -> ThreadingHTTPServer:
    job_manager = manager or JobManager()
    server_ref: Dict[str, Optional[ThreadingHTTPServer]] = {"server": None}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:
            return

        def _send_json(self, code: int, body: Dict[str, Any]) -> None:
            raw = json.dumps(body).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def _read_json(self) -> Optional[Dict[str, Any]]:
            length = int(self.headers.get("Content-Length", "0"))
            if length == 0:
                return {}
            if length > 2 * 1024 * 1024:
                self._send_json(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, {"error": "Payload too large."})
                return None
            try:
                data = json.loads(self.rfile.read(length).decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": f"Invalid JSON: {exc}"})
                return None
            if not isinstance(data, dict):
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "JSON root must be an object."})
                return None
            return data

        def do_GET(self) -> None:
            if self.path in ("/", "/index.html"):
                if not UI_HTML_PATH.is_file():
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "ui.html not found"})
                    return
                html = UI_HTML_PATH.read_bytes()
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(html)))
                self.end_headers()
                self.wfile.write(html)
            elif self.path == "/health":
                self._send_json(HTTPStatus.OK, {"ok": True, "service": "code-autotyper"})
            elif self.path == "/info":
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "host_os": platform.system(),
                        "python": platform.python_version(),
                        "backends": get_available_backends(),
                        "macos_accessibility": check_macos_accessibility(),
                    },
                )
            elif self.path == "/status":
                self._send_json(HTTPStatus.OK, job_manager.get_status())
            else:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})

        def do_POST(self) -> None:
            if self.path == "/type":
                payload = self._read_json()
                if payload is None:
                    return
                code, resp = job_manager.start_job(payload)
                self._send_json(code, resp)
            elif self.path == "/pause":
                self._send_json(HTTPStatus.OK, job_manager.pause())
            elif self.path == "/resume":
                self._send_json(HTTPStatus.OK, job_manager.resume())
            elif self.path == "/stop":
                self._send_json(HTTPStatus.OK, job_manager.stop())
            elif self.path == "/shutdown":
                job_manager.stop()
                self._send_json(HTTPStatus.OK, {"ok": True, "message": "Shutting down..."})
                srv = server_ref["server"]
                if srv is not None:
                    threading.Thread(target=srv.shutdown, daemon=True).start()
            else:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})

    server = ThreadingHTTPServer((host, port), Handler)
    server_ref["server"] = server
    return server


def run_server(port: int = 8765) -> None:
    server = create_http_server(host="127.0.0.1", port=port)
    actual_port = server.server_address[1]
    print(f"Code Autotyper App listening on http://127.0.0.1:{actual_port}", flush=True)
    print("Press Ctrl+C to quit.", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nServer stopped.", flush=True)
    finally:
        server.server_close()
