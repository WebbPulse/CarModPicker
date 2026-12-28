"""Reports whether the loaded `SECRET_KEY` is a public test value or too short.

Every record carries a fixed event name and one boolean. The key, its length and anything
derived from it never reach the log.
"""

import hmac
import logging
from typing import Final

logger = logging.getLogger(__name__)

PUBLIC_VALUE_EVENT: Final = "secret_key_public_ci_value"
"""The event answering whether the key equals a value this public repository defines."""

SHORT_EVENT: Final = "secret_key_under_32_bytes"
"""The event answering whether the key is shorter than `MIN_SIGNING_KEY_BYTES`."""

MIN_SIGNING_KEY_BYTES: Final = 32

PUBLIC_SIGNING_KEYS: Final[frozenset[str]] = frozenset(
    {
        "test-secret-key-for-ci",
        "e2e-local-stack-secret-key",
        "e2e-openapi-build-only",
        "local-development-signing-key-not-a-real-one",
        "migration",
        "test-secret-key-not-a-real-one",
        "test-signing-key-not-a-real-one",
        "unused-here",
        "unchanged",
        "first",
        "second",
        "from-alias",
        "from-dotenv",
        "from-env",
        "from-field",
        "from-secret",
        "x",
    }
)
"""Every `SECRET_KEY` the CI workflows, e2e suite, scripts and tests define, all public test values."""


def is_public_signing_key(key: str) -> bool:
    """Whether the key equals a public test value, compared in constant time.

    Args:
        key: The resolved signing key.

    Returns:
        `True` when the key is one of `PUBLIC_SIGNING_KEYS`.
    """
    encoded = key.encode("utf-8", "surrogatepass")
    matches = [hmac.compare_digest(encoded, public.encode()) for public in PUBLIC_SIGNING_KEYS]
    return any(matches)


def report_signing_key(key: str) -> None:
    """Log the two yes/no answers about the signing key, and nothing else about it.

    Args:
        key: The resolved signing key.
    """
    is_short = len(key.encode("utf-8", "surrogatepass")) < MIN_SIGNING_KEY_BYTES
    logger.info(PUBLIC_VALUE_EVENT, extra={"event": PUBLIC_VALUE_EVENT, "answer": is_public_signing_key(key)})
    logger.info(SHORT_EVENT, extra={"event": SHORT_EVENT, "answer": is_short})
