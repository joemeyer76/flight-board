"""Offline regression checks. No hardware, internet or account required."""

import io
import sqlite3
import threading
from dataclasses import replace
from datetime import datetime
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer

import pytest
from PIL import Image
from test_stage1 import ac, make_board

from flightboard import (
    cloud,
    pair,
    panels,
    photos,
    render,
    sources,
    stats,
    web,
    workers,
)


def picture(color="blue"):
    data = io.BytesIO()
    im = Image.new("RGB", (155, 260), color)
    exif = im.getexif()
    exif[270] = "private"
    im.save(data, "JPEG", exif=exif)
    return data.getvalue()


@pytest.fixture
def lcd(tmp_path, monkeypatch):
    monkeypatch.setattr(photos, "ROOT", tmp_path)
    monkeypatch.setattr(render, "LOOK", None)
    b, s, d, t = make_board(tmp_path)
    b.cfg = replace(b.cfg, display=replace(b.cfg.display, backend="lcd"), photos={"mode": "flights"})
    b.animated = True
    d.panel = panels.get("lcd_hdmi")
    return b, s, d, t


def test_interrupt_and_resume(lcd):
    b, s, d, t = lcd
    photos.store(picture())
    assert b.step() == "photos"
    s.planes = [replace(ac("aa", 0.01), speed_kt=151)]
    t[0] += 1
    assert b.step().speed_kt == 151
    t[0] += 15
    s.planes = [replace(ac("aa", 0.02), speed_kt=222)]
    assert b.step().speed_kt == 222
    assert b.step() is None
    s.planes = []
    t[0] += 1
    b.step()
    assert b.screen[0] == "last"
    t[0] += 190
    assert b.step() == "photos"


def test_album(lcd):
    b, s, d, t = lcd
    assert isinstance(b.step(), stats.Summary)
    for c in ("red", "green", "red"):
        photos.store(picture(c))
    assert len(photos.files()) == 2
    with Image.open(photos.files()[0]) as im:
        assert not im.getexif()
    b.step()
    start = b.album.current
    t[0] += 31
    assert b.step() == "photos" and b.album.current != start
    b.album.tap(0.4, 0.5, t[0])
    b.album.tap(0.4, 0.5, t[0])
    assert b.album.paused
    before = b.album.current
    t[0] += 61
    b.step()
    assert b.album.current == before
    b.album.tap(0.8, 0.5, t[0])
    b.step()
    assert b.album.current == start
    photos.erase("all")
    assert isinstance(b.step(), stats.Summary)


def test_only(lcd):
    b, s, d, t = lcd
    b.cfg = replace(b.cfg, photos={"mode": "only"})
    photos.store(picture())
    s.fetch = lambda: pytest.fail("unnecessary fetch")
    assert b.step() == "photos"


def test_offline_swipe(lcd):
    b, s, d, t = lcd
    b.cfg = replace(b.cfg, photos={}, display=replace(b.cfg.display, screens=("skymap",)))

    def boom():
        raise OSError

    s.fetch = boom
    b.step()
    b.swipe("left")
    assert b.manual[0] == "offline"
    t[0] += 400
    assert b.step() == "offline" and b.manual is None
    b.cfg = replace(b.cfg, photos={"mode": "flights"})
    photos.store(picture())
    assert b.step() == "photos"


def test_readonly_lock(tmp_path):
    path = tmp_path / "locked.sqlite"
    db = sqlite3.connect(path)
    db.execute("create table keep(x)")
    db.execute("begin exclusive")
    try:
        with pytest.raises(sqlite3.OperationalError):
            stats.open_db(path)
    finally:
        db.rollback()
        db.close()
    assert not (tmp_path / "locked.sqlite.bad").exists()
    conn = stats.open_db(path)
    assert conn.execute("select count(*) from keep").fetchone() == (0,)
    conn.close()


def test_parser():
    good = {"hex": "ABC", "lat": 1, "lon": 2}
    assert sources.parse({"ac": [{}, None, dict(good, lat=None), good]})[0].hex == "abc"
    with pytest.raises(ValueError):
        sources.parse({"ac": [dict(good, lon=999)]})


