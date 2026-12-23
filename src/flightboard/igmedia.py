"""Download recent still images from an authorized Instagram media response."""

import re
from urllib import request

from . import photos

FIELDS = "media_type,media_url,children{media_type,media_url}"
LIMIT = 20


def images(response):
    """Ignore videos and untrusted links. Never follow paging URLs or send a bearer to the CDN."""
    seen = set()
    for post in response["data"][:LIMIT]:
        items = [post]
        if post.get("media_type") == "CAROUSEL_ALBUM":
            items = post.get("children", {}).get("data", [])[:LIMIT]
        for item in items:
            if item.get("media_type") != "IMAGE":
                continue
            url = item.get("media_url")
            if not isinstance(url, str) or url in seen:
                continue
            if not re.match(
                r"https://(?:[a-zA-Z0-9-]+\.)+(?:cdninstagram\.com|fbcdn\.net)/", url
            ):
                continue
            seen.add(url)
            yield url
            if len(seen) >= LIMIT:
                return


class _NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def import_images(response):
    client = request.build_opener(_NoRedirect())
    saved = set()
    failed = 0
    for url in images(response):
        try:
            with client.open(url, timeout=12) as stream:
                raw = stream.read(photos.MAX_FILE + 1)
            saved.add(photos.store(raw, "instagram"))
        except (OSError, ValueError):
            failed += 1
    return len(saved), failed
