# Claude Usage Widget

A small Windows taskbar (system tray) widget that shows how much of your Claude usage you have used and how much is left, using the same numbers as claude.ai → Settings → Usage.

## Setup (one time)

1. Install Python 3.10 or newer from python.org (tick "Add Python to PATH").
2. Install Claude Code and log in once with `claude`, so the login file exists at `%USERPROFILE%\.claude\.credentials.json`.
3. In this folder run:
   ```
   pip install -r requirements.txt
   ```

## Run

Double-click `run_widget.bat`. A coloured circle appears in the tray (click the ^ arrow if hidden). It shows the current-session percentage.

- **Click the tray icon** or choose **Show**: opens the popup with both limits.
- **Hover** the icon: tooltip shows session used / left.
- **Refresh**: fetches now (also automatic every 2 minutes).
- **Quit**: closes the widget.

Colours: green under 75% used, amber 75–89%, red 90% and above.

## How it works

- `usage_api.py` reads your Claude Code access token from `.credentials.json` and calls `https://api.anthropic.com/api/oauth/usage` in the background. No browser or terminal is opened.
- `widget.py` draws the tray icon and popup.

## Notes and limits

- The usage endpoint is **undocumented**. If Anthropic changes it, only `usage_api.py` needs fixing.
- The widget reads the login that Claude Code keeps. If it shows "Login expired", open Claude Code once so it refreshes the login, then press Refresh.
- The "Extra usage spent" amount assumes the value is in minor units (cents). Verify against the Usage page before relying on it.
- Not yet done: start-with-Windows and packaging to a single .exe (PyInstaller).
