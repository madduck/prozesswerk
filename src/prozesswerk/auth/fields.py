"""Text accepted from clients and identity providers for persistent records."""

from typing import Annotated

from pydantic import AfterValidator


def _stored_text(value: str) -> str:
    # JSON escape sequences can produce unpaired surrogates in Python strings.
    if b"\x00" in value.encode("utf-8"):
        raise ValueError("nul_in_text")
    return value


StoredText = Annotated[str, AfterValidator(_stored_text)]
