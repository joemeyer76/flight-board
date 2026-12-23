import importlib.util
import json
import threading
from http.client import HTTPConnection
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location(
    "ig_login", Path(__file__).resolve().parents[1] / "deploy/flight/instagram.py"
)
ig = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ig)


def test_media(monkeypatch):
    def graph(path, token="", **params):
        if path == "oauth/access_token":
            return {"access_token": "never-return-this"}
        if path == "debug_token":
            return {
                "data": {
                    "is_valid": True,
                    "app_id": ig.APP,
                    "granular_scopes": [
                        {"scope": "instagram_basic", "target_ids": ["123"]}
                    ],
                }
            }
        assert path == "123/media"
        return {
            "data": [
                {"media_type": "VIDEO", "media_url": "skip"},
                {
                    "media_type": "CAROUSEL_ALBUM",
                    "children": {
                        "data": [{"media_type": "IMAGE", "media_url": "photo"}]
                    },
                },
            ]
        }

    monkeypatch.setattr(ig, "graph", graph)
    assert ig.media("test", "local") == {"urls": ["photo"]}


def test_exchange(monkeypatch, tmp_path):
    key = tmp_path / "key"
    monkeypatch.setattr(ig, "KEY", key)
    monkeypatch.setattr(
        ig,
        "media",
        lambda code, secret: (
            {"urls": ["still"]} if code == "test" else pytest.fail("unexpected code")
        ),
    )
    with ig.ThreadingHTTPServer(("127.0.0.1", 0), ig.Handler) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()

        def post(path, data, cookie="", origin=ig.SITE):
            with_conn = HTTPConnection(*server.server_address, timeout=3)
            with_conn.request(
                "POST",
                "/ig/" + path,
                json.dumps(data),
                {
                    "Origin": origin,
                    "Cookie": cookie,
                    "Content-Type": "application/json",
                },
            )
            r = with_conn.getresponse()
            return (
                r.status,
                json.loads(r.read()),
                r.getheader("Set-Cookie").split(";")[0],
            )

        try:
            assert post("start", {})[0] == 503
            key.write_text("a" * 32)
            assert post("start", {}, origin="https://invalid.example")[0] == 403
            status, body, cookie = post("start", {})
            assert status == 200
            state = body["state"]
            assert post("exchange", {"state": state})[0] == 400
            assert post("exchange", {"state": state}, cookie)[0] == 400
            assert (
                post("exchange", {"state": state + "X", "code": "bad"}, cookie)[0]
                == 400
            )
            assert post("exchange", {"state": state, "code": "test"}, cookie)[:2] == (
                200,
                {"urls": ["still"]},
            )
        finally:
            server.shutdown()