def test_cloud_reconciliation(lcd, monkeypatch):
    local = photos.store(picture())
    page = {
        "value": [
            {
                "id": "A",
                "eTag": "1",
                "file": {"mimeType": "image/jpeg"},
                "@microsoft.graph.downloadUrl": "https://example.test/a",
            }
        ]
    }
    monkeypatch.setattr(cloud, "fetch", lambda url, *a, **kw: picture() if kw.get("binary") else page)
    cloud.sync(cloud.generation, "example")
    cloud.sync(cloud.generation, "example")
    assert len(photos.files()) == 2
    page["@odata.nextLink"] = "https://other.test/"
    page["value"] = []
    with pytest.raises(ValueError):
        cloud.sync(cloud.generation, "example")
    assert len(photos.files()) == 2
    del page["@odata.nextLink"]
    cloud.sync(cloud.generation, "example")
    assert [p.name for p in photos.files()] == [local]


def test_google_picker(lcd, monkeypatch):
    responses = iter(
        [
            dict(id="1", pickerUri="https://photos.google.com"),
            dict(id="1", mediaItemsSet=True),
            {"mediaItems": [{"type": "PHOTO", "mediaFile": {"baseUrl": "https://example.test/image"}}]},
            picture(),
            b"",
        ]
    )
    monkeypatch.setattr(cloud, "fetch", lambda *a, **kw: next(responses))
    monkeypatch.setattr(cloud, "time", type("Clock", (), {"sleep": lambda s: None}))
    monkeypatch.setattr(
        cloud,
        "threading",
        type("Threads", (), {"Thread": lambda target, daemon: type("Job", (), {"start": target})}),
    )
    cloud.google("fake")
    assert len(photos.files()) == 1 and not cloud.state["picker"]


def test_upload_bounds(lcd):
    with pytest.raises(ValueError):
        photos.store(b"not a photo")
    assert not photos.files()


def test_pair_and_upload(lcd, monkeypatch):
    monkeypatch.setattr(web, "sessions", {})
    with ThreadingHTTPServer(("127.0.0.1", 0), web.Handler) as srv:
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            host = "127.0.0.1:" + str(srv.server_port)

            def post(path, data=b"", **extra):
                c = HTTPConnection(host, timeout=3)
                c.request("POST", path, data, {"Origin": "http://" + host, **extra})
                response = c.getresponse()
                response.read()
                return response

            assert post("/upload", picture()).status == 401
            assert post("/request").status == 200
            pin = pair.challenge()
            assert pin
            cookie = post("/pair", "pin=" + pin).getheader("Set-Cookie").split(";")[0]
            assert not pair.challenge()
            assert post("/upload", picture(), Cookie=cookie).status == 401
            headers = {"Cookie": cookie, "X-Board": "1"}
            assert post("/upload", picture(), Origin="https://example.test", **headers).status == 403
            assert post("/upload", picture(), **headers).status == 200
            assert post("/instagram/import", b"[]").status == 401
            monkeypatch.setenv("FLIGHTBOARD_INSTAGRAM", "1")
            assert post("/instagram/import", b"[]", **headers).status == 400
            from flightboard import igmedia
            monkeypatch.setattr(igmedia, "import_images", lambda data: (1, 0))
            assert post("/instagram/import", b'["https://s.fbcdn.net/1"]', **headers).status == 200
            assert not cloud.state["instagramBusy"]
            assert post("/instagram/upload", picture()).status == 401
            assert post("/instagram/upload", picture(), **headers).status == 200
            photo = next(photos.library().glob("instagram-*.jpg"))
            assert cloud.connections()["instagramCount"] == 1
            assert photo.read_bytes().startswith(photos.SEALED)
            assert b"private" not in photos.read_photo(photo)
            assert post("/clear-import", b"provider=instagram", **headers).status == 200
            assert not photo.exists()
            assert cloud.connections()["instagramCount"] == 0
            assert len(photos.files()) == 1
        finally:
            srv.shutdown()


