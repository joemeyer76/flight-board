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


def test_theme_preview_renders_every_theme_mode_and_screen(board):
    from flightboard import theme
    for name in theme.THEMES:
        for mode in ("light", "dark"):
            for screen, _ in web.PREVIEW_SCREENS:
                data = web.preview_jpeg({"theme": name, "mode": mode, "screen": screen})
                assert data[:2] == b"\xff\xd8" and len(data) > 5000   # a real JPEG


def test_theme_preview_ignores_bad_values(board):
    data = web.preview_jpeg({"theme": "<script>", "mode": "x", "font": "../etc",
                             "screen": "nope", "custom": "on", "bg": "javascript:"})
    assert data[:2] == b"\xff\xd8"


def test_custom_colors_only_when_ticked():
    form = {"theme": "classic", "bg": "#112233", "fg": "#ffffff", "accent": "#ff8800"}
    assert web.appearance_from(form)["bg"] == ""
    assert web.appearance_from({**form, "custom": "on"})["bg"] == "#112233"


def test_page_has_live_preview(board):
    board.setattr(wifi, "hotspot_active", lambda: False)
    html = web.page()
    assert 'id="pv"' in html and "/preview.jpg?" in html and 'data-scr="markets"' in html


def test_ufo_route_and_text_size_save_and_preview(board):
    import tomllib

    for label in ('Hangar "#7" 🛸', '  north   hangar  '):
        form = {"ufo_route": label, "text_size": "compact"}
        web.Handler._handle(None, "/appearance", form)
        saved = tomllib.loads(web.CONFIG.read_text())["appearance"]
        assert saved["ufo_route"] == " ".join(label.split())
        assert saved["text_size"] == "compact"
    assert web.appearance_from({"text_size": "invalid"})["text_size"] == "standard"
    assert web.appearance_from({"ufo_route": ""})["ufo_route"] == "your mom's house"
    assert len(web.appearance_from({"ufo_route": "x" * 128})["ufo_route"]) == 64
    preview = {"screen": "ufo", "theme": "copperworks", "mode": "dark", "font": "poppins"}
    assert web.preview_jpeg({**preview, "ufo_route": "north hangar"}) != web.preview_jpeg(preview)
    assert web.preview_jpeg({**preview, "text_size": "large"}) != web.preview_jpeg(
        {**preview, "text_size": "compact"})


def test_overhead_altitude_options(board):
    import tomllib

    board.setattr(wifi, "hotspot_active", lambda: False)
    assert 'value="50000" selected>50,000 ft' in web.page()
    for feet in range(5000, 50001, 5000):
        form = {"radius": "25", "max_altitude_ft": str(feet)}
        web.Handler._handle(None, "/options", form)
        saved = tomllib.loads(web.CONFIG.read_text())["filter"]
        assert saved == {"radius_mi": 25.0, "max_altitude_ft": feet}
        assert f'value="{feet}" selected>{feet:,} ft' in web.page()
    for bad in ("0", "7500", "55000", "bad"):
        with pytest.raises(ValueError, match="altitude"):
            web.Handler._handle(None, "/options", {"max_altitude_ft": bad})
    settings.update(web.CONFIG, {"filter": {"max_altitude_ft": 12500}})
    assert "12,500 ft (custom)" in web.page()
    web.Handler._handle(None, "/options", {"radius": "10"})
    assert tomllib.loads(web.CONFIG.read_text())["filter"]["max_altitude_ft"] == 12500
