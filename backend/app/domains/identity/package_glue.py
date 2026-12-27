"""Mounts the `webbpulse.identity` package router onto the identity domain.

The router carries the issuer's own path, so it is mounted with no prefix; a
prefix would double every path to `/api/auth/api/auth/...`.

The signing client follows the package's own `IDENTITY_SIGNER` switch rather than
being a `boto3.client("kms")` this module names, so a local stack signs in process
with no AWS credential at all. The package refuses the local signer in production
in two places, so the switch cannot put a seed derived key in front of real users.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:  # pragma: no cover
    from collections.abc import Mapping

    from fastapi import APIRouter
    from webbpulse.identity import IdentityFlows, IdentityStores

    from app.common.core.config import Settings
    from app.domains.identity.identity_hooks import CarModPickerIdentityHooks


def build_identity_settings(settings: Settings) -> Any:
    """`IdentitySettings` for this product, read straight from the environment.

    Every field arrives through an `IDENTITY_*` variable Terraform sets, so this
    is a bare constructor call. Raises `ValidationError` on a bad environment.
    """
    from webbpulse.identity import IdentitySettings  # noqa: PLC0415

    del settings
    return IdentitySettings()  # pyright: ignore[reportCallIssue]


def build_router(settings: Settings) -> APIRouter:
    """The identity router, mounted by the caller with no prefix of its own.

    Which route groups mount depends on what is supplied: credentials mount the
    flow routes, an email sender and token store the email routes, and so on.

    The package declares the statuses every mounted route answers, so the document
    this router publishes needs no amendment here. The KMS and SES clients are built on
    first use, so building the router creates no boto3 client.
    """
    from webbpulse.identity import build_dynamo_router  # noqa: PLC0415
    from webbpulse.identity.email import build_email_sender  # noqa: PLC0415

    from app.domains.identity.lazy_clients import lazy_sesv2_client, lazy_signing_client  # noqa: PLC0415
    from app.domains.identity.undeliverable_mail import skip_ephemeral_recipients  # noqa: PLC0415

    prefix = settings.dynamodb_table_prefix
    endpoint_url = settings.DYNAMODB_ENDPOINT_URL or None
    identity_settings = build_identity_settings(settings)

    stores = build_identity_stores(settings)

    return build_dynamo_router(
        identity_settings,
        build_identity_hooks(stores),
        prefix=prefix,
        endpoint_url=endpoint_url,
        service="carmodpicker-identity",
        version=IDENTITY_ROUTER_VERSION,
        stores=stores,
        kms_client=lazy_signing_client(identity_settings),
        email_sender=skip_ephemeral_recipients(build_email_sender(identity_settings, client=lazy_sesv2_client())),
        oauth_client_secrets=build_oauth_client_secrets(settings),
    )


def build_identity_stores(settings: Settings) -> IdentityStores:
    """The package's identity stores over this deployment's tables.

    Args:
        settings: The application settings naming the table prefix and endpoint.

    Returns:
        Every identity store `build_router` and `build_identity_flows` read.
    """
    from webbpulse.identity import dynamo_stores  # noqa: PLC0415

    return dynamo_stores(settings.dynamodb_table_prefix, endpoint_url=settings.DYNAMODB_ENDPOINT_URL or None)


def build_identity_hooks(stores: IdentityStores) -> CarModPickerIdentityHooks:
    """This product's identity hooks, bound to the package stores they share.

    Args:
        stores: The stores the hooks read passkeys and OAuth links from.

    Returns:
        The hooks the router and the purge flows run.
    """
    from app.domains.identity.identity_hooks import CarModPickerIdentityHooks  # noqa: PLC0415

    return CarModPickerIdentityHooks(package_passkeys=stores.passkeys, package_oauth_links=stores.oauth_links)


def build_identity_flows(settings: Settings) -> IdentityFlows:
    """The identity flows the router runs, built without the router.

    For the worker's purge of deleted users, which needs the flows' `purge_user` and
    nothing that serves HTTP. The stores, hooks, signing client and OAuth client secrets
    are the ones `build_router` hands the package, so a purge here deletes and revokes
    exactly what the identity function's would. No email sender or login attempt store
    is built, since the purge uses neither.

    Args:
        settings: The application settings.

    Returns:
        The flows, ready to purge.

    Raises:
        pydantic.ValidationError: When the `IDENTITY_*` environment is incomplete.
    """
    from webbpulse.identity import IdentityFlows, TokenService, signing_client  # noqa: PLC0415

    identity_settings = build_identity_settings(settings)
    stores = build_identity_stores(settings)
    kms_client = signing_client(identity_settings)
    return IdentityFlows(
        identity_settings,
        build_identity_hooks(stores),
        stores,
        TokenService(identity_settings, kms_client),
        kms_client=kms_client,
        oauth_client_secrets=build_oauth_client_secrets(settings),
    )


OAUTH_SECRET_KEYS = {
    "google": "OAUTH_GOOGLE_CLIENT_SECRET",
    "github": "OAUTH_GITHUB_CLIENT_SECRET",
}


def build_oauth_client_secrets(settings: Settings) -> Mapping[str, str]:
    """The OAuth client secrets from the single app secret, possibly empty.

    An empty result is correct: with no client id the package declares no OAuth
    route. The environment is consulted ahead of the secret, as elsewhere. Since
    row 13 this is the only reason the identity function holds a Secrets Manager
    grant, so `terraform/lambda_domains.tf` keeps `secrets = true` on it even
    though the domain's `requires_secrets` is empty.

    When the app secret is needed the result is a `LazySecrets`, so building the
    router reads nothing and the first OAuth request pays for the one read.

    Args:
        settings: The application settings naming the app secret.

    Returns:
        The client secrets by provider, read from the app secret on first access.
    """
    import os  # noqa: PLC0415

    from webbpulse.security import LazySecrets  # noqa: PLC0415

    arn = os.environ.get("APP_SECRETS_ARN", "") or settings.APP_SECRETS_ARN

    from_env = {provider: os.environ[key] for provider, key in OAUTH_SECRET_KEYS.items() if os.environ.get(key)}
    if len(from_env) == len(OAUTH_SECRET_KEYS) or not arn:
        return from_env

    def load() -> dict[str, str]:
        """Pick the client secrets out of the app secret, the environment first.

        Returns:
            The client secrets by provider, omitting any with no value.
        """
        from webbpulse.security import app_secrets  # noqa: PLC0415

        loaded = app_secrets(arn)
        return {
            provider: from_env.get(provider) or loaded[key]
            for provider, key in OAUTH_SECRET_KEYS.items()
            if from_env.get(provider) or loaded.get(key)
        }

    return LazySecrets(load)


IDENTITY_ROUTER_VERSION = "1.0.0"
