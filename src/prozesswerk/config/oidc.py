"""Identity provider settings."""

from pydantic import BaseModel


class OIDCConfig(BaseModel):
    """Select the membership claim and opt in to provider-created groups."""

    groups_claim: str = "groups"
    autocreate_groups: bool = False
