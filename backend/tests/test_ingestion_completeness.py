from app.ingestion.completeness import is_paywall_preview

# The two signals as Medium's member-only pages carry them: the paywall flag in
# its schema.org JSON-LD, the article length in its embedded page data.
MEDIUM_PAGE = (
    '<html><head><script type="application/ld+json">{"@type":"SocialMediaPosting",'
    '"isAccessibleForFree":false,"hasPart":{"@type":"WebPageElement","isAccessibleForFree":false,'
    '"cssSelector":".meteredContent"}}</script></head><body><script>window.__APOLLO_STATE__ = '
    '{"Post:2fed163852e9":{"detectedLanguage":"en","wordCount":2953}}</script></body></html>'
)


def _words(n: int) -> str:
    return " ".join(["word"] * n)


def test_paywalled_page_that_extracted_to_a_fraction_of_its_length_is_a_preview():
    assert is_paywall_preview(MEDIUM_PAGE, _words(176))


def test_paywalled_page_captured_in_full_is_not_a_preview():
    # A subscriber's capture carries the same paywall flag: the flag alone must not decide.
    assert not is_paywall_preview(MEDIUM_PAGE, _words(2900))


def test_free_page_is_never_a_preview_however_short():
    assert not is_paywall_preview(MEDIUM_PAGE.replace(":false", ":true"), _words(10))


def test_paywalled_page_without_a_stated_length_is_not_flagged():
    page = MEDIUM_PAGE.replace('"wordCount":2953', "")
    assert not is_paywall_preview(page, _words(10))


def test_page_stating_several_lengths_is_not_flagged():
    # e.g. recommended articles' counts beside the article's own: which is which is unknown.
    page = MEDIUM_PAGE.replace('"wordCount":2953', '"wordCount":2953},"Post:b":{"wordCount":40')
    assert not is_paywall_preview(page, _words(10))


def test_flag_escaped_inside_embedded_json_still_counts():
    page = MEDIUM_PAGE.replace('"isAccessibleForFree":false', 'x').replace(
        '"wordCount":2953', '"wordCount":2953,"ld":"{\\"isAccessibleForFree\\":false}"'
    )
    assert is_paywall_preview(page, _words(176))
