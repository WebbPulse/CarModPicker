"""This environment's `TableResolver`: the shared DynamoDB resource and prefixed table lookup."""

from typing import TYPE_CHECKING, TypedDict

from webbpulse.dynamodb import TableResolver, TableSpec, reset_resource_cache

from app.common.core.config import settings
from app.common.db.dynamo.tables import USERS

if TYPE_CHECKING:
    from mypy_boto3_dynamodb.client import DynamoDBClient
    from mypy_boto3_dynamodb.service_resource import DynamoDBServiceResource, Table


class ResourceKwargs(TypedDict, total=False):
    """The region and endpoint overrides a boto3 DynamoDB resource takes, each only when set."""

    region_name: str
    endpoint_url: str


def _region_name() -> str | None:
    """The configured region, or None when unset or "auto" so boto3 resolves it.

    Returns:
        The region name, or `None`.
    """
    region = settings.AWS_REGION
    if not region or region == "auto":
        return None
    return region


def resource_kwargs() -> ResourceKwargs:
    """Region and endpoint overrides for a boto3 resource, omitting unset ones.

    Returns:
        The overrides this environment sets.
    """
    kwargs: ResourceKwargs = {}
    region = _region_name()
    if region:
        kwargs["region_name"] = region
    if settings.DYNAMODB_ENDPOINT_URL:
        kwargs["endpoint_url"] = settings.DYNAMODB_ENDPOINT_URL
    return kwargs


def resolver() -> TableResolver:
    """A resolver for the current settings; its resource is the package's shared cached one.

    Returns:
        The resolver for this environment's prefix, region and endpoint.
    """
    kwargs = resource_kwargs()
    return TableResolver(
        settings.dynamodb_table_prefix,
        region_name=kwargs.get("region_name"),
        endpoint_url=kwargs.get("endpoint_url"),
    )


def get_resource() -> "DynamoDBServiceResource":
    """The process-wide DynamoDB resource for this environment.

    Returns:
        The cached service resource.
    """
    return resolver().resource


def get_client() -> "DynamoDBClient":
    """The low-level DynamoDB client behind the shared resource.

    Returns:
        The client.
    """
    return resolver().client


def reset_clients() -> None:
    """Drop the package's memoised resource so the next call rebuilds it."""
    reset_resource_cache()


def table_name(spec: TableSpec) -> str:
    """The deployed table name for `spec`, prefixed for this environment.

    Args:
        spec: The table.

    Returns:
        The physical table name.
    """
    return resolver().name(spec)


def get_table(spec: TableSpec) -> "Table":
    """The boto3 Table for `spec` in this environment.

    Args:
        spec: The table.

    Returns:
        The `Table`, which makes no request until it is used.
    """
    return resolver().table(spec)


def check_db_ready() -> bool:
    """Whether DynamoDB is reachable and the users table exists, for /ready.

    Returns:
        True when `DescribeTable` on the users table succeeds.
    """
    return resolver().check_ready(USERS)
