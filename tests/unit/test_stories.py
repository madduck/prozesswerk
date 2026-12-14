from scripts.check_stories import story_errors


def test_traceability() -> None:
    document = """**US-A-01. Active.** See US-A-02.
**US-A-02. Missing.**
**US-A-03. Withdrawn.**"""
    assert story_errors(document, ["US-A-01", "US-A-04"]) == [
        "Missing test: US-A-02",
        "Unknown story: US-A-04",
    ]
    assert story_errors(document, ["US-A-01", "US-A-02"]) == []
