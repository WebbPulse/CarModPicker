"""The one projection of a stored user into the profile its owner and admins see.

`/users/me`, the admin list and the identity token responses all answer with this
shape, so it lives in the shared layer both of those domains may import.
"""

from collections.abc import Iterable

from app.common.api.schemas.auth import OAuthAccountRead
from app.common.api.schemas.user import UserRead
from app.common.api.services.totp_status import active_totp_user_ids
from app.common.db.dynamo.users import OAuthAccountRepository, User


def project_users(users: Iterable[User], oauth_accounts: OAuthAccountRepository) -> list[UserRead]:
    """Build UserReads for many users with one OAuth lookup and one factor batch read.

    `totp_enabled` comes from the identity package's factor store, never from the
    users row, so it is true exactly when sign-in will challenge for a TOTP code.

    Args:
        users: The stored users, in the order the reads are wanted.
        oauth_accounts: The repository holding the users' linked OAuth accounts.

    Returns:
        One read per user, in the same order.
    """
    user_list = list(users)
    user_ids = [user.id for user in user_list]
    accounts_by_user = oauth_accounts.list_by_users(user_ids)
    totp_active = active_totp_user_ids(user_ids)
    return [
        UserRead.model_validate(user).model_copy(
            update={
                "oauth_accounts": [
                    OAuthAccountRead.model_validate(account) for account in accounts_by_user.get(user.id, [])
                ],
                "totp_enabled": user.id in totp_active,
            }
        )
        for user in user_list
    ]
