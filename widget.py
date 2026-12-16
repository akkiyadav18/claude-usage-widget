"""Claude usage widget.

A strip on the Windows taskbar, always visible, showing the current session's
usage percentage, a segmented bar, and the reset time.
Right-click the strip for Refresh / Quit.

Run with:  pythonw widget.py   (no console window)
"""

# ---- Tools this file uses ----
import ctypes            # lets Python call Windows' own functions (to place the strip on the taskbar)
import queue             # a mailbox: background work drops results here for the screen to pick up
import threading         # lets the internet request run in the background without freezing the screen
import time              # to get the current time
from ctypes import wintypes  # Windows data types used with ctypes

import tkinter as tk     # the library that draws windows, buttons and shapes

from usage_api import UsageError, fetch_usage  # our own file: the code that fetches usage numbers

# ---- Settings you can change ----
REFRESH_SECONDS = 240       # fetch usage every 4 minutes normally
FAST_REFRESH_SECONDS = 120  # every 2 minutes once the session is at HIGH_USAGE_PERCENT or more
HIGH_USAGE_PERCENT = 90     # the "high usage" level that switches to the faster refresh
CHECK_MS = 15000            # how often to check whether a refresh is due (15 seconds)
KEEP_VISIBLE_MS = 500       # re-place and re-raise the strip this often (half a second)
STRIP_W = 360               # width of the strip in pixels
SEGMENTS = 20               # number of small blocks in the bar

# ---- Colours (written as #RRGGBB) ----
STRIP_BG = "#000000"  # Windows lightens child windows by 16 levels; this displays as the taskbar's #101010
SEG_EMPTY = "#3a414b"  # grey for the blocks that are not filled
TEXT = "#f2f4f7"       # almost white for the main text
MUTED = "#9aa3ad"      # light grey for the small labels
TEAL = "#3fa796"       # green-teal for normal usage (below 75%)
AMBER = "#f5a524"      # orange for medium usage (75% to 89%)
ROSE = "#ef4444"       # red for high usage (90% and above)
RED_TEXT = "#ff6b6b"   # red for error messages

# ---- Windows functions and constants (numbers Windows uses internally) ----
user32 = ctypes.windll.user32  # the Windows library that handles windows on screen
GWL_STYLE = -16                # code to ask for a window's style settings
WS_POPUP = 0x80000000          # style meaning "a floating pop-up window"
WS_CHILD = 0x40000000          # style meaning "a window that sits inside another window"
HWND_TOP = 0                   # place the window at the top of the stack
HWND_TOPMOST = -1              # place the window above all other windows
SWP_NOSIZE = 0x0001            # flag: do not change the window's size
SWP_NOMOVE = 0x0002            # flag: do not change the window's position
SWP_NOACTIVATE = 0x0010        # flag: do not make the window the active one
SWP_SHOWWINDOW = 0x0040        # flag: make sure the window is shown
SWP_FRAMECHANGED = 0x0020      # flag: apply the style change right away


# Picks the bar colour based on how much of the session is used.
def fill_color(used):
    if used >= 90:      # 90% or more used
        return ROSE     # red
    if used >= 75:      # 75% to 89% used
        return AMBER    # orange
    return TEAL         # under 75% used: green-teal


# A rectangle with four edges (left, top, right, bottom), used by Windows functions.
class RECT(ctypes.Structure):
    _fields_ = [("left", wintypes.LONG), ("top", wintypes.LONG),
                ("right", wintypes.LONG), ("bottom", wintypes.LONG)]


# Finds the taskbar and the clock/tray area and returns their rectangles (positions on screen).
def taskbar_geometry():
    """Returns (taskbar_rect, tray_rect) in screen pixels, or None if not found."""
    # Find the taskbar window by its Windows name
    taskbar = user32.FindWindowW("Shell_TrayWnd", None)
    if not taskbar:
        # Taskbar not found
        return None
    # Find the tray area (the clock and icons at the right end of the taskbar)
    tray = user32.FindWindowExW(taskbar, None, "TrayNotifyWnd", None)
    # Make two empty rectangles to fill with the positions
    tb_rect, tray_rect = RECT(), RECT()
    # Fill in the taskbar's position
    user32.GetWindowRect(taskbar, ctypes.byref(tb_rect))
    if tray:
        # Fill in the tray's position
        user32.GetWindowRect(tray, ctypes.byref(tray_rect))
    else:
        # No tray found: use the taskbar's position instead
        tray_rect = tb_rect
    return tb_rect, tray_rect


