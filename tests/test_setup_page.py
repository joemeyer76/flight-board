import urllib.error

import pytest

from flightboard import settings, web, wifi


@pytest.fixture
def board(tmp_path, monkeypatch):
    cfg = tmp_path / "config.toml"
    cfg.write_text('[location]\nlat = 27.95\nlon = -82.46\nlabel = "Tampa, FL"\n')
    monkeypatch.setattr(web, "CONFIG", cfg)
    monkeypatch.setattr(wifi, "current_ssid", lambda: "Home")
    monkeypatch.setattr(wifi, "scan", lambda: [{"ssid": "Home", "secure": True}])
    monkeypatch.setattr(wifi, "saved_networks", lambda: [{"ssid": "Home", "secure": True}])
    return monkeypatch


def test_setup_mode_puts_wifi_first(board):
    board.setattr(wifi, "hotspot_active", lambda: True)
    html = web.page()
    assert html.index("Step 1: connect to your Wi-Fi") < html.index("Where is the board?")
    assert "Connect Wi-Fi first" in html
    assert html.count('action="/wifi"') == 1


def test_normal_mode_keeps_wifi_last(board):
    board.setattr(wifi, "hotspot_active", lambda: False)
    html = web.page()
    assert "Step 1" not in html and "Connect Wi-Fi first" not in html
    assert html.index("Where is the board?") < html.index("<h2>Wi-Fi</h2>")
    assert html.count('action="/wifi"') == 1


def test_address_lookup_offline_gives_a_plain_message(board):
    def offline(_q, timeout=10):
        raise urllib.error.URLError("Temporary failure in name resolution")
    board.setattr(settings, "geocode", offline)
    with pytest.raises(ValueError, match="needs the internet"):
        web.Handler._handle(None, "/location", {"address": "33602"})


def test_time_sync_kick_rules():
    k = wifi.needs_time_kick
    assert not k(None, False, 9999)          # offline: nothing to sync with
    assert not k(60, False, 9999)            # just came online: give it a moment
    assert k(150, False, 9999)               # online a while, still unsynced: kick
    assert not k(150, True, 9999)            # synced: leave it alone
    assert not k(900, False, 100)            # kicked recently: wait
