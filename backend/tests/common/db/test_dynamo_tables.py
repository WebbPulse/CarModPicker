"""Covers the DynamoDB table specifications and the name and client helpers built on them."""

import pytest
from webbpulse.dynamodb import KeyAttribute, TableResolver

from app.common.core.config import settings
from app.common.db.dynamo import client as dynamo_client
from app.common.db.dynamo.tables import TABLES, CarTableSpec, gsi, table_by_logical_name

EXPECTED_SUFFIXES = {
    "users",
    "oauth_accounts",
    "webauthn_credentials",
    "car_makes",
    "car_models",
    "car_generations",
    "categories",
    "retailers",
    "part_manufacturers",
    "parts",
    "part_cars",
    "part_listings",
    "part_price_history",
    "part_price_alerts",
    "build_lists",
    "build_list_parts",
    "build_list_phases",
    "build_list_labor_estimates",
    "build_logs",
    "build_log_posts",
    "votes",
    "reports",
    "bug_reports",
    "image_source_mappings",
    "app_settings",
    "rate-limits",
    "idempotency",
}

DROPPED_SUFFIXES = {
    "crawled_pages",
    "crawler_schedules",
    "crawler_schedule_adapters",
    "crawler_adapter_configs",
    "background_jobs",
}


def test_every_surviving_entity_has_a_table() -> None:
    """Every surviving entity has exactly one declared table."""
    assert {spec.logical_name for spec in TABLES} == EXPECTED_SUFFIXES


def test_crawler_remnants_are_excluded() -> None:
    """The retired crawler tables are not declared."""
    assert DROPPED_SUFFIXES.isdisjoint({spec.logical_name for spec in TABLES})


def test_table_suffixes_are_unique() -> None:
    """No two specs claim the same logical table name."""
    suffixes = [spec.logical_name for spec in TABLES]
    assert len(suffixes) == len(set(suffixes))


@pytest.mark.parametrize("spec", TABLES, ids=lambda spec: spec.logical_name)
def test_index_names_are_unique_within_table(spec: CarTableSpec) -> None:
    """No table declares two indexes with the same name."""
    names = [index.name for index in spec.gsis]
    assert len(names) == len(set(names))


@pytest.mark.parametrize("spec", TABLES, ids=lambda spec: spec.logical_name)
def test_every_key_attribute_is_declared(spec: CarTableSpec) -> None:
    """Every attribute used in a key schema has a matching attribute definition."""
    request = spec.create_table_request("x")
    assert "AttributeDefinitions" in request
    assert "KeySchema" in request
    declared = {definition["AttributeName"] for definition in request["AttributeDefinitions"]}
    used = {entry["AttributeName"] for entry in request["KeySchema"]}
    for index in request.get("GlobalSecondaryIndexes", []):
        used.update(entry["AttributeName"] for entry in index["KeySchema"])
    assert used == declared


@pytest.mark.parametrize("spec", TABLES, ids=lambda spec: spec.logical_name)
def test_derived_attributes_back_their_indexes(spec: CarTableSpec) -> None:
    """Every derived attribute is keyed by some index, so nothing is computed for nothing."""
    derived = {target for _, target in spec.lowercase_mirrors}
    derived.update(target for target, _ in spec.composite_keys)
    derived.update(target for target, _ in spec.coalesced_keys)
    derived.update(target for target, _ in spec.constant_attributes)
    derived.update(target for target, _, _ in spec.sparse_constants)
    for target in derived:
        keyed = any(
            index.hash_key.name == target or (index.range_key is not None and index.range_key.name == target)
            for index in spec.gsis
        )
        assert keyed, f"{spec.logical_name}.{target} has no index"


def test_conflicting_attribute_types_are_rejected() -> None:
    """Two indexes giving one attribute different types is a ValueError at declaration."""
    with pytest.raises(ValueError, match="broken: attribute 'sort_order' declared"):
        CarTableSpec(
            logical_name="broken",
            gsis=(
                gsi("owner_id", "sort_order"),
                gsi("owner_id", "sort_order", name="other", numeric_range=True),
            ),
        )


def test_composite_table_key_schema() -> None:
    """A composite table declares both key parts and its reversed index."""
    spec = table_by_logical_name("part_cars")
    assert spec.is_composite
    assert spec.key_schema() == [
        {"AttributeName": "part_id", "KeyType": "HASH"},
        {"AttributeName": "car_id", "KeyType": "RANGE"},
    ]
    assert spec.index("car_id-part_id-index").hash_key == KeyAttribute("car_id", "S")


def test_app_settings_uses_numeric_partition_key() -> None:
    """The app settings singleton keys on a numeric id."""
    assert table_by_logical_name("app_settings").partition_key == KeyAttribute("id", "N")


def test_table_by_logical_name_unknown() -> None:
    """An unknown logical name raises KeyError."""
    with pytest.raises(KeyError):
        table_by_logical_name("nope")


