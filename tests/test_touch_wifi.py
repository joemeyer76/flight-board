import itertools
import json
import socket
import subprocess

import pytest

from flightboard import panels, render, wifi, wifi_menu
from test_stage1 import make_board

read_scan = wifi.scan
LCD = panels.get("lcd_hdmi")


class SameThread:
    """Run fake network callbacks deterministically; real callbacks use worker threads."""
    def __init__(self, target, args=(), daemon=False):
        assert daemon
        self.target, self.args = target, args

    def start(self):
        self.target(*self.args)


def hit(menu, action):
    b, = [b for b in menu.buttons() if b.action == action]
    x0, y0, x1, y1 = b.box
    return (x0 + x1) / 2, (y0 + y1) / 2


@pytest.fixture
def board(tmp_path, monkeypatch):
    board, _, display, _ = make_board(tmp_path)
    display.panel = LCD
    images = []
    def show(frame, save_png=False):
        assert save_png is False
        images.append(frame)
    display.show = show
    board.menu_open = True
    monkeypatch.setattr(wifi_menu, "Thread", SameThread)
    monkeypatch.setattr(wifi, "hotspot_active", lambda: False)
    monkeypatch.setattr(wifi, "current_ssid", lambda: "Current")
    monkeypatch.setattr(wifi, "scan", lambda: [
        {"ssid": "Current", "signal": 90, "secure": True},
        {"ssid": "Guest", "signal": 85, "secure": False},
        *[{"ssid": f"Network {i}", "signal": 50 - i, "secure": True} for i in range(8)],
    ])
    return board, images


def open_wifi(board):
    left, top, right, bottom = dict(render.menu_zones(LCD))["wifi"]
    board._menu_tap((left + right) / 2, (top + bottom) / 2)
    menu = board.wifi_menu
    assert menu.busy == "scan"
    assert menu.buttons() == []
    assert menu.poll()
    return menu


def test_hidden_network_uses_touch_targets_and_secret_clears(board, monkeypatch):
    board, images = board
    submitted = []
    monkeypatch.setattr(wifi, "request_join", lambda ssid, secret, **kw:
                        (submitted.append((ssid, secret, kw["hidden"])) is None, ""))
    menu = open_wifi(board)
    tap = lambda k: board._menu_tap(*hit(menu, k))
    tap("hidden")
    assert menu.view == "ssid"
    for action in ("shift", "key:H", "shift", "key:i", "key: ", "symbols", "key:@", "submit"):
        tap(action)
    assert menu.view == "security"
    tap("secure")
    for action in ("shift", "key:P", "shift", "key:a", "delete", "key:b", "symbols", "key:@"):
        tap(action)
    assert menu.display_entry == "***"
    assert "Pb@" not in repr(menu)
    assert images[-1].size == (LCD.width, LCD.height)
    tap("submit")
    assert menu.poll() and menu.view == "connected"
    assert submitted == [("Hi @", "Pb@", True)]
    assert not menu._entry
    tap("back")
    assert board.menu_open and board.wifi_menu is None


def test_open_confirmation_paginated_list_retry_and_cancel(board, monkeypatch):
    board, _ = board
    attempts = []
    monkeypatch.setattr(wifi, "request_join", lambda ssid, secret, **kw:
                        (bool(attempts.append((ssid, secret, kw["hidden"]))), "ignore details"))
    menu = open_wifi(board)
    tap = lambda k: board._menu_tap(*hit(menu, k))
    tap("next")
    assert menu.page == 1
    tap("prev")
    tap("network:0")
    assert not attempts and menu.view == "connected"
    tap("back")
    menu = open_wifi(board)
    tap("network:1")
    assert menu.view == "confirm" and attempts == []
    tap("submit")
    assert menu.poll() and menu.view == "confirm"
    assert menu.note.startswith("Couldn't connect") and "ignore details" not in menu.note
    assert attempts == [("Guest", None, False)]
    tap("back")
    assert menu.view == "list"
    tap("network:2")
    tap("key:q")
    tap("back")
    assert menu._entry == ""


def test_scan_uses_hotspot_cache_without_attempting_live_rescan(board, monkeypatch):
    board, _ = board
    cached = [{"ssid": "Cached", "secure": True, "signal": 80}]
    def must_not_scan():
        pytest.fail("Do not disrupt the setup hotspot by rescanning")
    monkeypatch.setattr(wifi, "hotspot_active", lambda: True)
    monkeypatch.setattr(wifi, "saved_networks", lambda: cached)
    monkeypatch.setattr(wifi, "scan", must_not_scan)
    assert open_wifi(board).networks == cached


def test_keyboard_covers_printable_ascii_has_no_overlap_and_limits_ssid(board):
    board, _ = board
    menu = open_wifi(board)
    menu.interact("hidden")
    keys = set()
    for mode in ("plain", "shift", "symbols"):
        menu.symbols, menu.shifted = mode == "symbols", mode == "shift"
        buttons = menu.buttons()
        keys.update(b.action[4:] for b in buttons if b.action.startswith("key:"))
        for a, b in itertools.combinations(buttons, 2):
            x0, y0, x1, y1 = a.box
            u0, v0, u1, v1 = b.box
            assert min(x1, u1) < max(x0, u0) or min(y1, v1) < max(y0, v0)
    assert keys == {chr(i) for i in range(32, 127)}
    for _ in range(33):
        menu.interact("key:a")
    assert len(menu.display_entry) == 32 and menu.note == "Maximum 32 bytes."


