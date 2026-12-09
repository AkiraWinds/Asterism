from app.ingestion.canonical import canonical_url

SERVED = "https://medium.com/@someone/a-post-2fed163852e9?source=email-abc"


def test_canonical_url_reads_rel_canonical():
    html = '<html><head><link rel="canonical" href="https://medium.com/@someone/a-post-2fed163852e9"></head></html>'
    assert canonical_url(html, SERVED) == "https://medium.com/@someone/a-post-2fed163852e9"


def test_canonical_url_resolves_relative_href_and_drops_fragment():
    html = '<html><head><link rel="canonical" href="/@someone/a-post#top"></head></html>'
    assert canonical_url(html, SERVED) == "https://medium.com/@someone/a-post"


def test_canonical_url_accepts_rel_with_several_tokens():
    html = '<html><head><link rel="Canonical alternate" href="https://example.com/a"></head></html>'
    assert canonical_url(html, SERVED) == "https://example.com/a"


def test_canonical_url_falls_back_to_served_url():
    assert canonical_url("<html><head><title>x</title></head></html>", SERVED) == SERVED
    assert canonical_url('<html><head><link rel="canonical" href="javascript:x"></head></html>', SERVED) == SERVED
    assert canonical_url("", SERVED) == SERVED
