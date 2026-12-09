"""The declarative shape of every DynamoDB table: keys, indexes, TTL and derived attributes.

Keys, indexes and TTL live on the shared `webbpulse.dynamodb.TableSpec`; `CarTableSpec` adds
the attributes this product's writes derive from model fields.
"""

from dataclasses import dataclass
from typing import Literal, TypedDict

from webbpulse.dynamodb import IndexSpec, KeyAttribute, TableSpec


@dataclass(frozen=True, slots=True)
class CarTableSpec(TableSpec):
    """A shared table spec plus the attributes CarModPicker writes derive from fields.

    Attributes:
        lowercase_mirrors: `(source, target)` pairs; `target` holds `source` lowercased.
        composite_keys: `(target, sources)` pairs; `target` joins every `sources` value.
        coalesced_keys: `(target, sources)` pairs; `target` takes the first present `sources` value.
        constant_attributes: `(target, value)` pairs written on every item.
        sparse_constants: `(target, value, absent_source)` triples; `target` is written only
            while `absent_source` is absent.
    """

    lowercase_mirrors: tuple[tuple[str, str], ...] = ()
    composite_keys: tuple[tuple[str, tuple[str, ...]], ...] = ()
    coalesced_keys: tuple[tuple[str, tuple[str, ...]], ...] = ()
    constant_attributes: tuple[tuple[str, str], ...] = ()
    sparse_constants: tuple[tuple[str, str, str], ...] = ()

    @property
    def is_composite(self) -> bool:
        """True when the table has a sort key as well as a partition key."""
        return self.sort_key is not None


def _s(name: str) -> KeyAttribute:
    """A string key attribute.

    Args:
        name: The attribute name.

    Returns:
        The attribute, typed `S`.
    """
    return KeyAttribute(name, "S")


def _n(name: str) -> KeyAttribute:
    """A numeric key attribute.

    Args:
        name: The attribute name.

    Returns:
        The attribute, typed `N`.
    """
    return KeyAttribute(name, "N")


def gsi(
    hash_key: str, range_key: str | None = None, *, name: str | None = None, numeric_range: bool = False
) -> IndexSpec:
    """A global secondary index with string keys, naming itself after its keys when unnamed.

    Args:
        hash_key: The index partition key.
        range_key: The index sort key, or `None` for a hash-only index.
        name: The index name, or `None` for `<hash>-<range>-index` or `<hash>-index`.
        numeric_range: Type the sort key `N` instead of `S`.

    Returns:
        The index, projecting every attribute.
    """
    index_name = name or (f"{hash_key}-{range_key}-index" if range_key else f"{hash_key}-index")
    range_attribute = None
    if range_key is not None:
        range_attribute = _n(range_key) if numeric_range else _s(range_key)
    return IndexSpec(name=index_name, hash_key=_s(hash_key), range_key=range_attribute)


USERS = CarTableSpec(
    logical_name="users",
    gsis=(gsi("username_lower"), gsi("email_lower"), gsi("stripe_customer_id")),
    lowercase_mirrors=(("username", "username_lower"), ("email", "email_lower")),
)

OAUTH_ACCOUNTS = CarTableSpec(
    logical_name="oauth_accounts",
    gsis=(gsi("provider_account_key"), gsi("user_id", "provider")),
    composite_keys=(("provider_account_key", ("provider", "provider_account_id")),),
)

WEBAUTHN_CREDENTIALS = CarTableSpec(
    logical_name="webauthn_credentials",
    gsis=(gsi("credential_id"), gsi("user_id", "created_at")),
)

CAR_MAKES = CarTableSpec(
    logical_name="car_makes",
    gsis=(gsi("name_lower"),),
    lowercase_mirrors=(("name", "name_lower"),),
)

CAR_MODELS = CarTableSpec(
    logical_name="car_models",
    gsis=(gsi("car_make_id", "slug"), gsi("car_make_id", "name_lower")),
    lowercase_mirrors=(("name", "name_lower"),),
)

