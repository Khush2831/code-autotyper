# Code Autotyper — Cross-Platform App (macOS, Windows, Linux)

A lightweight, cross-platform desktop app, CLI, and local HTTP API that types code or text character-by-character using native OS hardware-style keystrokes — preserving exact syntax and indentation across local editors and Remote Desktop sessions (RDP, AnyDesk, RustDesk, TeamViewer, Parsec, VNC).

## Features

- **Cross-Platform Native Backends**:
  - **macOS (`QuartzBackend`)**: Hardware-style `CGEvent` virtual keycodes + genuine `kCGEventFlagsChanged` modifier events + Unicode metadata (works in both Scancode-mode and Unicode-mode RDP clients).
  - **Windows (`Win32Backend`)**: Native Win32 `SendInput` via Python's built-in `ctypes` with hardware scan codes (`KEYEVENTF_SCANCODE`) — **zero `pip install` needed on Windows**.
  - **Linux (`PynputBackend`)**: X11/XWayland keystroke injection via `pynput`.
- **Smart Code Editor Compatibility**:
  - Clears editor auto-indentation on new lines without ever deleting newlines (`Home -> Shift+End -> Delete` on Windows/Linux, `Cmd+Left -> Cmd+Shift+Right -> Delete` on macOS).
  - Optional EOF auto-close bracket/quote stripping (`--eof-strip-autoclose`) for typing cleanly into new/empty files without changing editor settings.
  - Dismisses IntelliSense/autocomplete popups (`Esc` before `Enter`), expands tabs to spaces, and normalizes smart quotes / CRLF to plain ASCII.
- **Full Desktop Web UI**: Dark-mode control panel with file upload / drag-and-drop, WPM slider (`25–2000 WPM`), countdown timer, live progress bar, and Pause/Resume/Stop controls.
- **Global Safety Hotkeys**: **`F8`** (Pause/Resume) and **`F9`** (Emergency Stop) on all three operating systems.

---

## Step-by-Step Setup & Launch (From Scratch)

### 1. Clone the Repository

```bash
git clone https://github.com/Khush2831/code-autotyper.git
cd code-autotyper
```

*(Make sure Python **3.9 or newer** is installed: check with `python3 --version` on macOS/Linux or `py -3 --version` on Windows.)*

---

### 2. Platform-Specific Setup & Launch

#### macOS

1. **Install dependencies** (creates a clean virtual environment — or use system Python if `Quartz` and `pynput` are already installed):
   ```bash
   python3 -m venv .venv
   source .venv/bin/activate
   pip install -r requirements.txt
   ```
2. **Grant macOS Accessibility Permission** *(required once so macOS allows keystrokes)*:
   - Open **System Settings → Privacy & Security → Accessibility**.
   - Enable **Terminal** (or iTerm / VS Code, whichever app launches Python).
   - Restart your terminal if you just toggled it on.
3. **Launch the Desktop App**:
   ```bash
   python3 app.py
   ```
   *(Or simply double-click **`Launch-Mac.command`** in Finder.)*

#### Windows

1. **No `pip install` required!** Windows uses Python's built-in `ctypes` Win32 `SendInput` backend and `GetAsyncKeyState` hotkeys.
2. **Launch the Desktop App**:
   ```bat
   py -3 app.py
   ```
   *(Or simply double-click **`Launch-Windows.bat`** in File Explorer.)*

#### Linux (X11 / XWayland)

1. **Make the launcher executable and run** (auto-creates `.venv` and installs `pynput`):
   ```bash
   chmod +x launch-linux.sh
   ./launch-linux.sh
   ```
   Or manually:
   ```bash
   python3 -m venv .venv
   source .venv/bin/activate
   pip install -r requirements.txt
   python3 app.py
   ```
   > **Wayland note:** Global keystroke injection via `pynput` requires an X11 session (or running your target app under XWayland).

---

## Using the Desktop App UI

When `app.py` starts, it opens **`http://127.0.0.1:8765`** automatically (if port `8765` is busy, it picks an open port and prints the URL).

1. **Paste code/text** into the editor box, click **Open File...**, or **drag-and-drop** any source file.
2. **Configure settings**:
   - **Speed (WPM)**: `15` to `2000` WPM (`80–120` WPM is ideal for Remote Desktop; `500–2000` WPM works great locally).
   - **Countdown (seconds)**: Default `10s` so you have time to focus your target editor window.
   - **Target Editor Mode**:
     - `Smart Code Editor (VS Code / IDE)` — Clears auto-indent, dismisses autocomplete, and strips auto-closed brackets/quotes.
     - `Raw Keystrokes` — Types every character and newline verbatim (best for plain text or if editor auto-indent/auto-close are turned off).
   - **Target Machine OS**:
     - `Windows / Linux` — Uses `Home -> Shift+End -> Delete` for auto-indent clearing (use this when typing into a Windows/Linux Remote Desktop from a Mac!).
     - `macOS` — Uses `Cmd+Left -> Cmd+Shift+Right -> Delete`.
   - **Keystroke Backend**: Leave on `Auto (Recommended)`.
3. Click **Confirm & Start (10s Countdown)** and immediately click inside your target editor window (into a fresh/empty file if *Strip auto-closed brackets/quotes* is checked).
4. **Live controls while typing**:
   - **`F8`** (or UI **Pause / Resume** button) — Pause or resume typing.
   - **`F9`** (or UI **Emergency Stop** button) — Abort immediately.
   - **Quit App** (or `Ctrl+C` in terminal) — Shut down the local server.

---

## All CLI Commands Reference

### 1. Launch Desktop App (`app.py`)

```bash
# Standard launch (opens browser UI on http://127.0.0.1:8765)
python3 app.py

# Custom port
python3 app.py --port 9000

# Headless API mode (do not open browser)
python3 app.py --no-browser --port 8765
```

