"""Per-user price-drop alert endpoints.

Hand-rolled router (NOT BaseEndpointRouter) because the surface is intentionally
narrower than CRUD: scoped to current_user, no admin or list-all paths.
"""

import logging
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from fastapi.responses import RedirectResponse, Response
from webbpulse.security import TokenError

from app.common.api.dependencies.auth import get_current_user
from app.common.api.dependencies.repositories import get_repositories
from app.common.api.utils.endpoint_decorators import standard_responses
from app.common.api.utils.response_patterns import ResponsePatterns
from app.common.core.config import settings
from app.common.db.dynamo.part_price_alerts import PartPriceAlert
from app.common.db.dynamo.users import User as DBUser
from app.domains.admin.schemas.part_price_alert import (
    PartPriceAlertCreate,
    PartPriceAlertRead,
    PartPriceAlertUpdate,
)
from app.domains.admin.services import part_price_alert_service
from app.domains.admin.services.price_alert_unsubscribe import (
    AlertUnsubscribeGrant,
    read_alert_unsubscribe_token,
)

logger = logging.getLogger(__name__)

router = APIRouter()


@router.post(
    "",
    response_model=PartPriceAlertRead,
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
    current_user: DBUser = Depends(get_current_user),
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
    response_model=list[PartPriceAlertRead],
    responses=standard_responses(
        success_description="Active price-drop alerts for the current user",
        unauthorized=True,
    ),
)
async def list_my_active_alerts(current_user: DBUser = Depends(get_current_user)) -> list[PartPriceAlertRead]:
    """List the current user's active alerts (active=True only)."""
    alerts = part_price_alert_service.list_active_alerts_for_user(current_user.id)
    return [PartPriceAlertRead.model_validate(a) for a in alerts]


def _unsubscribe_redirect_url(success: bool, message: str) -> str:
    """Build the redirect target for the unsubscribe-via-token flow.

    Uses ``settings.frontend_base_url``, the same per-environment SPA origin
    verify_email_confirm redirects to, so each environment sends users back to
    """
    base = f"{settings.frontend_base_url}/account/alerts"
    status_word = "success" if success else "error"
    return f"{base}?status={status_word}&message={message}"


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
    try:
        grant = read_alert_unsubscribe_token(token)
    except TokenError as e:
        logger.warning("price_alert_unsubscribe_token_refused: %s", type(e).__name__)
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


@router.get(
    "/unsubscribe",
    include_in_schema=True,
    responses={
        302: {"description": "Redirected to /account/alerts with a status flag"},
    },
)
async def unsubscribe_via_token(token: str = Query(...)) -> RedirectResponse:
    """Unsubscribe from the email footer link; the signed token is the only auth.

    Deactivates the alert the token names and redirects the browser to the alerts page
    with a success or error flag.

    Args:
        token: The signed unsubscribe token from the link.

    Returns:
        A 302 to `/account/alerts` carrying the outcome.
    """
    if _unsubscribe(token):
        return RedirectResponse(url=_unsubscribe_redirect_url(True, "Unsubscribed"), status_code=302)
    return RedirectResponse(url=_unsubscribe_redirect_url(False, "Invalid+or+expired+link"), status_code=302)


@router.post(
    "/unsubscribe",
    include_in_schema=True,
    status_code=status.HTTP_204_NO_CONTENT,
    responses={
        204: {"description": "The alert is unsubscribed"},
        400: {"description": "The link is invalid or expired, or names no alert"},
    },
)
async def unsubscribe_one_click(token: str = Query(...)) -> Response:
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


@router.patch(
    "/{alert_id}",
    response_model=PartPriceAlertRead,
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
    current_user: DBUser = Depends(get_current_user),
) -> PartPriceAlertRead:
    """Update threshold and/or active flag on the user's own alert.

    Returns 404 (not 403) for alerts owned by another user, to avoid leaking
    existence via endpoint behavior.
    """
    alert = part_price_alert_service.get_alert_for_owner(alert_id, current_user.id)
    if alert is None:
        ResponsePatterns.raise_not_found("Price alert", alert_id)
    assert alert is not None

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
    current_user: DBUser = Depends(get_current_user),
) -> None:
    """Soft-delete the user's own alert by setting active=False.

    Idempotent at the user-experience level: a second DELETE on the same id
    returns 404 because the row is no longer ownable-and-active. (T03 will
    """
    deactivated = part_price_alert_service.deactivate_alert(alert_id, current_user.id)
    if not deactivated:
        ResponsePatterns.raise_not_found("Price alert", alert_id)
    return None
