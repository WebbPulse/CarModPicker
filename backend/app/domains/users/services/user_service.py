"""Read side service for user accounts."""

import logging
from collections.abc import Iterable
from uuid import UUID

from app.common.api.dependencies.repositories import Repositories, get_repositories
from app.common.api.schemas.auth import OAuthAccountRead
from app.common.api.schemas.user import UserRead
from app.common.core.logging import get_logger
from app.common.db.dynamo.users import User as DBUser
from app.domains.users.services.totp_status import active_totp_user_ids

logger = get_logger()


def user_read(user: DBUser, repos: Repositories | None = None) -> UserRead:
    """Build a UserRead with the user's linked OAuth accounts and live TOTP status.

    Args:
        user: The stored user.
        repos: The repository bundle, or None for the bound one.

    Returns:
        The user as returned to its owner or an admin.
    """
    return user_reads([user], repos)[0]


def user_reads(users: Iterable[DBUser], repos: Repositories | None = None) -> list[UserRead]:
    """Build UserReads for many users with one OAuth lookup and one factor batch read.

    `totp_enabled` comes from the identity package's factor store, never from the
    users row, so it is true exactly when sign-in will challenge for a TOTP code.

    Args:
        users: The stored users, in the order the reads are wanted.
        repos: The repository bundle, or None for the bound one.

    Returns:
        One read per user, in the same order.
    """
    repos = repos if repos is not None else get_repositories()
    user_list = list(users)
    user_ids = [user.id for user in user_list]
    accounts_by_user = repos.oauth_accounts.list_by_users(user_ids)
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


class UserService:
    """Lookup and counting operations over the user repository."""

    def __init__(self, repos: Repositories | None = None) -> None:
        """Bind the service to a repository bundle."""
        self.repos = repos if repos is not None else get_repositories()

    def get_by_id(self, user_id: UUID, logger: logging.Logger | None = None) -> DBUser | None:
        """Return the user with this id, or None."""
        log = logger if logger is not None else get_logger()
        user = self.repos.users.get(user_id)
        if user:
            log.info("Retrieved user by id: %s", user_id)
        else:
            log.info("No user found with id: %s", user_id)
        return user

    def get_by_username(self, username: str, logger: logging.Logger | None = None) -> DBUser | None:
        """Return the user with this username, or None."""
        log = logger if logger is not None else get_logger()
        user = self.repos.users.get_by_username(username)
        if user:
            log.info("Retrieved user by username: %s", username)
        else:
            log.info("No user found with username: %s", username)
        return user

    def get_by_email(self, email: str, logger: logging.Logger | None = None) -> DBUser | None:
        """Return the user with this email, or None."""
        log = logger if logger is not None else get_logger()
        user = self.repos.users.get_by_email(email)
        if user:
            log.info("Retrieved user by email: %s", email)
        else:
            log.info("No user found with email: %s", email)
        return user

    def get_all_users(
        self,
        search: str | None = None,
        logger: logging.Logger | None = None,
        *,
        include_email: bool = False,
    ) -> list[DBUser]:
        """Return every user, optionally filtered by username, or also by email when `include_email` is set."""
        log = logger if logger is not None else get_logger()
        users = self.repos.users.search(search, include_email=include_email) if search else self.repos.users.list_all()
        log.info("Retrieved %s users", len(users))
        return users

    def count_all(self, logger: logging.Logger | None = None) -> int:
        """Return the total number of users."""
        log = logger if logger is not None else get_logger()
        count = self.repos.users.count()
        log.info("Total user count: %s", count)
        return count