# The main widget. It holds the window, the drawing, and the background refresh.
class UsageWidget:
    def __init__(self):
        try:
            # Tell Windows this program handles screen scaling itself, so text looks sharp
            ctypes.windll.shcore.SetProcessDpiAwareness(1)  # crisp text on scaled screens
        except Exception:
            pass  # if this fails on an older Windows, just carry on

        self.events = queue.Queue()     # the mailbox for results from the background work
        self.next_fetch_at = 0.0        # do not send requests before this time (server asked us to wait)
        self.last_request_at = 0.0      # the time the last request was sent
        self.state = None               # what to show: None (loading), ("data", ...) or ("error", ...)
        self.root = tk.Tk()             # create the main (hidden) window that runs everything
        self.root.withdraw()            # hide the main window; only the strip will show

        self.build_strip()              # create the strip on the taskbar

        # Schedule the repeating jobs. "after" means "run this after N milliseconds".
        self.root.after(200, self.poll_events)       # check the mailbox every 0.2 seconds
        self.root.after(KEEP_VISIBLE_MS, self.keep_visible)  # keep the strip on top
        self.root.after(CHECK_MS, self.auto_refresh)         # check if a refresh is due
        self.refresh()                               # fetch the first numbers right away

    # ---------- taskbar strip ----------
    # Creates the strip window, its drawing area, and the right-click menu.
    def build_strip(self):
        geo = self._safe_taskbar_geometry()          # find the taskbar's size
        # The strip is as tall as the taskbar. If the taskbar is not found, use 40 pixels.
        self.strip_h = (geo[0].bottom - geo[0].top) if geo else 40

        # Create the strip window. It is a Toplevel: a separate window under the main one.
        self.strip = tk.Toplevel(self.root)
        self.strip.overrideredirect(True)  # no title bar or buttons on the window
        self.strip.configure(bg=STRIP_BG)  # set the background colour
        # The drawing area (a canvas) that we paint the numbers and bar on
        self.strip_canvas = tk.Canvas(self.strip, width=STRIP_W, height=self.strip_h,
                                      bg=STRIP_BG, highlightthickness=0, bd=0)
        self.strip_canvas.pack()  # put the canvas inside the strip
        self.strip.geometry(f"{STRIP_W}x{self.strip_h}+0+0")  # set the size and a starting position
        self.strip.update()  # make sure the window exists before we get its handle

        # Right-click menu: the only controls (no tray icon)
        self.menu = tk.Menu(self.strip, tearoff=0)  # create an empty menu
        self.menu.add_command(label="Refresh now", command=self.refresh)  # menu item: fetch now
        self.menu.add_separator()                   # a line between the items
        self.menu.add_command(label="Quit", command=self.quit)            # menu item: close the widget
        # When the right mouse button is clicked on the strip, show the menu there
        self.strip_canvas.bind("<Button-3>", lambda e: self.menu.tk_popup(e.x_root, e.y_root))

        # Get the Windows ID number of the strip window (needed for the Windows functions)
        self.hwnd = int(self.strip.wm_frame(), 16)
        self.embedded = self.embed_in_taskbar()  # try to attach the strip inside the taskbar
        self.last_pos = None                     # remember the last position we set (to avoid useless moves)
        self.place_strip()                       # move the strip to the right spot
        self.draw_strip()                        # paint the strip for the first time

    # Calls the taskbar-finding code, and if it fails, returns None instead of crashing.
    @staticmethod
    def _safe_taskbar_geometry():
        try:
            return taskbar_geometry()
        except Exception:
            return None

    # Makes the strip a "child" of the taskbar, so it is drawn inside the taskbar row.
    def embed_in_taskbar(self):
        """Make the strip a child of the taskbar so it is drawn inside the taskbar row."""
        taskbar = user32.FindWindowW("Shell_TrayWnd", None)  # find the taskbar
        if not taskbar:
            return False  # no taskbar: we cannot embed, so report failure
        # Read the strip's current style settings
        style = user32.GetWindowLongW(self.hwnd, GWL_STYLE) & 0xFFFFFFFF
        # Change the style from "pop-up" to "child" (remove one, add the other)
        style = ((style & ~WS_POPUP) | WS_CHILD) & 0xFFFFFFFF
        if style >= 0x80000000:  # convert back to a signed 32-bit value
            style -= 0x100000000
        user32.SetWindowLongW(self.hwnd, GWL_STYLE, style)  # save the new style
        user32.SetParent(self.hwnd, taskbar)                # attach the strip to the taskbar
        return True  # embedding worked

    # Moves the strip so it sits just left of the clock and tray icons.
    def place_strip(self):
        """Keeps the strip just left of the clock and tray icons. Moves only when needed."""
        geo = self._safe_taskbar_geometry()  # find the taskbar and tray positions
        if geo:
            tb, tray = geo
            x = tray.left - STRIP_W - 8  # left edge: 8 pixels left of the tray
            y = tb.top                   # top edge: the top of the taskbar
        else:  # fallback if the taskbar cannot be found
            # Guess a spot near the bottom-right of the screen
            x = self.root.winfo_screenwidth() - STRIP_W - 260
            y = self.root.winfo_screenheight() - self.strip_h
            tb = None

        if self.embedded and tb:
            # Inside the taskbar, positions are counted from the taskbar's corner
            pos = (x - tb.left, y - tb.top)
            if pos != self.last_pos:  # only move if the position has changed
                self.last_pos = pos
                # Move and resize the strip to the new spot
                user32.SetWindowPos(self.hwnd, HWND_TOP, pos[0], pos[1], STRIP_W, self.strip_h,
                                    SWP_NOACTIVATE | SWP_SHOWWINDOW | SWP_FRAMECHANGED)
        else:
            # Not embedded: use plain screen positions
            pos = (x, y)
            if pos != self.last_pos:  # only move if the position has changed
                self.last_pos = pos
                self.strip.geometry(f"{STRIP_W}x{self.strip_h}+{x}+{y}")

    # Runs every half second. Keeps the strip on top of the taskbar's other items.
    def keep_visible(self):
        """The taskbar and its task list can be drawn over the strip. Re-raise it regularly."""
        self.place_strip()  # move it back to the right spot if needed
        if self.embedded:
            # Bring the strip to the front of the taskbar's windows
            user32.SetWindowPos(self.hwnd, HWND_TOP, 0, 0, 0, 0,
                                SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_SHOWWINDOW)
        else:
            # Not embedded: keep it above all other windows
            user32.SetWindowPos(self.hwnd, HWND_TOPMOST, 0, 0, 0, 0,
                                SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)
        # Schedule the next run of this same job
        self.root.after(KEEP_VISIBLE_MS, self.keep_visible)

    # Draws everything on the strip based on the current state (loading, error, or data).
    def draw_strip(self):
        c = self.strip_canvas     # shorter name for the drawing area
        c.delete("all")           # erase the old drawing
        w, h = STRIP_W, self.strip_h  # width and height of the strip
        # Paint the whole strip black
        c.create_rectangle(0, 0, w, h, fill=STRIP_BG, outline="")
        cy = h / 2  # the middle height, used to line things up vertically

        state = self.state
        if state is None:
            # No numbers yet: show "Loading..."
            c.create_text(w / 2, cy, text="Loading...", fill=MUTED, font=("Segoe UI", 9, "bold"))
            return
        if state[0] == "error":
            # Choose the message: login problem, or a temporary problem that will retry
            msg = "Login needed: open Claude Code" if state[2] else "Usage unavailable: retrying"
            c.create_text(w / 2, cy, text=msg, fill=RED_TEXT, font=("Segoe UI", 9, "bold"))
            return

        # We have real data: state looks like ("data", session)
        session = state[1]
        used = session["used"]         # percent used
        color = fill_color(used)       # pick the bar colour for that percent

        # Left side: the small label "Session"
        c.create_text(16, cy, text="Session", anchor="w", fill=MUTED, font=("Segoe UI", 8))

        # Right side: the reset time, shown on two lines ("Resets" above, the time below)
        reset_x = w - 16 - 62  # the x-position where the reset text starts
        c.create_text(reset_x, cy - 8, text="Resets", anchor="w", fill=MUTED, font=("Segoe UI", 7))
        # Show the reset time as HH:MM, or "--:--" if it is unknown
        reset_text = session["resets_at"].strftime("%H:%M") if session["resets_at"] else "--:--"
        c.create_text(reset_x, cy + 8, text=reset_text, anchor="w", fill=TEXT,
                      font=("Segoe UI", 10, "bold"))

        # The segmented bar: 20 small blocks side by side
        seg_w, seg_gap, seg_h = 4, 3, 16      # block width, gap between blocks, block height
        bar_w = SEGMENTS * seg_w + (SEGMENTS - 1) * seg_gap  # total width of the bar
        bar_x = reset_x - 18 - bar_w          # where the bar starts (left of the reset time)
        filled = round(used / 100 * SEGMENTS) # how many blocks to colour (e.g. 35% of 20 = 7)
        for i in range(SEGMENTS):             # go through each block one by one
            x = bar_x + i * (seg_w + seg_gap) # left edge of this block
            # Filled blocks get the colour; the rest stay grey
            seg_color = color if i < filled else SEG_EMPTY
            c.create_rectangle(x, cy - seg_h / 2, x + seg_w, cy + seg_h / 2,
                               fill=seg_color, outline="")

        # The big percentage number, just left of the bar, e.g. "35%"
        c.create_text(bar_x - 14, cy, text=f"{used:.0f}%", anchor="e",
                      fill=TEXT, font=("Segoe UI", 11, "bold"))

    # ---------- background fetch ----------
    # Starts fetching usage in the background (so the screen never freezes).
    def refresh(self):
        if time.time() < self.next_fetch_at:
            return  # the server asked us to wait; keep showing the last value
        self.last_request_at = time.time()  # remember when this request was sent

        # This small function runs in the background
        def work():
            try:
                # Get the numbers and drop them in the mailbox
                self.events.put(("data", fetch_usage()))
            except UsageError as e:
                # A known problem: drop the error message in the mailbox
                self.events.put(("error", str(e), e.needs_login, e.retry_after))
            except Exception as e:  # never let the worker die silently
                # An unknown problem: drop a general error message in the mailbox
                self.events.put(("error", f"Unexpected error: {e}", False, None))

        # Start the background job as a separate thread. "daemon" means it stops when the widget closes.
        threading.Thread(target=work, daemon=True).start()

    # Decides how often to refresh: faster when usage is high.
    def refresh_interval(self):
        """2 minutes when the session is at 90% or more, otherwise 4 minutes."""
        if self.state and self.state[0] == "data" and self.state[1]["used"] >= HIGH_USAGE_PERCENT:
            return FAST_REFRESH_SECONDS  # high usage: refresh every 2 minutes
        return REFRESH_SECONDS           # normal: refresh every 4 minutes

    # Runs every 15 seconds. Starts a refresh if enough time has passed since the last one.
    def auto_refresh(self):
        if time.time() - self.last_request_at >= self.refresh_interval():  # is a refresh due?
            self.refresh()                                                  # yes: fetch now
        self.root.after(CHECK_MS, self.auto_refresh)  # schedule the next check

    # ---------- event pump (Tk must only be touched from the main thread) ----------
    # Checks the mailbox every 0.2 seconds and shows any new results on the strip.
    def poll_events(self):
        try:
            while True:  # keep taking messages until the mailbox is empty
                event = self.events.get_nowait()  # take one message without waiting
                if event[0] == "data":
                    self.render(event[1])          # new numbers: show them
                elif event[0] == "error":
                    # Unpack the error parts from the message
                    _, message, needs_login, retry_after = event
                    if retry_after:
                        # The server asked us to wait: remember when we may ask again
                        self.next_fetch_at = time.time() + retry_after
                    # Keep showing the last good value; only show the error if there is none
                    if self.state is None or self.state[0] == "error":
                        self.render_error(message, needs_login)
        except queue.Empty:
            pass  # mailbox is empty: nothing to do
        # Schedule the next check
        self.root.after(200, self.poll_events)

    # ---------- rendering ----------
    # Saves the new numbers as the current state, then redraws the strip.
    def render(self, session):
        self.state = ("data", session)
        self.draw_strip()

    # Saves an error as the current state, then redraws the strip.
    def render_error(self, message, needs_login):
        self.state = ("error", message, needs_login)
        self.draw_strip()

    # ---------- shutdown ----------
    # Closes the widget (called by the Quit menu item).
    def quit(self):
        self.root.destroy()

    # Starts the program's main loop, which keeps the window alive and responding.
    def run(self):
        self.root.mainloop()


# This part runs only when you start this file directly (for example, with run_widget.bat).
if __name__ == "__main__":
    UsageWidget().run()  # create the widget and start it
