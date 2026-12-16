"""URL validation, SSRF protection, crawl limits and website retrieval (brief test 11).

No real network access: the crawler gets a fake fetcher and resolver.
"""

import pytest

from app.crawler import CrawlError, FetchResponse, SafeCrawler, html_to_text, validate_public_url


def public_resolver(host):
    return {"evil-redirect.com": ["93.184.216.34"], "internal.example.com": ["10.0.0.5"]}.get(host, ["93.184.216.34"])


@pytest.mark.parametrize("url", [
    "ftp://example.com/",
    "file:///etc/passwd",
    "http://localhost/",
    "http://127.0.0.1/",
    "http://169.254.169.254/latest/meta-data/",
    "http://[::1]/",
    "http://10.1.2.3/",
    "http://192.168.0.1/",
    "http://user:pw@example.com/",
    "http://example.com:8080/",
    "http://internal.example.com/",  # resolves to a private address
    "javascript:alert(1)",
])
def test_unsafe_urls_rejected(url):
    with pytest.raises(CrawlError):
        validate_public_url(url, public_resolver)


def test_public_url_accepted_and_fragment_removed():
    assert validate_public_url("https://example.com/about#team", public_resolver) == "https://example.com/about"


SITE = {
    "https://acme.example/": (200, "text/html", """<html><head><title>Acme Home</title><script>var x=1;</script></head>
        <body><nav>Menu Home About</nav><main><h1>Acme Robotics</h1><p>Acme builds warehouse robots for logistics.</p>
        <a href="/services">Services</a> <a href="https://other.example/x">External</a>
        <a href="/brochure.pdf">PDF</a> <a href="/private">Private</a> <a href="/moved">Moved</a></main></body></html>"""),
    "https://acme.example/services": (200, "text/html; charset=utf-8",
        "<html><title>Services</title><body><p>Consulting for factory automation projects.</p></body></html>"),
    "https://acme.example/private": (200, "text/html", "<p>secret</p>"),
    "https://acme.example/moved": (301, "text/html", ""),
    "https://acme.example/robots.txt": (200, "text/plain", "User-agent: *\nDisallow: /private\n"),
}


def fake_fetch(url):
    if url not in SITE:
        return FetchResponse(404, {"content-type": "text/html"}, b"", url)
    status, ctype, body = SITE[url]
    headers = {"content-type": ctype}
    if status == 301:
        headers["location"] = "http://127.0.0.1/admin"  # redirect into a private network
    return FetchResponse(status, headers, body.encode(), url)


def make_crawler():
    return SafeCrawler("test-agent", fetcher=fake_fetch, resolver=public_resolver)


def test_html_to_text_removes_scripts_and_nav():
    title, text, hrefs = html_to_text(SITE["https://acme.example/"][2])
    assert title == "Acme Home"
    assert "var x" not in text and "Menu Home About" not in text
    assert "Acme builds warehouse robots" in text
    assert "/services" in hrefs


def test_crawl_respects_limits_robots_domain_and_redirects():
    result = make_crawler().crawl("https://acme.example/", max_pages=10)
    urls = [p.url for p in result.pages]
    assert urls == ["https://acme.example/", "https://acme.example/services"]
    reasons = {s["url"]: s["reason"] for s in result.skipped}
    assert reasons["https://acme.example/private"] == "disallowed by robots.txt"
    assert "private" in reasons["https://acme.example/moved"]  # redirect to 127.0.0.1 blocked
    assert not any("other.example" in u for u in urls + list(reasons))
    assert not any(u.endswith(".pdf") for u in urls + list(reasons))


def test_crawl_max_pages():
    assert len(make_crawler().crawl("https://acme.example/", max_pages=1).pages) == 1


def test_website_ingestion_and_retrieval(make_rag, settings):
    rag = make_rag(crawler=make_crawler())
    out = rag.crawl_website("https://acme.example/", max_pages=5)
    assert out["pages_fetched"] == 2 and out["chunks_indexed"] >= 2
    run = rag.tracker.get_run(out["run_id"])
    assert {s["name"]: s["status"] for s in run["stages"]} == {
        "crawling": "completed", "preprocessing": "completed", "chunking": "completed",
        "embedding": "completed", "vector_storage": "completed",
    }
    chunking = next(s for s in run["stages"] if s["name"] == "chunking")["output"]
    assert chunking["config"]["chunk_size"] == settings.website_chunk_size == 650

    res = rag.answer("Which consulting services for factory automation projects are offered?")
    top = res["retrieval"]["candidates"][0]
    assert top["source_type"] == "website" and top["source"] == "https://acme.example/services"
    assert res["citations"][0]["source"] == "https://acme.example/services"

    # Re-crawl with unchanged content: nothing is re-embedded
    again = rag.crawl_website("https://acme.example/", max_pages=5)
    assert again["chunks_indexed"] == 0 and again["pages_unchanged"] == 2


def test_recrawl_replaces_changed_page(make_rag):
    rag = make_rag(crawler=make_crawler())
    rag.crawl_website("https://acme.example/", max_pages=5)
    before = rag.store.count()
    original = SITE["https://acme.example/services"]
    SITE["https://acme.example/services"] = (200, "text/html", "<p>New: robot maintenance contracts.</p>")
    try:
        out = rag.crawl_website("https://acme.example/", max_pages=5)
    finally:
        SITE["https://acme.example/services"] = original
    statuses = {p["url"]: p["status"] for p in out["pages"]}
    assert statuses["https://acme.example/services"] == "updated"
    assert rag.store.count() == before  # old chunks replaced, not duplicated
    recs = rag.store.get_records({"url": "https://acme.example/services"})["records"]
    assert all("maintenance" in r["text"] for r in recs)
