"""Stateless Flight Board OAuth exchange. Never persist or log credentials or media URLs."""

import hashlib
import hmac
import json
import re
import secrets
import time
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib import parse, request

SITE = "https://flight.thedreamingtree.com"
CALLBACK = SITE + "/instagram.html"
APP = "2074257189955312"
GRAPH = "https://graph.facebook.com/v25.0/"
KEY = Path("/run/instagram/secret")


class NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def graph(path, token="", **params):
    headers = {"Authorization": "Bearer " + token} if token else {}
    url = GRAPH + path + "?" + parse.urlencode(params)
    with request.build_opener(NoRedirect()).open(
        request.Request(url, headers=headers), timeout=12
    ) as r:
        return json.loads(r.read(2_000_000))


def media(code, secret):
    token = graph(
        "oauth/access_token",
        client_id=APP,
        redirect_uri=CALLBACK,
        client_secret=secret,
        code=code,
    )["access_token"]
    info = graph("debug_token", APP + "|" + secret, input_token=token)["data"]
    if str(info["app_id"]) != APP or not info["is_valid"]:
        raise ValueError()
    ids = {
        str(i)
        for scope in info["granular_scopes"]
        if scope["scope"] == "instagram_basic"
        for i in scope.get("target_ids", [])
    }
    if len(ids) != 1 or not re.fullmatch("[0-9]+", next(iter(ids))):
        return {"error": "Choose exactly one professional Instagram account and retry."}
    proof = hmac.new(secret.encode(), token.encode(), hashlib.sha256).hexdigest()
    posts = graph(
        ids.pop() + "/media",
        token,
        appsecret_proof=proof,
        limit=20,
        fields="media_type,media_url,children{media_type,media_url}",
    )
    urls = []
    for post in posts["data"][:20]:
        items = (
            post.get("children", {}).get("data", [])
            if post.get("media_type") == "CAROUSEL_ALBUM"
            else [post]
        )
        for item in items[:20]:
            url = item.get("media_url")
            if item.get("media_type") == "IMAGE" and url and url not in urls:
                urls.append(url)
    return {"urls": urls[:20]}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, data, status=200, cookie=""):
        body = json.dumps(data).encode()
        self.send_response(status)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header(
            "Set-Cookie",
            "__Host-ig="
            + cookie
            + "; Secure; HttpOnly; SameSite=Lax; Path=/; Max-Age="
            + ("600" if cookie else "0"),
        )
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        if (
            self.headers.get("Origin") != SITE
            or self.headers.get("Content-Type") != "application/json"
        ):
            return self.reply({}, 403)
        if not KEY.is_file():
            return self.reply(
                {"error": "Instagram sign-in is awaiting server setup."}, 503
            )
        try:
            secret = KEY.read_text().strip()
            size = int(self.headers["Content-Length"])
            if not 0 < size <= 8192 or not re.fullmatch("[0-9a-fA-F]{32}", secret):
                raise ValueError()
            data = json.loads(self.rfile.read(size))

            def sign(state):
                return hmac.new(
                    secret.encode(), ("ig:" + state).encode(), hashlib.sha256
                ).hexdigest()

            if self.path == "/ig/start":
                state = str(int(time.time())) + "." + secrets.token_urlsafe(32)
                return self.reply({"state": state}, cookie=sign(state))
            state = data["state"]
            cookie = SimpleCookie(self.headers.get("Cookie", ""))["__Host-ig"].value
            if (
                self.path != "/ig/exchange"
                or not hmac.compare_digest(cookie, sign(state))
                or not 0 <= time.time() - int(state.split(".")[0]) <= 600
            ):
                raise ValueError()
            result = media(data["code"], secret)
        except Exception:  # noqa: BLE001 - never log provider exceptions containing credentials
            return self.reply(
                {"error": "Instagram sign-in failed. Restart from your paired board."},
                400,
            )
        self.reply(result)


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", 8081), Handler).serve_forever()
