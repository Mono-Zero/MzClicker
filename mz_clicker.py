#!/usr/bin/env python3
"""MZ Clicker, X11 only. Needs: sudo apt install python3-tk python3-xlib"""
import json, os, queue, random, threading, time
import tkinter as tk
from Xlib import X, XK, display, error
from Xlib.ext import record, xtest
from Xlib.protocol import rq

FOLDER = os.path.expanduser("~/.config/mz-clicker")
SETTINGS = os.path.join(FOLDER, "settings.json")
MACRO = os.path.join(FOLDER, "macro.json")
TOP = 40        # saved spots can't be inside this strip
DRIFT = 8       # pixels your hand can bump the mouse before it counts
BUTTONS = {"Left": 1, "Middle": 2, "Right": 3}
DEFAULTS = {"cps": 10, "delay": 3, "button": "Left", "mode": "Click", "spot": None, "where": "Saved spot",
            "disguise": False, "speed": "1x", "loops": 1,
            "key_click": "F6", "key_record": "F7", "key_play": "F8", "key_spot": "F9"}
BG, FIELD, TEXT, DIM, ACCENT, RED = "#141414", "#222222", "#e4e4e4", "#8a8a8a", "#e0a030", "#e05545"


def load(path, fallback):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return fallback


def save(path, data):
    os.makedirs(FOLDER, exist_ok=True)
    with open(path, "w") as f:
        json.dump(data, f)


class Mouse:
    """Fakes input, and notices when the real you moves the mouse.
    Each job gets its own X connection, since sharing one across threads breaks."""
    def __init__(self):
        self.d = display.Display()
        self.placed = None      # where we last put the pointer
        self.held = []          # things pressed and not yet released

    def pos(self):
        p = self.d.screen().root.query_pointer()
        return p.root_x, p.root_y

    def moved_by_user(self):
        if self.placed is None:
            return False
        x, y = self.pos()
        return abs(x - self.placed[0]) > DRIFT or abs(y - self.placed[1]) > DRIFT

    def move(self, x, y):
        xtest.fake_input(self.d, X.MotionNotify, x=int(x), y=int(y))
        self.d.sync()
        self.placed = self.pos()

    def press(self, kind, code):
        xtest.fake_input(self.d, kind, code)
        self.held.append((kind, code))
        self.d.sync()

    def release(self, kind, code):
        up = X.ButtonRelease if kind == X.ButtonPress else X.KeyRelease
        xtest.fake_input(self.d, up, code)
        if (kind, code) in self.held:
            self.held.remove((kind, code))
        self.d.sync()

    def close(self):
        # never leave a key or button stuck down
        for kind, code in list(self.held):
            self.release(kind, code)
        self.d.close()


