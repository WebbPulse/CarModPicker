"""Per-user price-drop alert endpoints.

Hand-rolled router (NOT BaseEndpointRouter) because the surface is intentionally
narrower than CRUD: scoped to current_user, no admin or list-all paths.
"""

import logging
from typing import Annotated, Final
from urllib.parse import quote
from uuid import UUID

from fastapi import APIRouter, Query, status
from fastapi.responses import RedirectResponse, Response
from webbpulse.security import TokenError

from app.common.api.dependencies.auth import CurrentUser
from app.common.api.dependencies.repositories import get_repositories
from app.common.api.utils.endpoint_decorators import standard_responses
from app.common.api.utils.response_patterns import ResponsePatterns
from app.common.core.config import settings
from app.common.db.dynamo.part_price_alerts import PartPriceAlert
from app.domains.admin.schemas.part_price_alert import (
    PartPriceAlertCreate,
    PartPriceAlertRead,
    PartPriceAlertUnsubscribe,
    PartPriceAlertUnsubscribePreview,
    PartPriceAlertUpdate,
)
from app.domains.admin.services import part_price_alert_service
from app.domains.admin.services.price_alert_unsubscribe import (
    AlertUnsubscribeGrant,
    read_alert_unsubscribe_token,
)

logger = logging.getLogger(__name__)

router = APIRouter()

UNSUBSCRIBE_REFUSED: Final = "Invalid or expired link"
"""What every refused unsubscribe answers, whatever the reason."""


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    responses=standard_responses(
        success_description="Alert subscription created (or updated if one already existed)",
        unauthorized=True,
        not_found=True,
        validation_error=True,
    ),
)
async def subscribe_to_part_price_alert(
    payload: PartPriceAlertCreate,
    current_user: CurrentUser,
) -> PartPriceAlertRead:
    """Subscribe the current user to a price-drop alert on a part.

    Idempotent on (user_id, part_id) — re-subscribing updates the threshold and
    reactivates a previously-soft-deleted alert instead of creating a duplicate.
    """
    part = get_repositories().parts.get(str(payload.part_id))
    if part is None:
        ResponsePatterns.raise_not_found("Part", payload.part_id)

    alert = part_price_alert_service.create_or_update_alert(
        user_id=current_user.id,
        part_id=payload.part_id,
        threshold_cents=payload.threshold_cents,
    )
    logger.info(
        "part_price_alert_subscribed: alert_id=%s user_id=%s part_id=%s threshold_cents=%d",
        alert.id,
        current_user.id,
        alert.part_id,
        alert.threshold_cents,
    )
    return PartPriceAlertRead.model_validate(alert)


@router.get(
    "/me",
    responses=standard_responses(
        success_description="Active price-drop alerts for the current user",
        unauthorized=True,
    ),
)
async def list_my_active_alerts(current_user: CurrentUser) -> list[PartPriceAlertRead]:
    """List the current user's active alerts (active=True only)."""
    alerts = part_price_alert_service.list_active_alerts_for_user(current_user.id)
    return [PartPriceAlertRead.model_validate(a) for a in alerts]


def _unsubscribe_confirm_url(token: str) -> str:
    """Build the frontend page that asks a reader to confirm an unsubscribe.

    The token travels in the fragment, which browsers send neither to the frontend's host
    nor in a `Referer` header.

    Args:
        token: The token from the emailed link, carried through unread.

    Returns:
        The absolute confirm page URL on this environment's frontend.
    """
    return f"{settings.frontend_base_url}/alerts/unsubscribe#token={quote(token, safe='')}"


def _read_grant(token: str) -> AlertUnsubscribeGrant | None:
    """Verify an unsubscribe token, logging only the kind of a refusal.

    Args:
        token: The token from the link.

    Returns:
        What the token grants, or None when it is invalid or expired.
    """
    try:
        return read_alert_unsubscribe_token(token)
    except TokenError as e:
        logger.warning("price_alert_unsubscribe_token_refused: %s", type(e).__name__)
        return None


def _unsubscribe(token: str) -> bool:
    """Deactivate the alert an unsubscribe token names, answering whether it did.

    Reads the shared `webbpulse:unsubscribe` token, falling back to the pre-library token
    for links mailed before it. A shared token deactivates the alert only when its subject
    owns it; an alert owned by someone else is refused exactly as a missing one is, so the
    answer never reveals that the alert exists. A legacy token carries no owner and
    deactivates the alert it names.

    Args:
        token: The token from the link.

    Returns:
        True when the token verified and named an existing alert its subject owns, now inactive.
    """
    grant = _read_grant(token)
    if grant is None:
        return False

    alert = _deactivate_granted(grant)
    if alert is None:
        logger.warning("price_alert_unsubscribe_alert_missing_or_not_owned: alert_id=%s", grant.alert_id)
        return False

    logger.info(
        "price_alert_unsubscribe_success: alert_id=%s user_id=%s",
        alert.id,
        alert.user_id,
    )
    return True


def _deactivate_granted(grant: AlertUnsubscribeGrant) -> PartPriceAlert | None:
    """Deactivate the alert a verified token grants, when its owner matches the token's.

    Args:
        grant: What the verified token allows.

    Returns:
        The now inactive alert, or None when it is missing or belongs to someone other than
        the token's subject.
    """
    if grant.owner_id is None:
        return part_price_alert_service.deactivate_by_id(grant.alert_id)
    alert = part_price_alert_service.get_alert_for_owner(grant.alert_id, grant.owner_id)
    if alert is None:
        return None
    return part_price_alert_service.update_alert(alert, active=False)


