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


def test_only_existing_gaps_are_allowed_in_development() -> None:
    document = "**US-A-01. Existing.**\n**US-A-02. New.**"
    pending = {"US-A-01"}
    assert story_errors(document, ["US-A-02"], pending) == []
    assert story_errors(document, [], pending) == ["Missing test: US-A-02"]
    assert story_errors(document, ["US-A-01", "US-A-02"], pending) == [
        "Remove from baseline: US-A-01"
    ]
    assert story_errors(document, ["US-A-02"], pending, release=True) == [
        "Missing test: US-A-01"
    ]