CAR_GENERATIONS = CarTableSpec(
    logical_name="car_generations",
    gsis=(gsi("car_model_id", "slug"),),
)

CATEGORIES = CarTableSpec(
    logical_name="categories",
    gsis=(gsi("name_lower"),),
    lowercase_mirrors=(("name", "name_lower"),),
)

RETAILERS = CarTableSpec(
    logical_name="retailers",
    gsis=(gsi("name_lower"), gsi("domain")),
    lowercase_mirrors=(("name", "name_lower"),),
)

PART_MANUFACTURERS = CarTableSpec(
    logical_name="part_manufacturers",
    gsis=(gsi("name_lower"),),
    lowercase_mirrors=(("name", "name_lower"),),
)

PART_CANONICAL_LISTING_ATTRIBUTE = "canonical_listing"
PART_CANONICAL_LISTING_PARTITION = "part"

PARTS = CarTableSpec(
    logical_name="parts",
    gsis=(
        gsi("category_id", "created_at"),
        gsi("part_manufacturer_id", "part_number_normalized"),
        gsi("part_manufacturer_id", "created_at"),
        gsi("user_id", "created_at"),
        gsi("canonical_id"),
        gsi("gtin"),
        gsi(PART_CANONICAL_LISTING_ATTRIBUTE, "created_at"),
    ),
    coalesced_keys=(("canonical_id", ("canonical_part_id", "id")),),
    sparse_constants=((PART_CANONICAL_LISTING_ATTRIBUTE, PART_CANONICAL_LISTING_PARTITION, "canonical_part_id"),),
)

PART_CARS = CarTableSpec(
    logical_name="part_cars",
    partition_key=_s("part_id"),
    sort_key=_s("car_id"),
    gsis=(gsi("car_id", "part_id"),),
)

PART_LISTINGS = CarTableSpec(
    logical_name="part_listings",
    gsis=(gsi("part_id", "retailer_id"), gsi("product_url"), gsi("retailer_id", "updated_at")),
)

PART_PRICE_HISTORY = CarTableSpec(
    logical_name="part_price_history",
    gsis=(gsi("part_listing_id", "observed_at"),),
)

PART_PRICE_ALERTS = CarTableSpec(
    logical_name="part_price_alerts",
    gsis=(gsi("user_id", "part_id"), gsi("part_id")),
)

BUILD_LIST_LISTING_ATTRIBUTE = "listing"
BUILD_LIST_LISTING_PARTITION = "build_list"

BUILD_LISTS = CarTableSpec(
    logical_name="build_lists",
    gsis=(
        gsi("user_id", "created_at"),
        gsi("car_id", "created_at"),
        gsi(BUILD_LIST_LISTING_ATTRIBUTE, "created_at"),
    ),
    constant_attributes=((BUILD_LIST_LISTING_ATTRIBUTE, BUILD_LIST_LISTING_PARTITION),),
)

BUILD_LIST_PARTS = CarTableSpec(
    logical_name="build_list_parts",
    gsis=(gsi("build_list_id", "added_at"), gsi("part_id")),
)

BUILD_LIST_PHASES = CarTableSpec(
    logical_name="build_list_phases",
    gsis=(gsi("build_list_id", "sort_order", numeric_range=True),),
)

BUILD_LIST_LABOR_ESTIMATES = CarTableSpec(
    logical_name="build_list_labor_estimates",
    gsis=(gsi("build_list_id", "sort_order", numeric_range=True),),
)

BUILD_LOGS = CarTableSpec(
    logical_name="build_logs",
    gsis=(gsi("build_list_id"),),
)

BUILD_LOG_POSTS = CarTableSpec(
    logical_name="build_log_posts",
    gsis=(gsi("build_log_id", "created_at"), gsi("user_id", "created_at")),
)

VOTES = CarTableSpec(
    logical_name="votes",
    gsis=(gsi("entity_key", "user_id"), gsi("user_id", "created_at")),
    composite_keys=(("entity_key", ("entity_type", "entity_id")),),
)

