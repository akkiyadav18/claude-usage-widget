"""Fetches the current-session usage using the local Claude Code login.

Endpoint: https://api.anthropic.com/api/oauth/usage (the same data the
claude.ai Usage page shows). It is undocumented, so all parsing lives here.
"""

# Tools this file uses (all come built into Python)
import json          # to read the login file and the server's reply (JSON text)
import os            # to find your user folder and join file paths
import time          # to get the current time, to check if the login has expired
import urllib.error  # to recognise web errors (like "login rejected")
import urllib.request  # to send the request to the Claude server
from datetime import datetime  # to turn the reset time text into a real date/time

# Where Claude Code keeps your login: C:\Users\<you>\.claude\.credentials.json
CREDENTIALS_FILE = os.path.join(os.path.expanduser("~"), ".claude", ".credentials.json")
# The web address that returns your usage numbers
USAGE_URL = "https://api.anthropic.com/api/oauth/usage"
# A special label the server needs, telling it we are asking for usage data
BETA_HEADER = "oauth-2025-04-20"


# A custom error type. It carries extra info so the widget knows what to do next.
class UsageError(Exception):
    def __init__(self, message, needs_login=False, retry_after=None):
        super().__init__(message)           # store the error message text
        self.needs_login = needs_login      # True = user must open Claude Code to log in
        self.retry_after = retry_after  # seconds to wait before asking again


# Reads the login token (a secret key) from the login file.
def read_token():
    try:
        # Open the login file and load its contents as data
        with open(CREDENTIALS_FILE, encoding="utf-8") as f:
            data = json.load(f)
    except FileNotFoundError:
        # The file does not exist, so Claude Code has never been logged in here
        raise UsageError("No Claude Code login found. Run 'claude' and log in.", needs_login=True)
    except (OSError, json.JSONDecodeError):
        # The file exists but cannot be opened or read (for example, it is being written right now)
        raise UsageError("Login file could not be read.", needs_login=True)

    # Get the login section from the file. If it is missing, use an empty box instead.
    oauth = data.get("claudeAiOauth") or {}
    # Get the access token (the key) from that section
    token = oauth.get("accessToken")
    if not token:
        # No key was found in the file
        raise UsageError("No access token in login file. Run 'claude' and log in.", needs_login=True)

    # The expiry time is stored in milliseconds, so divide by 1000 to get seconds
    expires_ms = oauth.get("expiresAt")
    if expires_ms and expires_ms / 1000 < time.time():
        # The key's expiry time has already passed, so it no longer works
        raise UsageError("Login expired. Open Claude Code once to refresh it.", needs_login=True)
    # The key is good, so give it back to the caller
    return token


# Asks the Claude server for your usage numbers and returns them in a tidy form.
def fetch_usage():
    """Returns the current session: used %, left %, reset time. Raises UsageError on failure."""
    # Step 1: get the login key
    token = read_token()
    # Step 2: build the request. It is like filling in a form with your key and the label.
    request = urllib.request.Request(
        USAGE_URL,
        headers={
            "Authorization": f"Bearer {token}",   # shows the server who you are
            "anthropic-beta": BETA_HEADER,        # the special label described above
            "Content-Type": "application/json",   # tells the server we accept JSON data
        },
    )
    try:
        # Step 3: send the request and wait up to 15 seconds for the reply
        with urllib.request.urlopen(request, timeout=15) as response:
            # Turn the reply text into Python data (a dictionary)
            payload = json.load(response)
    except urllib.error.HTTPError as e:
        # The server answered, but with an error code
        if e.code in (401, 403):
            # 401/403 means the key was refused
            raise UsageError("Login rejected. Open Claude Code once to refresh it.", needs_login=True)
        if e.code == 429:
            # 429 means "too many requests". The server tells us how long to wait.
            try:
                wait = int(e.headers.get("Retry-After", ""))  # read the wait time in seconds
            except ValueError:
                wait = 600  # no usable wait time from the server: wait 10 minutes
            raise UsageError("Rate limited by server. Will retry automatically.", retry_after=wait)
        # Any other error code
        raise UsageError(f"Server returned error {e.code}.")
    except (urllib.error.URLError, TimeoutError, OSError):
        # No internet, or the server did not answer in time
        raise UsageError("Offline or server unreachable. Will retry automatically.")
    except json.JSONDecodeError:
        # The reply was not in the expected format
        raise UsageError("Unexpected response from server.")
    # Step 4: convert the raw reply into the three numbers the widget needs
    return parse_usage(payload)


# Picks out the numbers we need from the server's reply.
def parse_usage(payload):
    # Get the "five_hour" part, which is the current session. Use an empty box if missing.
    block = payload.get("five_hour") or {}
    # Read the percent used. Prefer the precise number; fall back to the rounded one.
    used = block.get("utilization_precise", block.get("utilization"))
    # Make sure the number is a decimal and stays between 0 and 100
    used = max(0.0, min(100.0, float(used or 0)))
    # Return the three values the widget uses
    return {
        "used": used,                                  # percent used, e.g. 35.0
        "left": 100.0 - used,                          # percent left, e.g. 65.0
        "resets_at": _parse_time(block.get("resets_at")),  # when the session resets
    }


# Turns the reset time text (like "2026-12-16T08:19:59+00:00") into a date/time the computer understands.
def _parse_time(value):
    if not value:
        # No reset time was given
        return None
    try:
        # Read the text and convert it to your own local time zone
        return datetime.fromisoformat(value).astimezone()
    except ValueError:
        # The text was not in a valid date/time format
        return None