def _granted_alert(grant: AlertUnsubscribeGrant) -> PartPriceAlert | None:
    """Read the alert a verified token grants, without changing it.

    Args:
        grant: What the verified token allows.

    Returns:
        The alert, or None when it is missing or belongs to someone other than the token's
        subject.
    """
    if grant.owner_id is None:
        return get_repositories().part_price_alerts.get(grant.alert_id)
    return part_price_alert_service.get_alert_for_owner(grant.alert_id, grant.owner_id)


@router.get(
    "/unsubscribe",
    include_in_schema=True,
    status_code=status.HTTP_302_FOUND,
    response_class=RedirectResponse,
    responses={
        302: {"description": "Redirected to the /alerts/unsubscribe confirm page; nothing is changed"},
    },
)
async def unsubscribe_via_token(token: Annotated[str, Query()]) -> RedirectResponse:
    """Send the email footer link to the confirm page, changing nothing.

    Mail link scanners open every link in a message, so this never reads or deactivates the
    alert. The page's button posts the token to `/unsubscribe/confirm`.

    Args:
        token: The signed unsubscribe token from the link, passed on unread.

    Returns:
        A 302 to the frontend confirm page carrying the token.
    """
    return RedirectResponse(url=_unsubscribe_confirm_url(token), status_code=status.HTTP_302_FOUND)


@router.post(
    "/unsubscribe",
    include_in_schema=True,
    status_code=status.HTTP_204_NO_CONTENT,
    responses={
        204: {"description": "The alert is unsubscribed"},
        400: {"description": "The link is invalid or expired, or names no alert"},
    },
)
async def unsubscribe_one_click(token: Annotated[str, Query()]) -> Response:
    """RFC 8058 one-click unsubscribe, POSTed by a mail client from `List-Unsubscribe`.

    The client sends `List-Unsubscribe=One-Click` as its body, which carries nothing the
    token does not, so only the token is read.

    Args:
        token: The signed unsubscribe token from the header's URL.

    Returns:
        204 when the alert was deactivated, 400 otherwise.
    """
    if _unsubscribe(token):
        return Response(status_code=status.HTTP_204_NO_CONTENT)
    return Response(status_code=status.HTTP_400_BAD_REQUEST)


@router.post(
    "/unsubscribe/preview",
    responses={
        400: {"description": "The link is invalid or expired, or names no alert"},
    },
)
async def preview_unsubscribe(payload: PartPriceAlertUnsubscribe) -> PartPriceAlertUnsubscribePreview:
    """Name the part whose alert an unsubscribe token turns off, changing nothing.

    Args:
        payload: The signed unsubscribe token, in the body so it stays out of access logs.

    Returns:
        The watched part's name, or a null name when the part is gone.
    """
    grant = _read_grant(payload.token.get_secret_value())
    alert = None if grant is None else _granted_alert(grant)
    if alert is None:
        ResponsePatterns.raise_bad_request(UNSUBSCRIBE_REFUSED)
    part = get_repositories().parts.get(str(alert.part_id))
    return PartPriceAlertUnsubscribePreview(part_name=None if part is None else part.name)


@router.post(
    "/unsubscribe/confirm",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={
        204: {"description": "The alert is unsubscribed"},
        400: {"description": "The link is invalid or expired, or names no alert"},
    },
)
async def confirm_unsubscribe(payload: PartPriceAlertUnsubscribe) -> None:
    """Unsubscribe after the reader pressed the confirm page's button.

    Args:
        payload: The signed unsubscribe token, in the body so it stays out of access logs.
    """
    if not _unsubscribe(payload.token.get_secret_value()):
        ResponsePatterns.raise_bad_request(UNSUBSCRIBE_REFUSED)


@router.patch(
    "/{alert_id}",
    responses=standard_responses(
        success_description="Alert updated",
        unauthorized=True,
        not_found=True,
        validation_error=True,
    ),
)
async def update_my_alert(
    alert_id: UUID,
    payload: PartPriceAlertUpdate,
    current_user: CurrentUser,
) -> PartPriceAlertRead:
    """Update threshold and/or active flag on the user's own alert.

    Returns 404 (not 403) for alerts owned by another user, to avoid leaking
    existence via endpoint behavior.
    """
    alert = part_price_alert_service.get_alert_for_owner(alert_id, current_user.id)
    if alert is None:
        ResponsePatterns.raise_not_found("Price alert", alert_id)

    alert = part_price_alert_service.update_alert(alert, threshold_cents=payload.threshold_cents, active=payload.active)
    return PartPriceAlertRead.model_validate(alert)


@router.delete(
    "/{alert_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    responses=standard_responses(
        success_description="Alert deactivated",
        unauthorized=True,
        not_found=True,
    ),
)
async def delete_my_alert(
    alert_id: UUID,
    current_user: CurrentUser,
) -> None:
    """Soft-delete the user's own alert by setting active=False.

    Idempotent at the user-experience level: a second DELETE on the same id
    returns 404 because the row is no longer ownable-and-active. (T03 will
    """
    deactivated = part_price_alert_service.deactivate_alert(alert_id, current_user.id)
    if not deactivated:
        ResponsePatterns.raise_not_found("Price alert", alert_id)
