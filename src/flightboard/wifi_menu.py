"""The LCD-only Wi-Fi workflow. Network calls never block the touch loop."""

from dataclasses import dataclass, field
from queue import Empty, SimpleQueue
from threading import Thread

from . import wifi

PAGE_SIZE = 5
LETTERS = ("1234567890", "qwertyuiop", "asdfghjkl", "zxcvbnm")
SYMBOLS = ("!@#$%^&*()", "-_+=[]{}" + chr(92) + "|", ";:'" + chr(34) + ",.<>/?", chr(96) + "~")

Box = tuple[float, float, float, float]


def _unsupported(net: dict) -> str:
    security = net.get("security", "").upper()
    if any(word in security for word in ("802.1X", "EAP", "ENTERPRISE", "SUITE-B")):
        return "Enterprise"
    if "OWE" in security:
        return "Enhanced Open"
    return ""


@dataclass(frozen=True)
class Button:
    action: str
    label: str
    box: Box
    detail: str = ""


@dataclass
class WifiMenu:
    view: str = "list"
    ssid: str = ""
    hidden: bool = False
    secure: bool = False
    current: str = ""
    networks: list[dict] = field(default_factory=list)
    page: int = 0
    shifted: bool = False
    symbols: bool = False
    busy: str = ""
    note: str = ""
    _entry: str = field(default="", repr=False)
    _results: SimpleQueue = field(default_factory=SimpleQueue, repr=False)

    def scan(self) -> None:
        if self.busy:
            return
        self.view = "list"
        self.note = ""
        self.busy = "scan"
        Thread(target=self._discover, daemon=True).start()

    def _discover(self) -> None:
        try:
            # An AP can't reliably rescan on the same radio. The daemon took a
            # scan before opening the hotspot; leave it up for phone fallback.
            hotspot = wifi.hotspot_active()
            nets = wifi.saved_networks() if hotspot else wifi.scan()
            ssid = "" if hotspot else wifi.current_ssid() or ""
            self._results.put((True, (nets, ssid)))
        except (OSError, RuntimeError, ValueError):
            self._results.put((False, None))

    def _connect(self, password: str | None) -> None:
        try:
            ok, _ = wifi.request_join(self.ssid, password, hidden=self.hidden)
        except (OSError, RuntimeError, ValueError):
            ok = False
        # Do not retain a NetworkManager error (it may include credentials).
        self._results.put((ok, None))

    def poll(self) -> bool:
        try:
            ok, value = self._results.get_nowait()
        except Empty:
            return False
        mode, self.busy = self.busy, ""
        if mode == "scan":
            if ok:
                nets, self.current = value
                self.networks = [n for n in nets if n.get("ssid")]
                self.page = 0
                self.note = "" if self.networks else "No networks found. Enter a network manually."
            else:
                self.note = "Couldn't scan. Refresh or enter a network manually."
        elif ok:
            self.view = "connected"
        else:
            self.note = "Couldn't connect. Check the network and password."
            self.view = "password" if self.secure else "confirm"
        return True

    @property
    def display_entry(self) -> str:
        if self.view == "password":
            return "*" * min(48, len(self._entry))
        return self._entry

    def _keyboard(self, view: str) -> None:
        self.view, self._entry = view, ""
        self.shifted = self.symbols = False

    def _submit(self) -> None:
        if self.view == "ssid":
            if not self._entry:
                self.note = "Enter a network name first."
                return
            self.ssid = self._entry
            self.view, self._entry = "security", ""
            self.note = ""
        elif self.view == "password":
            if not self._entry:
                self.note = "Enter the network password first."
                return
            self._join(self._entry)
        elif self.view == "confirm":
            self._join(None)

    def _join(self, password: str | None) -> None:
        self._entry = ""
        self.note = ""
        self.busy = "join"
        Thread(target=self._connect, args=(password,), daemon=True).start()

    def interact(self, action: str) -> str:
        """Handle one generated tap target. Return 'back' to leave this screen."""
        if self.busy:
            return "stay"
        if action == "back":
            self._entry = ""
            self.note = ""
            if self.view in ("list", "connected"):
                return "back"
            self.view = "list"
        elif action == "refresh":
            self.scan()
        elif action == "prev":
            self.page = max(0, self.page - 1)
        elif action == "next":
            self.page = min((len(self.networks) - 1) // PAGE_SIZE, self.page + 1)
        elif action == "hidden":
            self.ssid, self.hidden, self.secure, self.note = "", True, False, ""
            self._keyboard("ssid")
        elif action.startswith("network:"):
            net = self.networks[int(action[8:])]
            unsupported = _unsupported(net)
            if net["ssid"] != self.current and unsupported:
                self.note = f"{unsupported} networks aren't supported by Quick settings."
                return "stay"
            self.ssid, self.hidden, self.secure, self.note = net["ssid"], False, net["secure"], ""
            if self.ssid == self.current:
                self.view = "connected"
            elif self.secure:
                self._keyboard("password")
            else:
                self.view = "confirm"
        elif action in ("open", "secure"):
            self.secure = action == "secure"
            if self.secure:
                self._keyboard("password")
            else:
                self.view = "confirm"
        elif action == "submit":
            self._submit()
        elif action == "delete":
            self._entry = self._entry[:-1]
            self.note = ""
        elif action == "shift":
            self.shifted = not self.shifted
        elif action == "symbols":
            self.symbols = not self.symbols
        elif action.startswith("key:"):
            value = self._entry + action[4:]
            limit = 32 if self.view == "ssid" else 128
            n = len(value.encode("utf-8"))
            if n <= limit:
                self._entry = value
                self.note = ""
            else:
                self.note = f"Maximum {limit} bytes."
        return "stay"

    def tap(self, x: float, y: float) -> str:
        for b in self.buttons():
            left, top, right, bottom = b.box
            if left <= x <= right and top <= y <= bottom:
                return self.interact(b.action)
        return "stay"

    def buttons(self) -> list[Button]:
        if self.busy:
            return []
        back = Button("back", "Back", (0.04, 0.85, 0.20, 0.97))
        if self.view == "list":
            buttons = [back, Button("refresh", "Refresh", (0.22, 0.85, 0.40, 0.97)),
                       Button("hidden", "Hidden network", (0.67, 0.85, 0.96, 0.97))]
            first = self.page * PAGE_SIZE
            for i, net in enumerate(self.networks[first:first + PAGE_SIZE], first):
                y = 0.22 + (i - first) * 0.116
                kind = "Connected" if net["ssid"] == self.current else (
                    (_unsupported(net) or ("Secured" if net["secure"] else "Open"))
                )
                signal = net.get("signal")
                detail = kind if signal is None else f"{kind}   {signal}%"
                buttons.append(Button(f"network:{i}", net["ssid"], (0.04, y, 0.96, y + 0.096), detail))
            if self.page:
                buttons.append(Button("prev", "Prev", (0.43, 0.85, 0.53, 0.97)))
            if first + PAGE_SIZE < len(self.networks):
                buttons.append(Button("next", "Next", (0.55, 0.85, 0.65, 0.97)))
            return buttons
        if self.view in ("ssid", "password"):
            rows = SYMBOLS if self.symbols else LETTERS
            buttons = [
                back,
                Button("symbols", "ABC" if self.symbols else "Symbols", (0.22, 0.85, 0.35, 0.97)),
                Button("key: ", "Space", (0.37, 0.85, 0.60, 0.97)),
                Button("delete", "Delete", (0.62, 0.85, 0.76, 0.97)),
                Button("submit", "Next" if self.view == "ssid" else "Connect", (0.78, 0.85, 0.96, 0.97)),
            ]
            for i, row in enumerate(rows):
                keys = [(f"key:{c}", c) for c in (row.upper() if self.shifted else row)]
                if i == 3 and not self.symbols:
                    keys = [("shift", "abc" if self.shifted else "ABC"), *keys]
                gap, width = 0.012, 0.078
                start = (1 - (len(keys) * (width + gap) - gap)) / 2
                y = 0.37 + i * 0.117
                for j, (action, label) in enumerate(keys):
                    x = start + j * (width + gap)
                    buttons.append(Button(action, label, (x, y, x + width, y + 0.098)))
            return buttons
        if self.view == "security":
            return [back, Button("open", "Open (no password)", (0.10, 0.39, 0.47, 0.58)),
                    Button("secure", "Personal password", (0.53, 0.39, 0.90, 0.58))]
        if self.view == "confirm":
            return [back, Button("submit", "Connect", (0.72, 0.85, 0.96, 0.97))]
        return [Button("back", "Done", (0.35, 0.83, 0.65, 0.97))]


def draw(panel, state: WifiMenu):
    from . import render as r
    from . import theme

    img, d, u = r._canvas(panel)
    w, h = img.size
    look = r.LOOK or theme.DEFAULT
    # The modal owns all hit targets; draw no unrelated header buttons.
    d.rectangle((0, 0, w, 0.16 * h), fill=look.header or (40, 48, 60))
    r._text(d, (0.04 * w, 0.08 * h), "Wi-Fi", r._font(34 * u, True),
            r._fg(look.header or (40, 48, 60)), "lm", bold=True)
    card = tuple(int(a * .9 + b * .1) for a, b in zip(look.bg, look.fg))

    def printable(text):
        return "".join(c if c.isprintable() else "?" for c in text)

    def note(msg, y, size=24, color=None):
        msg = printable(msg)
        font = r._fit(d, msg, 0.90 * w, size * u, 13 * u)
        r._text(d, (0.05 * w, y * h), msg, font, color or look.fg, "lm")

    if state.busy:
        note("Scanning for networks..." if state.busy == "scan" else "Connecting to Wi-Fi...", 0.45, 32)
    elif state.view in ("ssid", "password"):
        title = "Hidden network name (SSID)" if state.view == "ssid" else f"Password for {state.ssid}"
        note(title, 0.206, 23)
        d.rounded_rectangle((.04 * w, .242 * h, .96 * w, .326 * h), radius=10 * u, fill=card)
        note(state.display_entry or "Type using the keyboard", 0.284, 24,
             look.fg if state.display_entry else look.muted)
        if state.note:
            note(state.note, 0.345, 18)
    elif state.view == "list":
        note(state.note or (f"Connected to {state.current}" if state.current else "Choose a network"), .19, 18)
    elif state.view == "security":
        note(f"Choose the security for {state.ssid}", .29, 29)
        note("Enterprise and Enhanced Open setup aren't supported here.", .66, 20)
    elif state.view == "confirm":
        note(f"Connect to {state.ssid} without a password?", .39, 29)
        if state.note:
            note(state.note, .53, 22)
    elif state.view == "connected":
        note(f"Connected to {state.ssid}", .43, 34)

    for b in state.buttons():
        x0, y0, x1, y1 = b.box
        box = (x0 * w, y0 * h, x1 * w, y1 * h)
        primary = b.action == "submit"
        bg, fg = (look.accent_top, look.accent_fg) if primary else (card, look.fg)
        d.rounded_rectangle(box, radius=9 * u, fill=bg)
        cy = (box[1] + box[3]) / 2
        if b.detail:
            label = printable(b.label)
            style = r._fit(d, label, 0.65 * w, 27 * u, 14 * u)
            r._text(d, (box[0] + .025 * w, cy), label, style, fg, "lm")
            r._text(d, (box[2] - .025 * w, cy), b.detail, r._font(20 * u), look.muted, "rm")
        else:
            size = 28 if b.action.startswith("key:") else 21
            style = r._fit(d, b.label, box[2] - box[0] - 12 * u, size * u, 12 * u)
            r._text(d, ((box[0] + box[2]) / 2, cy), b.label, style, fg, "mm")
    return img
