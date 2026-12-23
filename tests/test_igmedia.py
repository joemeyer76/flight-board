from flightboard import igmedia


def test_images():
    def photo(url):
        return {"media_type": "IMAGE", "media_url": url}

    good = "https://scontent.cdninstagram.com/test.jpg"
    other = "https://scontent.fbcdn.net/a.jpg"
    invalid = [
        "http://cdn.fbcdn.net/a",
        "https://cdn.fbcdn.net.evil.test/a",
        "https://x@cdn.fbcdn.net/a",
        "https://example.org/a",
        None,
    ]
    posts = [photo(url) for url in invalid] + [
        photo(good),
        {
            "media_type": "CAROUSEL_ALBUM",
            "children": {
                "data": [
                    {"media_type": "VIDEO", "media_url": other + "1"},
                    photo(good),
                    photo(other),
                ]
            },
        },
    ]
    assert list(igmedia.images({"data": posts})) == [good, other]
    assert (
        len(list(igmedia.images({"data": [photo(good + str(i)) for i in range(30)]})))
        == 20
    )


def test_download(tmp_path, monkeypatch):
    import io

    from PIL import Image

    monkeypatch.setattr(igmedia.photos, "ROOT", tmp_path)
    buf = io.BytesIO()
    Image.new("RGB", (50, 50), "blue").save(buf, "JPEG")

    class Client:
        def open(self, url, timeout):
            assert timeout <= 15
            return io.BytesIO(buf.getvalue() if url.endswith("jpg") else b"invalid")

    monkeypatch.setattr(igmedia.request, "build_opener", lambda _: Client())
    response = {
        "data": [
            {"media_type": "IMAGE", "media_url": "https://s.cdninstagram.com/" + name}
            for name in ("a.jpg", "b.jpg", "bad.png")
        ]
    }
    assert igmedia.import_images(response) == (1, 1)
    (saved,) = igmedia.photos.files()
    assert saved.name.startswith("instagram-")
    assert saved.read_bytes().startswith(igmedia.photos.SEALED)
    assert Image.open(io.BytesIO(igmedia.photos.read_photo(saved))).size == (50, 50)