def test_nonblocking_poll():
    event = threading.Event()
    poll = workers.Poll(lambda: event.wait(2), 10)
    try:
        with pytest.raises(workers.Pending):
            poll.read()
        event.set()
        assert poll.pending.result(timeout=2)
        assert poll.read()
    finally:
        event.set()
        poll.pool.shutdown()


@pytest.mark.parametrize("fit", ["fill", "fit"])
def test_render(lcd, fit):
    path = photos.library() / photos.store(picture())
    when = datetime(2026, 12, 12, 13, 28)
    assert photos.frame(path, (1024, 600), {"fit": fit}, when).size == (1024, 600)
    assert photos.analog((1024, 600), when, "").size == (1024, 600)


def test_private_mirror_and_clock(lcd, tmp_path):
    from flightboard.display import FramebufferDisplay

    b, s, d, t = lcd
    mirror = tmp_path / "mirror.png"
    b.display = FramebufferDisplay(d.panel, tmp_path / "fb", mirror)
    photos.store(picture())
    assert b.step() == "photos"
    assert not mirror.exists()
    assert (tmp_path / "fb").stat().st_size == 1024 * 600 * 4
    b._draw(("pair", "000000"), pair.card(d.panel, "https://example.test", "000000"), t[0])
    assert not mirror.exists()


def test_settings_reloaded(lcd, tmp_path):
    from flightboard import config

    b, s, d, t = lcd
    path = tmp_path / "config.toml"
    path.write_text('[location]\nlat=1\nlon=2\n[display]\npanel="lcd_hdmi"\nbackend="lcd"')
    b.cfg = config.load(path)
    b.config_path = path
    web.settings.update(path, {"photos": {"mode": "only"}})
    b._reload()
    assert b._mode() == "only"


def test_microsoft_device_flow(lcd, monkeypatch):
    from types import SimpleNamespace

    monkeypatch.setattr(cloud, "CLIENT", "client")
    monkeypatch.setattr(cloud, "state", dict(drive="Disconnected", code=""))
    monkeypatch.setattr(cloud, "time", SimpleNamespace(monotonic=lambda: 0, sleep=lambda s: None))
    monkeypatch.setattr(
        cloud, "threading", SimpleNamespace(Thread=lambda target, daemon: SimpleNamespace(start=target))
    )
    replies = iter(
        [
            dict(expires_in=600, user_code="code", device_code="test",
                 verification_uri="https://www.microsoft.com/link"),
            dict(error="authorization_pending"),
            dict(refresh_token="test"),
        ]
    )
    monkeypatch.setattr(cloud, "oauth", lambda *args, **kw: next(replies))
    cloud.authorize()
    assert cloud.state["verification"] == "https://www.microsoft.com/link"
    assert cloud.token_file().read_text() == "test"
    assert cloud.token_file().stat().st_mode & 0o077 == 0
    photos.store(picture(), "drive-one")
    cloud.disconnect()
    assert not cloud.token_file().exists() and not photos.files()


def test_photo_quiet_hours(lcd):
    from datetime import time

    from flightboard.config import QuietHours

    b, s, d, t = lcd
    photos.store(picture())
    b.cfg = replace(
        b.cfg,
        quiet_hours=QuietHours(time(0), time(23, 59)),
        display=replace(b.cfg.display, quiet_screen="clock"),
    )
    assert b.step() == "clock"


def test_registration_stays_in_history(lcd):
    b, s, d, t = lcd
    from flightboard.model import SAMPLE

    b.stats.record(replace(SAMPLE, registration="NTEST"), t[0])
    assert b.stats.recent(1)[0].registration == "NTEST"


def test_new_onedrive_folder(lcd, monkeypatch):
    urls = []

    def first_use(url, token):
        urls.append(url)
        if len(urls) == 1:
            raise cloud.error.HTTPError(url, 404, "Missing folder", {}, None)
        return {"value": []}

    monkeypatch.setattr(cloud, "fetch", first_use)
    cloud.sync(cloud.generation, "example")
    assert urls == [cloud.GRAPH, cloud.GRAPH.removesuffix("/children"), cloud.GRAPH]
    assert cloud.preferences()["driveAt"]