def test_socket_framing_supports_legacy_and_hidden(monkeypatch):
    wire = []
    class Socket:
        def __enter__(self): return self
        def __exit__(self, *exc): pass
        def connect(self, _): pass
        def settimeout(self, _): pass
        def sendall(self, data): wire.append(json.loads(data))
        def recv(self, _): return b"1" if len(wire) == 1 else b"0"
    monkeypatch.setattr(socket, "socket", lambda *a: Socket())
    assert wifi.request_join("Public", None) == (True, "Connected to Public")
    assert wifi.request_join("Hidden", "synthetic", hidden=True) == (False, "Wi-Fi join failed")
    assert wire == [["Public", None], ["Hidden", "synthetic", True]]
    assert [wifi._join_fields(p) for p in wire] == [
        ("Public", None, False), ("Hidden", "synthetic", True),
    ]
    for p in ({}, ["long" * 9, None], ["zero\0", None], ["test", "x", 1], ["x", "bad\0"]):
        with pytest.raises(ValueError):
            wifi._join_fields(p)


def test_failed_hidden_join_restores_hotspot_without_password_in_log(monkeypatch, caplog):
    changes = []
    def fail(argv, **kw):
        assert argv == ["nmcli", "--ask", "dev", "wifi", "connect", "Hidden", "ifname",
                        "wlan0", "hidden", "yes"]
        assert kw["input"] == "synthetic\n"
        assert kw["stdout"] == kw["stderr"] == subprocess.DEVNULL
        raise subprocess.CalledProcessError(1, argv, stderr="synthetic")
    monkeypatch.setattr(wifi, "hotspot_active", lambda: True)
    monkeypatch.setattr(wifi, "stop_hotspot", lambda: changes.append("stop"))
    monkeypatch.setattr(wifi, "start_hotspot", lambda: changes.append("start"))
    monkeypatch.setattr(subprocess, "run", fail)
    assert wifi.connect("Hidden", "synthetic", hidden=True) == (False, "Wi-Fi join failed")
    assert changes == ["stop", "start"] and "synthetic" not in caplog.text


def test_reports_success_only_for_requested_active_wifi(monkeypatch):
    monkeypatch.setattr(wifi, "hotspot_active", lambda: False)
    monkeypatch.setattr(wifi, "stop_hotspot", lambda: None)
    monkeypatch.setattr(wifi, "online", lambda: True)  # e.g. Ethernet is already up
    monkeypatch.setattr(wifi, "_join_command", lambda args, password: None)
    status = ["30 (disconnected)", "yes:Other"]
    def query(*args, **kw):
        assert "wlan0" in args
        if args[:2] == ("-g", "GENERAL.STATE"):
            return status[0]
        assert "--rescan" in args and "no" in args
        return status[1]
    monkeypatch.setattr(wifi, "_nmcli", query)
    assert not wifi.connect("Test:Lab", None)[0]
    status[0] = "100 (connected)"
    assert not wifi.connect("Test:Lab", None)[0]  # wlan0 is up but joined elsewhere
    status[1] = "yes:Test" + chr(92) + ":Lab"
    assert wifi.connect("Test:Lab", None) == (True, "Connected to Test:Lab")


def test_offline_setup_has_a_visible_direct_touch_wifi_shortcut(board, monkeypatch):
    board, _ = board
    board.menu_open = False
    board.screen = ("setup",)
    monkeypatch.setattr(render, "HOME_BUTTON", False)
    off = render.render_setup(LCD, "Test Setup", "https://test")
    monkeypatch.setattr(render, "HOME_BUTTON", True)
    on = render.render_setup(LCD, "Test Setup", "https://test")
    x0, y0, x1, y1 = render.setup_wifi_zone(LCD)
    box = (round(x0 * LCD.width), round(y0 * LCD.height),
           round(x1 * LCD.width), round(y1 * LCD.height))
    assert off.crop(box).tobytes() != on.crop(box).tobytes()
    assert board._setup_wifi_tap((x0 + x1) / 2, (y0 + y1) / 2)
    assert board.menu_open and board.wifi_menu.busy == "scan"


def test_scan_retains_security_and_touch_reports_unsupported_networks(board, monkeypatch):
    board, _ = board
    def networks(*args, **kw):
        return "Corp:93:WPA2 802.1X\nModern Guest:85:OWE\nHome:75:WPA2\n"
    monkeypatch.setattr(wifi, "_nmcli", networks)
    monkeypatch.setattr(wifi, "scan", lambda: read_scan(rescan=False))
    # Keep a reference because the setup fixture replaces the public scan method.
    menu = open_wifi(board)
    assert [n["security"] for n in menu.networks] == ["WPA2 802.1X", "OWE", "WPA2"]
    board._menu_tap(*hit(menu, "network:0"))
    assert menu.view == "list" and "Enterprise" in menu.note
    board._menu_tap(*hit(menu, "network:1"))
    assert menu.view == "list" and "Enhanced Open" in menu.note
    board._menu_tap(*hit(menu, "network:2"))
    assert menu.view == "password"
