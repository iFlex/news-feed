from datetime import datetime
from types import SimpleNamespace

import pytest

from app.adapters.arxiv import ArxivAdapter, build_query
from app.adapters.rss import RssAdapter, parse_feed
from app.ingestion.enrich import extract_preview_image
from app.ingestion.routing import categories_for, rule_matches
from app.util import canonicalize_url, strip_html, truncate

RSS = b"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:media="http://search.yahoo.com/mrss/">
<channel>
  <title>Example Engineering</title>
  <link>https://example.com</link>
  <item>
    <title>Scaling &amp; Sharding at Example</title>
    <link>https://example.com/posts/sharding?utm_source=rss</link>
    <guid isPermaLink="false">post-1</guid>
    <dc:creator>Jane Doe</dc:creator>
    <pubDate>Mon, 11 Nov 2024 10:00:00 GMT</pubDate>
    <description>&lt;p&gt;How we &lt;b&gt;shard&lt;/b&gt; things.&lt;/p&gt;</description>
    <media:thumbnail url="https://example.com/img/sharding.jpg"/>
  </item>
  <item>
    <title>No guid post</title>
    <link>https://example.com/posts/2</link>
    <description>&lt;img src="https://example.com/inline.png"&gt; Body text</description>
  </item>
  <item>
    <title>Broken: no link</title>
  </item>
</channel>
</rss>"""

ATOM = b"""<?xml version="1.0" encoding="utf-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <title>arXiv results</title>
  <entry>
    <id>http://arxiv.org/abs/2411.01234v2</id>
    <title>Consensus   in the
      Wild</title>
    <link href="http://arxiv.org/abs/2411.01234v2" rel="alternate" type="text/html"/>
    <published>2024-11-02T17:00:00Z</published>
    <summary>We study consensus.</summary>
    <author><name>Alice Smith</name></author>
    <author><name>Bob Jones</name></author>
  </entry>
</feed>"""


def test_parse_rss():
    items = parse_feed(RSS)
    assert len(items) == 2  # item without a link is skipped
    first, second = items
    assert first.title == "Scaling & Sharding at Example"
    assert first.guid == "post-1"
    assert first.authors == ["Jane Doe"]
    assert first.excerpt == "How we shard things."
    assert first.image_url == "https://example.com/img/sharding.jpg"
    assert first.published_at == datetime(2024, 11, 11, 10, 0, 0)
    assert second.guid == "https://example.com/posts/2"
    assert second.image_url == "https://example.com/inline.png"
    assert second.published_at is None


def test_parse_atom():
    (item,) = parse_feed(ATOM)
    assert item.title == "Consensus in the Wild"
    assert item.authors == ["Alice Smith", "Bob Jones"]
    assert item.url == "http://arxiv.org/abs/2411.01234v2"
    assert item.published_at == datetime(2024, 11, 2, 17, 0, 0)


def test_aggregator_boilerplate_excerpt_dropped():
    feed = b"""<?xml version="1.0"?><rss version="2.0"><channel><title>hn</title><item>
    <title>Show HN: Thing</title><link>https://example.com/thing</link>
    <description>&lt;p&gt;Article URL: https://example.com/thing&lt;/p&gt;&lt;p&gt;Comments URL: https://news.ycombinator.com/item?id=1&lt;/p&gt;</description>
    </item></channel></rss>"""
    (item,) = parse_feed(feed)
    assert item.excerpt == ""


def test_very_old_and_far_future_dates():
    feed = b"""<?xml version="1.0"?><rss version="2.0"><channel><title>t</title>
    <item><title>Old</title><link>https://e.com/1</link><pubDate>Mon, 01 Jan 1900 00:00:00 GMT</pubDate></item>
    <item><title>Far</title><link>https://e.com/2</link><pubDate>Fri, 01 Jan 3999 00:00:00 GMT</pubDate></item>
    </channel></rss>"""
    old, far = parse_feed(feed)
    assert old.published_at == datetime(1900, 1, 1)
    assert far.published_at == datetime(3999, 1, 1)


def test_parse_garbage_raises():
    with pytest.raises(ValueError):
        parse_feed(b"this is not a feed <<<")


def test_rss_validate():
    adapter = RssAdapter()
    assert adapter.validate({"url": " https://www.example.com/feed "}) == {"url": "https://www.example.com/feed"}
    assert adapter.default_name({"url": "https://www.example.com/feed"}) == "example.com"
    with pytest.raises(ValueError):
        adapter.validate({})
    with pytest.raises(ValueError):
        adapter.validate({"url": "ftp://example.com"})


def test_arxiv_validate_and_query():
    adapter = ArxivAdapter()
    assert adapter.validate({"category": "cs.DC"}) == {"category": "cs.DC", "max_results": 50}
    assert adapter.validate({"query": "abs:raft", "max_results": "999"})["max_results"] == 200
    with pytest.raises(ValueError):
        adapter.validate({})
    assert build_query("cs.RO", "abs:UAV OR abs:drone") == "cat:cs.RO AND (abs:UAV OR abs:drone)"
    assert build_query(None, "abs:raft") == "abs:raft"


def test_routing_keywords():
    assert rule_matches([], [], "anything")
    assert rule_matches(["xbox"], [], "The new Xbox is here")
    assert not rule_matches(["xbox"], [], "Xboxes are not matched as a whole word")
    assert not rule_matches(["xbox"], ["rumor"], "Xbox RUMOR roundup")
    assert rule_matches(["C++"], [], "Modern C++ tips")
    assert rule_matches(["Switch 2"], [], "Nintendo switch 2 review")
    assert rule_matches(["open source"], [], "Intel talks up Open-Source software")
    assert rule_matches(["zero-day"], [], "A zero day in Chrome")
    assert rule_matches(["zero-day"], [], "zeroday exploit")
    assert not rule_matches(["open source"], [], "opened sources")
    rules = [
        SimpleNamespace(category_id=1, include_keywords=["drone"], exclude_keywords=[]),
        SimpleNamespace(category_id=2, include_keywords=[], exclude_keywords=["drone"]),
    ]
    assert categories_for(rules, "DJI drone ban") == {1}
    assert categories_for(rules, "GPU prices") == {2}


def test_utils():
    assert canonicalize_url("https://WWW.Example.com/a/?utm_source=x&id=3#frag") == "https://example.com/a?id=3"
    assert canonicalize_url("https://example.com") == "https://example.com/"
    assert strip_html("<p>Hello <script>x()</script><b>world</b> &amp; co</p>") == "Hello world & co"
    assert truncate("one two three four", 9) == "one two…"


def test_extract_preview_image():
    page = '<html><head><meta content="/img/a.png" property="og:image"></head></html>'
    assert extract_preview_image(page, "https://example.com/post/1") == "https://example.com/img/a.png"
    assert extract_preview_image("<html></html>", "https://example.com") is None
