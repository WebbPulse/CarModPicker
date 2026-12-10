"""Outbound product email: the CarModPicker brand and the capped sender.

Rendering, composing the sender and sending are `webbpulse.identity.email`, the same
package that sends the identity emails, so nothing about SES, the cap, HTML escaping or a
send that never raises is restated here. What lives here is what the package cannot decide
for a product: its brand, its from address and its send caps.
"""

from app.common.email.delivery import (
    CONFIGURATION_SET,
    EMAIL_CAP_POLICY,
    ProductEmailSettings,
    email_brand,
    email_sender,
    render,
    reset_email_sender,
    sender_settings,
)

__all__ = [
    "CONFIGURATION_SET",
    "EMAIL_CAP_POLICY",
    "ProductEmailSettings",
    "email_brand",
    "email_sender",
    "render",
    "reset_email_sender",
    "sender_settings",
]
