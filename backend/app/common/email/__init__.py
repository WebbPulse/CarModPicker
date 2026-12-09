"""Outbound product email: the CarModPicker brand, the capped sender and delivery.

Rendering and sending are `webbpulse.identity.email`, the same package that sends the
identity emails, so nothing about SES or HTML escaping is restated here. What lives
here is what the package cannot decide for a product: its brand, its send caps, and
that a refused send answers `False` rather than failing the caller.
"""

from app.common.email.delivery import (
    CONFIGURATION_SET,
    EMAIL_CAP_POLICY,
    build_email_sender,
    deliver,
    email_brand,
    email_sender,
    render,
    reset_email_sender,
)

__all__ = [
    "CONFIGURATION_SET",
    "EMAIL_CAP_POLICY",
    "build_email_sender",
    "deliver",
    "email_brand",
    "email_sender",
    "render",
    "reset_email_sender",
]
