"""Which users hold an active TOTP factor, read from the identity package's factor store.

The identity package decides whether to challenge a sign-in for a TOTP code from
its `totp-factors` table alone (`MfaService.factors_for`), so that table is the only
truthful answer to "does this account have two-factor sign-in". A flag stored on
the users row can drift from it, which is how a user came to be shown as enrolled
while never being challenged.
"""

from collections.abc import Iterable
from uuid import UUID

from webbpulse.dynamodb import Repository
from webbpulse.identity import TOTP_FACTORS_TABLE

from app.common.core.config import settings
from app.common.db.dynamo import client as dynamo_client

USER_ID_ATTRIBUTE = "user_id"
ACTIVATED_AT_ATTRIBUTE = "activated_at"
READ_ONLY_HINT = "The users function holds only a read grant on totp-factors; the identity function owns its writes."


def factor_repository() -> Repository:
    """A read-only repository over this environment's `totp-factors` table.

    Built per call rather than at import, so the table prefix and endpoint are
    read from settings at the moment of use.

    Returns:
        The package repository bound to the identity factor table.
    """
    return Repository(
        TOTP_FACTORS_TABLE,
        prefix=settings.dynamodb_table_prefix,
        region_name=dynamo_client.resource_kwargs().get("region_name"),
        endpoint_url=settings.DYNAMODB_ENDPOINT_URL or None,
        read_only=True,
        read_only_hint=READ_ONLY_HINT,
    )


def active_totp_user_ids(user_ids: Iterable[UUID], repository: Repository | None = None) -> set[UUID]:
    """The subset of `user_ids` whose TOTP factor is active.

    A factor is active when it carries an `activated_at`, the same rule as the
    package's `TotpFactorRecord.is_active`: an enrolled but unconfirmed factor does
    not gate sign-in, so it does not count. Every id is read in one batched,
    strongly consistent call that projects away the sealed seed, so a list of
    users costs one round trip per hundred ids rather than one per user.

    Args:
        user_ids: The users to check. Duplicates are read once.
        repository: The factor table to read, or None for this environment's.

    Returns:
        The ids of the users whose factor is active.

    Raises:
        UnprocessedItems: When DynamoDB kept shedding part of the batch.
    """
    wanted = [str(user_id) for user_id in user_ids]
    if not wanted:
        return set()
    factors = (repository or factor_repository()).get_many(
        wanted,
        key_attribute=USER_ID_ATTRIBUTE,
        consistent=True,
        projection=f"{USER_ID_ATTRIBUTE}, {ACTIVATED_AT_ATTRIBUTE}",
    )
    return {UUID(user_id) for user_id, factor in factors.items() if factor.get(ACTIVATED_AT_ATTRIBUTE)}