class App:
    def __init__(self, root):
        self.root = root
        self.cfg = {**DEFAULTS, **load(SETTINGS, {})}
        self.inbox = queue.Queue()      # threads talk to the UI only through this
        self.job = None                 # (name, stop_event, thread), one at a time
        self.rec = None                 # (control display, context) while recording
        self.d = display.Display()
        self.rect = (0, 0, 0, 0)
        self.build()
        threading.Thread(target=self.hotkeys, daemon=True).start()
        root.protocol("WM_DELETE_WINDOW", self.quit)
        self.tick()

    # ---------- layout ----------
    def build(self):
        r = self.root
        r.title("MZ Clicker")
        r.configure(bg=BG, padx=32, pady=24)
        r.attributes("-topmost", True)
        r.resizable(False, False)
        for key, val in {"*background": BG, "*foreground": TEXT, "*activeBackground": "#333333",
                         "*activeForeground": TEXT, "*highlightThickness": 1,
                         "*highlightBackground": BG, "*highlightColor": ACCENT,
                         "*borderWidth": 0, "*font": "Sans 11"}.items():
            r.option_add(key, val)

        self.status = tk.Label(r, text="Idle", font=("Sans", 24, "bold"), anchor="w")
        self.status.grid(row=0, column=0, columnspan=2, sticky="w")
        self.note = tk.Label(r, text="", fg=DIM, anchor="w", width=34, wraplength=320, justify="left")
        self.note.grid(row=1, column=0, columnspan=2, sticky="w", pady=(0, 16))

        self.vars = {}
        row = 2
        for label, key, kind in (("Click at", "where", ["Saved spot", "Mouse"]),
                                 ("Clicks per second", "cps", (1, 5000)), ("Start delay", "delay", (0, 30)),
                                 ("Mouse button", "button", list(BUTTONS)), ("Mode", "mode", ["Click", "Hold"]),
                                 ("Macro speed", "speed", ["0.5x", "1x", "2x"]),
                                 ("Macro repeats (0 = forever)", "loops", (0, 99999))):
            tk.Label(r, text=label).grid(row=row, column=0, sticky="w", pady=6)
            var = self.vars[key] = tk.StringVar(value=str(self.cfg[key]))
            if isinstance(kind, list):
                w = tk.OptionMenu(r, var, *kind)
                w.config(bg=FIELD, width=10, highlightthickness=0)
                w["menu"].config(bg=FIELD)
            else:
                w = tk.Spinbox(r, from_=kind[0], to=kind[1], textvariable=var, width=8,
                               bg=FIELD, buttonbackground=FIELD, insertbackground=TEXT)
                var.set(str(self.cfg[key]))   # Spinbox resets the value when created
            w.grid(row=row, column=1, sticky="ew", padx=(24, 0))
            row += 1

        self.spot_btn = self.button(row, "", self.pick_spot, top=16)
        self.disguise = tk.BooleanVar(value=self.cfg["disguise"])
        tk.Checkbutton(r, text="Disguise clicks", variable=self.disguise, indicatoron=False,
                       bg=FIELD, selectcolor="#6b4d17", pady=8).grid(
                       row=row + 1, column=0, columnspan=2, sticky="ew", pady=4)
        c = self.cfg
        self.button(row + 2, f"Start clicking ({c['key_click']})", self.toggle_click, top=20)
        self.button(row + 3, f"Record macro ({c['key_record']})", self.toggle_record)
        self.button(row + 4, f"Play macro ({c['key_play']})", self.toggle_play)
        self.button(row + 5, "Stop (Ctrl+Super+Shift+T)", self.stop, top=20, fg=RED)
        self.show_spot()

    def button(self, row, text, command, top=4, fg=TEXT):
        b = tk.Button(self.root, text=text, command=command, bg=FIELD, fg=fg, pady=8)
        b.grid(row=row, column=0, columnspan=2, sticky="ew", pady=(top, 4))
        return b

    def show_spot(self):
        s = self.cfg["spot"]
        where = f"Spot: {s[0]}, {s[1]}" if s else "No spot saved"
        self.spot_btn.config(text=f"{where} (hover and press {self.cfg['key_spot']})")

    def say(self, title, note="", color=TEXT):
        self.status.config(text=title, fg=color)
        self.note.config(text=note)

    def settings(self):
        """Read the form, clamping junk input back to something sane."""
        for key, low, high in (("cps", 1, 5000), ("delay", 0, 30), ("loops", 0, 99999)):
            try:
                self.cfg[key] = min(high, max(low, int(self.vars[key].get())))
            except ValueError:
                self.cfg[key] = DEFAULTS[key]
            self.vars[key].set(str(self.cfg[key]))
        for key in ("button", "mode", "speed", "where"):
            self.cfg[key] = self.vars[key].get()
        self.cfg["disguise"] = self.disguise.get()
        save(SETTINGS, self.cfg)
        return dict(self.cfg)

    # ---------- hotkeys and spot ----------
    def hotkeys(self):
        d = display.Display()
        root = d.screen().root
        combos = [(self.cfg["key_" + n], 0, n) for n in ("click", "record", "play", "spot")]
        combos.append(("t", X.ControlMask | X.ShiftMask | X.Mod4Mask, "panic"))
        actions = {}
        for key, mods, name in combos:
            code = d.keysym_to_keycode(XK.string_to_keysym(key))
            actions[code] = name
            failed = error.CatchError(error.BadAccess)
            # grab with every Caps Lock / Num Lock combination
            for lock in (0, X.LockMask, X.Mod2Mask, X.LockMask | X.Mod2Mask):
                root.grab_key(code, mods | lock, True, X.GrabModeAsync, X.GrabModeAsync, onerror=failed)
            d.sync()
            if failed.get_error():
                self.inbox.put(("say", "Key taken", f"Another app already uses {key}.", RED))
        while True:
            ev = d.next_event()
            if ev.type == X.KeyPress and ev.detail in actions:
                self.inbox.put((actions[ev.detail],))

    def pick_spot(self):
        p = self.d.screen().root.query_pointer()
        if p.root_y <= TOP:
            return self.say("Too high", "Pick a spot below the top strip.", RED)
        self.cfg["spot"] = [p.root_x, p.root_y]
        self.show_spot()
        self.settings()

    # ---------- one job at a time ----------
    def start(self, name, target, *args):
        stop = threading.Event()

        def run():
            mouse = None
            try:
                mouse = Mouse()
                result = target(stop, mouse, *args)
            except Exception as e:
                result = f"Error: {e}"
            finally:
                if mouse:
                    mouse.close()
            self.inbox.put(("done", stop, result or "Stopped."))

        t = threading.Thread(target=run, daemon=True)
        self.job = (name, stop, t)
        t.start()

    def stop(self):
        if self.job:
            self.job[1].set()
            self.job[2].join(timeout=1)     # finish fully before anything new starts
            self.job = None
        if self.rec:
            control, context = self.rec
            control.record_disable_context(context)
            control.flush()
        self.say("Stopped", color=ACCENT)

    def wait(self, stop, mouse, seconds):
        """Sleep in small slices. False means quit now."""
        end = time.monotonic() + seconds
        while True:
            if mouse.moved_by_user():
                stop.set()
                self.inbox.put(("say", "Stopped", "You moved the mouse.", ACCENT))
            left = end - time.monotonic()
            if stop.is_set() or left <= 0:
                return not stop.is_set()
            stop.wait(min(left, 0.02))

    # ---------- clicking ----------
    def toggle_click(self):
        if self.job or self.rec:
            return self.stop()
        c = self.settings()
        free = c["where"] == "Mouse"
        if not free and not c["spot"]:
            return self.say("No spot", f"Hover over one and press {c['key_spot']}.", RED)
        self.say("Get ready", f"Starting in {c['delay']}s.", ACCENT)
        self.start("click", self.click_job, c)

    def click_job(self, stop, mouse, c):
        if not self.wait(stop, mouse, c["delay"]):
            return
        # free roam never moves the pointer, so "you moved the mouse" can't trigger
        free = c["where"] == "Mouse"
        x, y = (0, 0) if free else c["spot"]
        button = BUTTONS[c["button"]]
        if not free:
            mouse.move(x, y)
        if c["mode"] == "Hold":
            mouse.press(X.ButtonPress, button)
            self.inbox.put(("say", "Holding", f"{c['button']} button is down.", RED))
            while self.wait(stop, mouse, 0.1):
                pass
            return
        gap = 1 / c["cps"]
        count, since = 0, time.monotonic()
        due = since
        while not stop.is_set():
            if mouse.moved_by_user():
                self.inbox.put(("say", "Stopped", "You moved the mouse.", ACCENT))
                return "You moved the mouse."
            # don't let free roam click our own buttons
            if free:
                px, py = mouse.pos()
                wx, wy, ww, wh = self.rect
                if wx <= px <= wx + ww and wy <= py <= wy + wh:
                    stop.wait(0.05)
                    due = time.monotonic()
                    continue
            if c["disguise"] and not free:
                mouse.move(x + random.randint(-3, 3), y + random.randint(-3, 3))
            mouse.press(X.ButtonPress, button)
            mouse.release(X.ButtonPress, button)
            count += 1
            now = time.monotonic()
            if now - since >= 0.5:
                self.inbox.put(("say", "Clicking", f"Actual CPS: {count / (now - since):.1f}", RED))
                count, since = 0, now
            # schedule from the last due time so small delays don't pile up
            due = max(due + gap * (random.uniform(0.75, 1.25) if c["disguise"] else 1), now - gap)
            if not self.wait(stop, mouse, due - now):
                return "You moved the mouse." if mouse.moved_by_user() else None

    # ---------- recording ----------
    def toggle_record(self):
        if self.job or self.rec:
            return self.stop()
        control, data = display.Display(), display.Display()
        if not data.has_extension("RECORD"):
            return self.say("Can't record", "X RECORD extension is missing.", RED)
        context = data.record_create_context(0, [record.AllClients], [{
            "core_requests": (0, 0), "core_replies": (0, 0), "ext_requests": (0, 0, 0, 0),
            "ext_replies": (0, 0, 0, 0), "delivered_events": (0, 0),
            "device_events": (X.KeyPress, X.MotionNotify), "errors": (0, 0),
            "client_started": False, "client_died": False}])
        data.sync()
        ours = {self.d.keysym_to_keycode(XK.string_to_keysym(self.cfg["key_" + n]))
                for n in ("click", "record", "play", "spot")}
        events, started = [], time.monotonic()

        def on_data(reply):
            if reply.category != record.FromServer or reply.client_swapped:
                return
            raw = reply.data
            while raw:
                ev, raw = rq.EventField(None).parse_binary_value(raw, data.display, None, None)
                wx, wy, ww, wh = self.rect
                inside = wx <= ev.root_x <= wx + ww and wy - TOP <= ev.root_y <= wy + wh
                is_key = ev.type in (X.KeyPress, X.KeyRelease)
                if inside or (is_key and ev.detail in ours):
                    continue    # don't record our own window or hotkeys
                events.append([time.monotonic() - started, ev.type, ev.detail, ev.root_x, ev.root_y])

        def run():
            try:
                data.record_enable_context(context, on_data)   # blocks until disabled
                data.record_free_context(context)
                if events:
                    save(MACRO, events)
                self.inbox.put(("recorded", len(events)))
            except Exception as e:
                self.inbox.put(("recorded", f"Recorder failed: {e}"))

        self.rec = (control, context)
        self.say("Recording", f"Press {self.cfg['key_record']} to finish.", RED)
        threading.Thread(target=run, daemon=True).start()

    # ---------- playback ----------
    def toggle_play(self):
        if self.job or self.rec:
            return self.stop()
        events = load(MACRO, [])
        if not events:
            return self.say("No macro", "Record one first.", RED)
        c = self.settings()
        self.say("Get ready", f"Playing in {c['delay']}s.", ACCENT)
        self.start("play", self.play_job, events, c)

    def play_job(self, stop, mouse, events, c):
        if not self.wait(stop, mouse, c["delay"]):
            return
        self.inbox.put(("say", "Playing", "Move the mouse to stop.", RED))
        speed = float(c["speed"].rstrip("x"))
        loop = 0
        while c["loops"] == 0 or loop < c["loops"]:
            begin = time.monotonic()
            for t, kind, code, x, y in events:
                # keep the recorded timing, scaled by the speed setting
                if not self.wait(stop, mouse, begin + t / speed - time.monotonic()):
                    return
                if kind == X.MotionNotify:
                    mouse.move(x, y)
                    continue
                if kind in (X.ButtonPress, X.ButtonRelease):
                    mouse.move(x, y)
                if kind in (X.KeyPress, X.ButtonPress):
                    mouse.press(kind, code)
                else:
                    down = X.KeyPress if kind == X.KeyRelease else X.ButtonPress
                    mouse.release(down, code)
            loop += 1
            if not self.wait(stop, mouse, 0.05):
                return
        self.inbox.put(("say", "Done", "Macro finished.", ACCENT))
        return "Macro finished."

    # ---------- main loop ----------
    def tick(self):
        r = self.root
        self.rect = (r.winfo_rootx(), r.winfo_rooty(), r.winfo_width(), r.winfo_height())
        # failsafe for recording: top of the screen, or this window's title bar
        if self.rec:
            x, y = r.winfo_pointerx(), r.winfo_pointery()
            wx, wy, ww, _ = self.rect
            if y <= 3 or (wx <= x <= wx + ww and wy - TOP <= y < wy):
                self.stop()
        # failsafe for free roam: top strip of the screen, or our title bar
        if self.job and self.job[0] == "click" and self.cfg["where"] == "Mouse":
            x, y = r.winfo_pointerx(), r.winfo_pointery()
            wx, wy, ww, _ = self.rect
            if y <= TOP or (wx <= x <= wx + ww and wy - TOP <= y < wy):
                self.stop()
        while not self.inbox.empty():
            msg, *args = self.inbox.get()
            if msg == "say":
                self.say(*args)
            elif msg == "done" and self.job and self.job[1] is args[0]:
                self.job = None
                if self.status["text"] in ("Get ready", "Clicking", "Holding", "Playing"):
                    self.say("Stopped", args[1], ACCENT)
            elif msg == "recorded":
                self.rec = None
                n = args[0]
                if isinstance(n, int):
                    self.say("Saved" if n else "Nothing recorded", f"{n} events.", ACCENT)
                else:
                    self.say("Can't record", n, RED)
            elif msg == "panic":
                self.stop()
            elif msg == "click":
                self.toggle_click()
            elif msg == "record":
                self.toggle_record()
            elif msg == "play":
                self.toggle_play()
            elif msg == "spot" and not self.job:
                self.pick_spot()
        r.after(20, self.tick)

    def quit(self):
        self.stop()
        self.settings()
        self.root.destroy()


if __name__ == "__main__":
    root = tk.Tk()
    App(root)
    root.mainloop()
