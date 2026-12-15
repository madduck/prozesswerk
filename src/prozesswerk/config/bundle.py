"""Deployment limits for untrusted definition uploads (ADR-0048)."""

from pydantic import BaseModel, PositiveInt


class BundleConfig(BaseModel):
    """Apply the bundle limit to both the upload and all expanded files."""

    max_bundle_bytes: PositiveInt = 5 * 1024 * 1024
    max_asset_bytes: PositiveInt = 1024 * 1024
    max_template_bytes: PositiveInt = 64 * 1024
