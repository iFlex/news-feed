import httpx
import pytest

from app.catalog import load_catalog, source_key
from app.discovery import DiscoveryError, discover, feed_links_from_html, normalize_input, special_candidates

RSS = b"""<?xml version="1.0"?><rss version="2.0"><channel><title>Example Blog</title>
<item><title>Hello</title><link>https://example.com/hello</link></item></channel></rss>"""


def test_catalog_loads_and_is_unique():
    groups, entries = load_catalog()
    assert "Research papers (arXiv)" in groups
    assert len(entries) > 50
    assert len({e.id for e in entries}) == len(entries)
    assert len({source_key(e.type, e.config) for e in entries}) == len(entries)  # no duplicate sources
    assert all(e.group in groups for e in entries)


def test_source_key_matching():
    assert source_key("rss", {"url": "https://WWW.Example.com/feed/"}) == source_key("rss", {"url": "https://example.com/feed"})
    assert source_key("arxiv", {"category": "cs.DC"}) != source_key("arxiv", {"category": "cs.AI"})


def test_catalog_endpoint_marks_added(client):
    entries = client.get("/api/catalog").json()["entries"]
    verge = next(e for e in entries if e["name"] == "The Verge")
    assert verge["added_source_id"] is None and verge["type_display"] == "RSS / Atom feed"
    # Add it with a slightly different spelling of the same URL; it should be recognized.
    src = client.post("/api/sources", json={"type": "rss", "config": {"url": "https://theverge.com/rss/index.xml/"}}).json()
    verge = next(e for e in client.get("/api/catalog").json()["entries"] if e["name"] == "The Verge")
    assert verge["added_source_id"] == src["id"]


def test_discovery_helpers():
    assert normalize_input(" arstechnica.com ") == "https://arstechnica.com"
    with pytest.raises(DiscoveryError):
        normalize_input("   ")
    page = """<html><head><title>Ars Technica</title>
      <link rel="alternate" type="application/rss+xml" title="Ars Technica" href="/feed/">
      <link rel="stylesheet" href="/style.css">
      <link type='application/atom+xml' rel='alternate home' href='https://cdn.example.com/atom.xml'>
    </head></html>"""
    assert feed_links_from_html(page, "https://arstechnica.com/") == [
        ("https://arstechnica.com/feed/", "Ars Technica"),
        ("https://cdn.example.com/atom.xml", ""),
    ]
    yt = special_candidates("https://www.youtube.com/@veritasium")
    assert yt[0].type == "youtube" and yt[0].config == {"channel": "https://www.youtube.com/@veritasium"}
    assert special_candidates("https://bsky.app/profile/jay.bsky.team")[0].config == {"handle": "jay.bsky.team"}
    assert special_candidates("https://arxiv.org/list/cs.DC/recent")[0].config["category"] == "cs.DC"
    assert special_candidates("https://example.com") == []


def test_feed_titles_and_comment_feeds():
    from app.discovery import clean_feed_title

    assert clean_feed_title("Krebs on Security » Feed") == "Krebs on Security"
    assert clean_feed_title("RSS") == ""
    assert clean_feed_title("Simon Willison’s Weblog") == "Simon Willison’s Weblog"

    page = (
        b'<html><head><title>Mag</title>'
        b'<link rel="alternate" type="application/rss+xml" title="Mag &raquo; Comments Feed" href="/comments/feed/">'
        b"</head></html>"
    )
    routes = {
        "https://mag.example.com/": (page, "text/html"),
        "https://mag.example.com/feed": (RSS, "application/rss+xml"),
    }
    with _client(routes) as c:
        (found,) = discover(c, "https://mag.example.com/")
        assert found.config == {"url": "https://mag.example.com/feed"}  # probed main feed beats comments feed


def _client(routes):
    def handler(request: httpx.Request) -> httpx.Response:
        body, ctype = routes.get(str(request.url), (None, None))
        if body is None:
            return httpx.Response(404)
        return httpx.Response(200, content=body, headers={"content-type": ctype})

    return httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=True)


def test_discover_flows():
    html_with_link = b'<html><head><title>Site</title><link rel="alternate" type="application/rss+xml" href="/rss.xml"></head></html>'
    html_without = b"<html><head><title>Bare Site</title></head><body>hi</body></html>"
    routes = {
        "https://feed.example.com/rss.xml": (RSS, "application/rss+xml"),
        "https://linked.example.com/": (html_with_link, "text/html"),
        "https://bare.example.com/": (html_without, "text/html"),
        "https://bare.example.com/feed": (RSS, "application/xml"),
        "https://nothing.example.com/": (html_without, "text/html"),
    }
    with _client(routes) as c:
        (direct,) = discover(c, "feed.example.com/rss.xml")
        assert direct.config == {"url": "https://feed.example.com/rss.xml"} and direct.name == "Example Blog"
        (linked,) = discover(c, "https://linked.example.com/")
        assert linked.config == {"url": "https://linked.example.com/rss.xml"} and linked.name == "Site"
        (probed,) = discover(c, "https://bare.example.com/")
        assert probed.config == {"url": "https://bare.example.com/feed"}
        with pytest.raises(DiscoveryError):
            discover(c, "https://nothing.example.com/")
