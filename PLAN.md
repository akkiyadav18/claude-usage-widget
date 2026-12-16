# Claude Usage Widget: Build Plan

## Goal
A medium-sized Windows taskbar (system tray) widget that shows, live, the same usage numbers as claude.ai → Settings → Usage: how much is used, how much is left, and when each limit resets.

## Approach: direct call
The Usage page and Claude Code's `/usage` command both get their numbers from one background web request. The widget makes that same request itself, so it:
- does not open a browser,
- does not start a terminal or a Claude Code session,
- runs in under a second.

The one risk is that the endpoint is undocumented, so all of its code is kept in one file.

## What we found
- Login: Claude Code keeps an OAuth access token in `%USERPROFILE%\.claude\.credentials.json`. The widget reads it; nothing is typed in or stored elsewhere.
- Endpoint: `https://api.anthropic.com/api/oauth/usage`, found in the installed Claude Code program. It returned HTTP 200 with:
  - `five_hour`: current session, percent used, reset time
  - `seven_day`: weekly limit, percent used, reset time
  - `extra_usage`: whether extra usage is on, and credits spent

## Architecture
| File | Role |
|---|---|
| `usage_api.py` | Reads the login, calls the endpoint, turns the reply into `used` / `left` / reset time. The only file that knows the endpoint. |
| `widget.py` | Tray icon (coloured circle with session %), tooltip, and a popup with a bar for each limit. Refreshes in the background every 2 minutes. |
| `run_widget.bat` | Starts the widget with no console window. |
| `requirements.txt` | `pystray` (tray icon) and `Pillow` (drawing the icon). |
| `README.md` | Setup and usage for you. |

Design rules:
- Network calls run in background threads. Tkinter is only touched from the main thread, through a queue.
- Colours: green under 75% used, amber 75–89%, red at 90% and above.
- Errors are shown in the popup with a clear message, and the widget keeps retrying.

## Steps and status

1. **Find the endpoint.** Done. Found in the Claude Code program, confirmed with a live read-only request.
2. **Authentication.** Done. Uses the existing Claude Code login. No password or cookie is stored.
3. **Fetch module (`usage_api.py`).** Done. Handles: missing login, expired login (401/403), rate limit (429), offline, and bad responses.
4. **Tray app and popup (`widget.py`).** Written. Starts without errors (checked for 8 seconds). **Not yet checked by eye:** the popup position over the taskbar and the look at different screen scalings.
5. **UI.** Written: per limit a label, "X% used · Y% left", a bar, and "Resets in …".
6. **Launcher and docs.** Done: `run_widget.bat`, `README.md`.
7. **Still to do:**
   - Look at the popup on your screen and adjust the position and size.
   - Start with Windows (a shortcut in the Startup folder).
   - Right-click menu polish, and an optional notification near the limit.
   - Package as a single `.exe` with PyInstaller.
   - Check the "Extra usage" amount against the Usage page. The code assumes the value is in cents.

## Verification
- Live check done: the widget's numbers come from the same endpoint the Usage page uses. Compare them with claude.ai → Settings → Usage at the same moment.
- Still to test: expired login, going offline, and the reset rolling over to 0%.
- Still to test: popup position, and a restart.

## Known risks
- The endpoint is undocumented. If it changes, only `usage_api.py` needs updating.
- The login token expires. Opening Claude Code refreshes it. The widget then shows "Login expired" until that happens.