def test_table_name_applies_prefix(monkeypatch: pytest.MonkeyPatch) -> None:
    """The table name falls back to the environment when no prefix is configured."""
    monkeypatch.setattr(settings, "DYNAMODB_TABLE_PREFIX", "")
    monkeypatch.setattr(settings, "APP_ENVIRONMENT", "Production")
    assert dynamo_client.table_name(table_by_logical_name("users")) == "carmodpicker-production-users"

    monkeypatch.setattr(settings, "DYNAMODB_TABLE_PREFIX", "custom")
    assert dynamo_client.table_name(table_by_logical_name("users")) == "custom-users"


def test_tables_are_created_from_spec(dynamo_tables: object) -> None:
    """Creating from the specs yields every table with its declared indexes."""
    client = dynamo_client.get_client()
    existing = set(client.list_tables()["TableNames"])
    assert {dynamo_client.table_name(spec) for spec in TABLES} <= existing
    users = client.describe_table(TableName=dynamo_client.table_name(table_by_logical_name("users")))["Table"]
    assert "GlobalSecondaryIndexes" in users
    assert {index.get("IndexName") for index in users["GlobalSecondaryIndexes"]} == {
        "username_lower-index",
        "email_lower-index",
        "stripe_customer_id-index",
    }


def test_reset_clients_forgets_cached_resource(dynamo_tables: object) -> None:
    """reset_clients drops the cached boto3 resource."""
    first = dynamo_client.get_resource()
    assert dynamo_client.get_resource() is first
    dynamo_client.reset_clients()
    assert dynamo_client.get_resource() is not first


def test_car_table_spec_carries_derived_attributes_beside_shared_fields() -> None:
    """The product subclass keeps the shared key fields and adds its derived-attribute fields."""
    spec = CarTableSpec(
        logical_name="widgets",
        gsis=(gsi("name_lower"), gsi("owner_key")),
        lowercase_mirrors=(("name", "name_lower"),),
        composite_keys=(("owner_key", ("owner_type", "owner_id")),),
    )
    assert spec.lowercase_mirrors == (("name", "name_lower"),)
    assert spec.composite_keys == (("owner_key", ("owner_type", "owner_id")),)
    assert spec.coalesced_keys == ()
    assert not spec.is_composite
    assert spec.create_table_request("env")["TableName"] == "env-widgets"


def test_car_table_spec_defaults_derive_nothing() -> None:
    """A bare spec keys on a string `id` and declares no derived attributes."""
    spec = CarTableSpec(logical_name="plain")
    assert spec.partition_key == KeyAttribute("id", "S")
    assert spec.lowercase_mirrors == ()
    assert spec.composite_keys == ()
    assert spec.constant_attributes == ()
    assert spec.sparse_constants == ()


def test_users_and_oauth_specs_declare_their_derived_attributes() -> None:
    """The mirrors and composite keys the users and OAuth tables index on survive the move."""
    assert table_by_logical_name("users").lowercase_mirrors == (
        ("username", "username_lower"),
        ("email", "email_lower"),
    )
    assert table_by_logical_name("oauth_accounts").composite_keys == (
        ("provider_account_key", ("provider", "provider_account_id")),
    )


def test_resolver_carries_this_environments_prefix_region_and_endpoint(monkeypatch: pytest.MonkeyPatch) -> None:
    """The resolver names tables by the configured prefix and targets the configured endpoint."""
    monkeypatch.setattr(settings, "DYNAMODB_TABLE_PREFIX", "custom")
    monkeypatch.setattr(settings, "AWS_REGION", "us-west-2")
    monkeypatch.setattr(settings, "DYNAMODB_ENDPOINT_URL", "http://localhost:8001")
    resolver = dynamo_client.resolver()
    assert isinstance(resolver, TableResolver)
    assert resolver.name(table_by_logical_name("parts")) == "custom-parts"
    assert resolver.region_name == "us-west-2"
    assert resolver.endpoint_url == "http://localhost:8001"


def test_resolver_leaves_auto_region_and_unset_endpoint_to_boto3(monkeypatch: pytest.MonkeyPatch) -> None:
    """An `auto` region and an empty endpoint resolve to None, so boto3 picks its defaults."""
    monkeypatch.setattr(settings, "AWS_REGION", "auto")
    monkeypatch.setattr(settings, "DYNAMODB_ENDPOINT_URL", "")
    resolver = dynamo_client.resolver()
    assert resolver.region_name is None
    assert resolver.endpoint_url is None


def test_ttl_tables_get_time_to_live_enabled(dynamo_tables: object) -> None:
    """Local creation turns on the TTL each spec declares, matching the deployed tables."""
    client = dynamo_client.get_client()
    for logical_name in ("rate-limits", "idempotency"):
        description = client.describe_time_to_live(
            TableName=dynamo_client.table_name(table_by_logical_name(logical_name))
        )["TimeToLiveDescription"]
        assert description.get("TimeToLiveStatus") == "ENABLED"
        assert description.get("AttributeName") == "expires_at"


def test_check_db_ready_reports_users_table(dynamo_tables: object) -> None:
    """Readiness is True once the users table answers DescribeTable."""
    assert dynamo_client.check_db_ready() is True