REPORTS = CarTableSpec(
    logical_name="reports",
    gsis=(gsi("entity_key", "user_id"), gsi("user_id", "created_at"), gsi("status", "created_at")),
    composite_keys=(("entity_key", ("entity_type", "entity_id")),),
)

BUG_REPORTS = CarTableSpec(
    logical_name="bug_reports",
    gsis=(gsi("user_id", "created_at"), gsi("status", "created_at")),
)

IMAGE_SOURCE_MAPPINGS = CarTableSpec(
    logical_name="image_source_mappings",
    gsis=(gsi("source_url"),),
)

APP_SETTINGS = CarTableSpec(
    logical_name="app_settings",
    partition_key=_n("id"),
)

RATE_LIMITS = CarTableSpec(
    logical_name="rate-limits",
    partition_key=_s("pk"),
    ttl_attribute="expires_at",
)

IDEMPOTENCY = CarTableSpec(
    logical_name="idempotency",
    partition_key=_s("pk"),
    ttl_attribute="expires_at",
)


TABLES: tuple[CarTableSpec, ...] = (
    USERS,
    OAUTH_ACCOUNTS,
    WEBAUTHN_CREDENTIALS,
    CAR_MAKES,
    CAR_MODELS,
    CAR_GENERATIONS,
    CATEGORIES,
    RETAILERS,
    PART_MANUFACTURERS,
    PARTS,
    PART_CARS,
    PART_LISTINGS,
    PART_PRICE_HISTORY,
    PART_PRICE_ALERTS,
    BUILD_LISTS,
    BUILD_LIST_PARTS,
    BUILD_LIST_PHASES,
    BUILD_LIST_LABOR_ESTIMATES,
    BUILD_LOGS,
    BUILD_LOG_POSTS,
    VOTES,
    REPORTS,
    BUG_REPORTS,
    IMAGE_SOURCE_MAPPINGS,
    APP_SETTINGS,
    RATE_LIMITS,
    IDEMPOTENCY,
)


def table_by_logical_name(logical_name: str) -> CarTableSpec:
    """The declared spec for one table.

    Args:
        logical_name: The table name without the environment prefix.

    Returns:
        The matching spec.

    Raises:
        KeyError: When no table is declared under that name.
    """
    for spec in TABLES:
        if spec.logical_name == logical_name:
            return spec
    raise KeyError(f"no table spec named {logical_name!r}")


class TerraformAttribute(TypedDict):
    """One key attribute in the shape Terraform reads."""

    name: str
    type: Literal["S", "N", "B"]


class TerraformIndex(TypedDict):
    """One global secondary index in the shape Terraform reads."""

    name: str
    hash_key: str
    range_key: str | None
    projection_type: Literal["ALL", "KEYS_ONLY", "INCLUDE"]


class TerraformTable(TypedDict):
    """One table's keys, indexes and TTL in the shape Terraform reads."""

    hash_key: str
    range_key: str | None
    attributes: list[TerraformAttribute]
    global_secondary_indexes: list[TerraformIndex]
    ttl_attribute: str | None


def export_table_definitions() -> dict[str, TerraformTable]:
    """Every table's shape keyed by logical name, for Terraform to consume.

    Returns:
        One definition per declared table.
    """
    return {spec.logical_name: _table_definition(spec) for spec in TABLES}


def _table_definition(spec: TableSpec) -> TerraformTable:
    """One table's keys, indexes and TTL in the shape Terraform reads.

    Args:
        spec: The table to describe.

    Returns:
        The table definition.
    """
    return {
        "hash_key": spec.partition_key.name,
        "range_key": spec.sort_key.name if spec.sort_key is not None else None,
        "attributes": [
            {"name": definition["AttributeName"], "type": definition["AttributeType"]}
            for definition in spec.attribute_definitions()
        ],
        "global_secondary_indexes": [
            {
                "name": index.name,
                "hash_key": index.hash_key.name,
                "range_key": index.range_key.name if index.range_key is not None else None,
                "projection_type": index.projection,
            }
            for index in spec.gsis
        ],
        "ttl_attribute": spec.ttl_attribute,
    }