### 2. Quick File Runner (`run.py`)

Defaults to `input_code.txt`, `10s` countdown, `vscode` mode, and EOF auto-close stripping:

```bash
# Preview only (no keystrokes sent)
python3 run.py --dry-run

# Type input_code.txt into a Windows/Linux Remote Desktop (interactive confirmation)
python3 run.py --remote-os win --wpm 95 --countdown 10

# Type a specific file into local macOS VS Code (skip Enter confirmation with --yes)
python3 run.py path/to/file.py --remote-os mac --wpm 180 --countdown 10 --yes

# Fast local run (up to 2000 WPM)
python3 run.py path/to/file.py --remote-os mac --wpm 1200 --countdown 5 --yes

# Launch Web UI via run.py
python3 run.py --ui
```

### 3. Full CLI Engine (`autotyper.py`)

```bash
# Dry-run preview with stats & warnings
python3 autotyper.py sample.py --dry-run

# Type from a file with full control
python3 autotyper.py sample.py \
  --mode vscode \
  --remote-os win \
  --wpm 95 \
  --eof-strip-autoclose \
  --newline-delay 0.16 \
  --countdown 10

# Type directly from macOS clipboard (reads locally via pbpaste, types via keystrokes)
python3 autotyper.py --clipboard --remote-os win --wpm 95 --eof-strip-autoclose

# Pipe from stdin
cat sample.py | python3 autotyper.py - --mode raw --wpm 120

# Keep literal Tab characters (useful for Makefiles / Go)
python3 autotyper.py Makefile --keep-tabs --mode raw

# Force a specific backend (auto | quartz | win32 | pynput | dryrun)
python3 autotyper.py sample.py --backend pynput --wpm 90

# Run local HTTP JSON API server directly
python3 autotyper.py --serve --port 8765
```

---

## Local HTTP JSON API Reference

Start the server (`python3 app.py --no-browser --port 8765`), bound strictly to `127.0.0.1`:

| Method | Endpoint | Description |
| --- | --- | --- |
| `GET` | `/` | Built-in Web UI |
| `GET` | `/health` | Health check |
| `GET` | `/info` | Host OS, Python version, available backends, macOS Accessibility status |
| `GET` | `/status` | Live job state (`idle`, `countdown`, `typing`, `paused`, `completed`, `stopped`, `error`), countdown, and `%` |
| `POST` | `/type` | Start a background typing job |
| `POST` | `/pause` | Pause active job |
| `POST` | `/resume` | Resume paused job |
| `POST` | `/stop` | Stop active job |
| `POST` | `/shutdown` | Shut down the local server |

Example `curl` commands:

```bash
# Check host info & macOS Accessibility status
curl http://127.0.0.1:8765/info

# Start typing a snippet
curl -X POST http://127.0.0.1:8765/type \
  -H "Content-Type: application/json" \
  -d '{
    "code": "def hello():\n    print(\"Hello!\")\n",
    "mode": "vscode",
    "remote_os": "win",
    "wpm": 95,
    "eof_strip_autoclose": true,
    "countdown": 5
  }'

# Poll live progress
curl http://127.0.0.1:8765/status

# Pause / Resume / Emergency Stop
curl -X POST http://127.0.0.1:8765/pause
curl -X POST http://127.0.0.1:8765/resume
curl -X POST http://127.0.0.1:8765/stop
```

---

## Running Unit Tests

```bash
python3 -m unittest test_autotyper.py -v
```

---

## Optional: Build Standalone Executables (`.exe` / `.app`)

To package the app into a single standalone binary with PyInstaller:

```bash
pip install pyinstaller

# macOS / Linux
pyinstaller --onefile --add-data "ui.html:." --name CodeAutotyper app.py

# Windows
pyinstaller --onefile --add-data "ui.html;." --name CodeAutotyper app.py
```

The standalone executable will be created in `dist/`.

---

## Project Structure

```text
code-autotyper/
├── app.py                # Cross-platform desktop app launcher (opens Web UI)
├── ui.html               # Dark-mode web control panel
├── server.py             # Local-only (127.0.0.1) HTTP JSON API & job manager
├── autotyper.py          # Core text normalizer, action planner, session runner & CLI
├── backends.py           # Native macOS Quartz, Windows SendInput, Linux pynput & DryRun backends
├── keymaps.py            # Complete 95-char US-ANSI macOS virtual keycode table
├── run.py                # Quick staging runner (defaults to input_code.txt & 10s countdown)
├── input_code.txt        # Staging file for quick runs
├── sample.py             # Sample Python test file
├── test_autotyper.py     # Unit test suite (14 tests)
├── Launch-Mac.command    # One-click macOS launcher
├── Launch-Windows.bat    # One-click Windows launcher
├── launch-linux.sh       # One-click Linux launcher
├── requirements.txt      # Platform-conditional Python dependencies
└── README.md             # Full documentation
```

---

## Troubleshooting

- **macOS types nothing (`AXIsProcessTrusted = False`)**: Enable your terminal app under **System Settings → Privacy & Security → Accessibility** and restart the terminal.
- **Shifted symbols or indentation drift over slow RDP**: Lower WPM to `70–100`, ensure your macOS RDP client uses **Scancode** keyboard mode, and set **Target Machine OS** to `Windows / Linux`.
- **Duplicate closing brackets (`}}` or `))`)**: When typing into a new/empty file, keep **Strip auto-closed brackets/quotes** enabled. When inserting into the middle of an existing file, uncheck it and disable `editor.autoClosingBrackets` / `editor.autoClosingQuotes` in VS Code.
- **Port 8765 already in use**: `app.py` automatically falls back to an available port and prints the new URL.
