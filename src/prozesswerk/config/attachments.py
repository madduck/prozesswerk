"""Attachment limits and the scanner choice (ADR-0081)."""

import re
from datetime import timedelta
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, PositiveInt, field_validator

_HOST_PORT = re.compile(r"[^\s:/]+:[0-9]{1,5}")


class ClamdScanner(BaseModel):
    """Reach a clamd daemon by host and port, or by an absolute socket path."""

    clamd: str
    timeout: timedelta = Field(default=timedelta(seconds=30), gt=timedelta(0))

    @field_validator("clamd")
    @classmethod
    def check_address(cls, address: str) -> str:
        """Accept only addresses the scanner can connect to."""
        if address.startswith("/"):
            return address
        port = address.rpartition(":")[2]
        if not (_HOST_PORT.fullmatch(address) and 0 < int(port) < 65536):
            raise ValueError("invalid_clamd_address")
        return address


class AttachmentConfig(BaseModel):
    """Require an explicit scanner choice; there is no default."""

    store_root: Path
    scanner: ClamdScanner | Literal["none"]
    max_file_bytes: PositiveInt = 25 * 1024 * 1024
