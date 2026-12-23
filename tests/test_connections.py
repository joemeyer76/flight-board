from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
import tomllib

import pytest
from flightboard import cloud, photos, panels, render, web
from test_frame import picture
from test_stage1 import make_board


@pytest.fixture
def album(tmp_path, monkeypatch):
    monkeypatch.setattr(photos, "ROOT", tmp_path)
    monkeypatch.setattr(cloud, "state", dict(drive="Disconnected", code="", google="", picker=""))
    monkeypatch.setattr(cloud, "CLIENT", "test")
    monkeypatch.setattr(cloud, "generation", 0)
    monkeypatch.setattr(
        cloud, "threading", SimpleNamespace(Thread=lambda target, daemon: SimpleNamespace(start=target))
    )
    return tmp_path


def test_folder_choice(album, monkeypatch):
    cloud.token_file().write_text("test")

    def feed(url, *args, **kwargs):
        if url == cloud.GRAPH:
            return {"value": [{"folder": {}, "name": "Family Trips"}]}
        if kwargs.get("binary"):
            return picture()
        assert url.endswith("approot:/Family%20Trips:/children")
        return {
            "value": [
                {
                    "file": {"mimeType": "image/jpeg"},
                    "id": "a",
                    "eTag": "b",
                    "@microsoft.graph.downloadUrl": "https://example.org/test",
                }
            ]
        }

    monkeypatch.setattr(cloud, "fetch", feed)
    cloud.sync(0, "x")
    with pytest.raises(ValueError):
        cloud.update_drive(dict(folder="../other"))
    cloud.update_drive(dict(folder="Family Trips", minutes="15"))
    cloud.sync(1, "x")
    assert cloud.connections()["prefs"]["minutes"] == 15
    assert len(photos.files()) == 1
    monkeypatch.setattr(cloud, "fetch", lambda *a: {"value": []})
    cloud.sync(1, "x")
    assert len(photos.files()) == 1
    cloud.disconnect()
    assert not photos.files()


def test_flickr_import(album, monkeypatch):
    calls = []

    def get(url, **kwargs):
        calls.append(url)
        if kwargs.get("binary"):
            return picture()
        return {
            "items": [
                {"media": {"m": "https://live.staticflickr.com/12/34_abc_m.jpg"}},
                {"media": {"m": "https://other.invalid/file.jpg"}},
            ]
        }

    monkeypatch.setattr(cloud, "fetch", get)
    with pytest.raises(ValueError):
        cloud.flickr("bad", "")
    cloud.flickr("12345@N01", "day trip")
    assert len(calls) == 2 and "day+trip" in calls[0]
    assert calls[1] == "https://live.staticflickr.com/12/34_abc.jpg"
    assert len(photos.files()) == 1
    photos.store(picture(), "local")
    cloud.clear_import("flickr")
    assert len(photos.files()) == 1 and photos.files()[0].name.startswith("local-")
    assert not cloud.preferences()["user"]


def test_frame_button(album):
    board, _, display, _ = make_board(album)
    board.animated = True
    board.config_path = album / "config.toml"
    board.config_path.write_text("[photos]\nseconds=50\n")
    display.panel = panels.get("lcd_hdmi")
    board._show_menu = lambda: None
    zone = dict(render.menu_zones(display.panel))["frame"]
    for target in ("flights", "only", "board"):
        board._menu_tap(0.5, (zone[1] + zone[3]) / 2)
        assert board._mode() == target
        assert tomllib.loads(board.config_path.read_text())["photos"] == dict(mode=target, seconds=50)


def test_google_signin_addresses(monkeypatch):
    monkeypatch.delenv("FLIGHTBOARD_GOOGLE_ORIGIN", raising=False)
    assert cloud.google_allowed("http://localhost:8443", "127.0.0.1")
    assert not cloud.google_allowed("http://localhost:8443", "192.168.0.3")
    assert not cloud.google_allowed("https://board.example.org", "192.168.0.3")
    monkeypatch.setenv("FLIGHTBOARD_GOOGLE_ORIGIN", "https://Board.example.org/")
    assert cloud.google_allowed("https://board.example.org", "192.168.0.3")
    assert not cloud.google_allowed("https://board.example.org.evil.com", "192.168.0.3")
    for origin in ("https://flighttracker.local", "https://10.0.0.1", "https://user@x.org",
                   "http://board.example.org", "https://board.example.org/path", "javascript:alert(1)"):
        monkeypatch.setenv("FLIGHTBOARD_GOOGLE_ORIGIN", origin)
        assert not cloud.google_origin()


def test_sealed_imports_and_migration(tmp_path, monkeypatch):
    monkeypatch.setattr(photos, "ROOT", tmp_path)
    path = photos.library() / photos.store(picture(), "google")
    assert path.read_bytes().startswith(photos.SEALED)
    raw = photos.read_photo(path)
    assert raw[:2] == b"\xff\xd8"
    assert photos.background(path, (64, 48), "fit").size == (64, 48)
    path.write_bytes(raw)
    photos.protect_imports()
    photos.protect_imports()
    assert photos.read_photo(path) == raw and path.read_bytes() != raw
    path.write_bytes(path.read_bytes()[:-1])
    with pytest.raises(OSError):
        photos.read_photo(path)
    (tmp_path / "album.key").unlink()
    with pytest.raises(OSError):
        photos.read_photo(path)


def test_phone_picker_requires_opt_in(monkeypatch):
    monkeypatch.delenv("FLIGHTBOARD_PHONE_PICKER", raising=False)
    assert not cloud.google_allowed("https://flighttracker.local", "192.168.1.4")
    monkeypatch.setenv("FLIGHTBOARD_PHONE_PICKER", "1")
    assert cloud.google_allowed("https://flighttracker.local", "192.168.1.4")
    assert not cloud.google_allowed("http://flighttracker.local", "192.168.1.4")
    assert not cloud.google_allowed("https://other.local", "192.168.1.4")
