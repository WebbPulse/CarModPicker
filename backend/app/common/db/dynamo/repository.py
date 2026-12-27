"""A typed repository over one DynamoDB table: reads, writes, pagination and transactions."""

from collections.abc import Iterable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar, TypeVar, cast

from boto3.dynamodb.conditions import Attr, ConditionBase, Key
from webbpulse.dynamodb import (
    ConditionFailed,
    IndexSpec,
    ItemNotFound,
    ReadOnlyTable,
    decode_start_key,
    encode_start_key,
)
from webbpulse.dynamodb import Repository as SharedRepository
from webbpulse.dynamodb import transact_write as shared_transact_write
from webbpulse.pagination import FullFetchReason

from app.common.db.dynamo.client import get_table, resource_kwargs, table_name
from app.common.db.dynamo.models import DynamoModel, utc_now
from app.common.db.dynamo.serialization import (
    UNIQUE_KEY_PREFIX,
    from_item,
    to_dynamo_value,
    to_item,
    unique_lookup_key,
)
from app.common.db.dynamo.tables import CarTableSpec
from app.common.db.dynamo.tombstones import DELETED_ATTRIBUTE

if TYPE_CHECKING:
    from mypy_boto3_dynamodb.service_resource import Table

TModel = TypeVar("TModel", bound=DynamoModel)


@dataclass(frozen=True)
class Page[TModel: DynamoModel]:
    """One page of results and the cursor that continues it, None when exhausted."""

    items: list[TModel]
    next_cursor: str | None


@dataclass(frozen=True)
class RangeCondition:
    """A sort key comparison, independent of boto3's condition objects."""

    operator: str
    value: Any
    upper: Any = None

    @classmethod
    def eq(cls, value: Any) -> "RangeCondition":
        """Sort key equal to `value`."""
        return cls("eq", value)

    @classmethod
    def lt(cls, value: Any) -> "RangeCondition":
        """Sort key less than `value`."""
        return cls("lt", value)

    @classmethod
    def lte(cls, value: Any) -> "RangeCondition":
        """Sort key at most `value`."""
        return cls("lte", value)

    @classmethod
    def gt(cls, value: Any) -> "RangeCondition":
        """Sort key greater than `value`."""
        return cls("gt", value)

    @classmethod
    def gte(cls, value: Any) -> "RangeCondition":
        """Sort key at least `value`."""
        return cls("gte", value)

    @classmethod
    def begins_with(cls, value: Any) -> "RangeCondition":
        """Sort key starting with `value`."""
        return cls("begins_with", value)

    @classmethod
    def between(cls, low: Any, high: Any) -> "RangeCondition":
        """Sort key within the inclusive range `low` to `high`."""
        return cls("between", low, high)

    def to_key_condition(self, attribute: str) -> ConditionBase:
        """Render this comparison against `attribute` as a boto3 key condition."""
        key = Key(attribute)
        if self.operator == "between":
            return key.between(to_dynamo_value(self.value), to_dynamo_value(self.upper))
        method = getattr(key, self.operator)
        return method(to_dynamo_value(self.value))


def encode_cursor(last_evaluated_key: dict[str, Any] | None) -> str | None:
    """Encode a LastEvaluatedKey as an opaque cursor through the package's start-key format.

    Args:
        last_evaluated_key: The key DynamoDB returned, or None when the read is exhausted.

    Returns:
        The cursor, or None when there is no next page.
    """
    return encode_start_key(last_evaluated_key)


def decode_cursor(cursor: str | None) -> dict[str, Any] | None:
    """Decode a cursor from `encode_cursor` back to an ExclusiveStartKey.

    Args:
        cursor: The client-supplied cursor, None or empty for the first page.

    Returns:
        The start key, or None for the first page.

    Raises:
        InvalidStartKey: The value is not a cursor `encode_cursor` produced. It is a
            ValueError, so a client-supplied value cannot reach DynamoDB malformed.
    """
    return decode_start_key(cursor)


class ForbiddenAttribute(ValueError):  # noqa: N818
    """A write named an attribute its repository must never persist."""

    def __init__(self, table: str, attributes: Iterable[str]) -> None:
        """Record the table and the forbidden attribute names, never their values.

        Args:
            table: The table the write was aimed at.
            attributes: The forbidden attribute names the write carried.
        """
        self.table = table
        self.attributes = tuple(sorted(attributes))
        super().__init__(f"refusing to write {', '.join(self.attributes)} to {table}")


READ_ONLY_HINT = (
    "This function's domains declare the repository in read_repositories, matching a read-only IAM grant; "
    "to write it, move it to the domain's repositories and widen the Terraform grant in the same change."
)


class DynamoRepository[TModel: DynamoModel]:
    """Typed access to one table: reads, writes, pagination and transaction actions.

    `forbidden_attributes` names attributes no write through this repository may
    carry. Every put, create, update and transaction action is checked against it
    before any request is built, and a match raises `ForbiddenAttribute`.

    Built with `read_only=True`, every write goes through a package repository built
    read only, so it raises the package's `ReadOnlyTable` before any request is sent,
    and the raw `table` is withheld. Reads are unaffected.
    """

    forbidden_attributes: ClassVar[frozenset[str]] = frozenset()

    def __init__(self, model_cls: type[TModel], spec: CarTableSpec, *, read_only: bool = False) -> None:
        """Bind this repository to a model class and the table spec it is stored in.

        Args:
            model_cls: The model each stored item deserializes into.
            spec: The table the items are stored in.
            read_only: Refuse every write with `ReadOnlyTable`, as a function holding
                only a read grant on the table would.
        """
        self.model_cls = model_cls
        self.spec = spec
        self._read_only = read_only

    @property
    def read_only(self) -> bool:
        """Whether this repository refuses writes.

        The shared bundle reads this after building a repository it asked for read only,
        and raises `RepositoryNotReadOnly` when it is False.
        """
        return self._read_only

    @property
    def shared(self) -> SharedRepository:
        """A package repository over this same table, for the mechanics it already owns.

        Built per call, carrying this environment's region, endpoint and resolved table
        name, so DynamoDB Local and moto both reach the right service, and carrying this
        repository's `read_only`, so the package's write guards refuse every write.
        """
        kwargs = resource_kwargs()
        delegate = SharedRepository(
            self.spec.logical_name,
            region_name=kwargs.get("region_name"),
            endpoint_url=kwargs.get("endpoint_url"),
            read_only=self._read_only,
            read_only_hint=READ_ONLY_HINT,
        )
        delegate.table_name = self.table_name
        return delegate

    @property
    def table_name(self) -> str:
        """The deployed name of this repository's table."""
        return table_name(self.spec)

    @property
    def table(self) -> "Table":
        """The boto3 Table this repository reads and writes.

        Raises:
            ReadOnlyTable: The repository is read only, and the raw Table can write
                past the package's guards.
        """
        if self._read_only:
            raise ReadOnlyTable(self.table_name, "table", READ_ONLY_HINT)
        return get_table(self.spec)

    def key(self, partition_value: Any, sort_value: Any = None) -> dict[str, Any]:
        """Build a key dict, raising ValueError when a composite table gets no sort value."""
        key = {self.spec.partition_key.name: to_dynamo_value(partition_value)}
        if self.spec.sort_key is not None:
            if sort_value is None:
                msg = f"{self.spec.logical_name} requires a sort key value"
                raise ValueError(msg)
            key[self.spec.sort_key.name] = to_dynamo_value(sort_value)
        return key

    def key_of(self, model: TModel) -> dict[str, Any]:
        """The key of `model`, taken from its serialized item."""
        item = to_item(model, self.spec)
        return {name: item[name] for name in self.spec.key_attribute_names}

    def to_item(self, model: TModel) -> dict[str, Any]:
        """Serialize `model` to a stored item, including derived attributes.

        Raises:
            ForbiddenAttribute: The item carries an attribute in `forbidden_attributes`.
        """
        item = to_item(model, self.spec)
        self._refuse_forbidden(item)
        return item

    def _refuse_forbidden(self, attributes: Iterable[str]) -> None:
        """Raise when any of `attributes` is one this repository must never write.

        Args:
            attributes: The attribute names a write is about to send.

        Raises:
            ForbiddenAttribute: At least one name is in `forbidden_attributes`.
        """
        named = self.forbidden_attributes.intersection(attributes)
        if named:
            raise ForbiddenAttribute(self.table_name, named)

    def from_item(self, item: dict[str, Any]) -> TModel:
        """Deserialize a stored item into this repository's model."""
        return from_item(item, self.model_cls)

    def get(self, partition_value: Any, sort_value: Any = None, *, consistent: bool = False) -> TModel | None:
        """The item at this key, or None when it does not exist."""
        item = self.shared.get(self.key(partition_value, sort_value), consistent=consistent)
        if item is None:
            return None
        return self.from_item(item)

    def get_or_raise(self, partition_value: Any, sort_value: Any = None, *, consistent: bool = False) -> TModel:
        """The item at this key, raising ItemNotFound when it does not exist."""
        model = self.get(partition_value, sort_value, consistent=consistent)
        if model is None:
            raise ItemNotFound(self.table_name, self.key(partition_value, sort_value))
        return model

    def put(self, model: TModel, *, condition: ConditionBase | None = None) -> TModel:
        """Write `model`, translating a failed condition into ConditionFailed carrying its key."""
        item = self.to_item(model)
        try:
            self.shared.put(item, condition=condition)
        except ConditionFailed as exc:
            raise ConditionFailed(self.table_name, "put condition", self.key_of(model)) from exc
        return model

    def create(self, model: TModel) -> TModel:
        """Write `model` only if its id is unused, raising ConditionFailed otherwise."""
        try:
            return self.put(model, condition=Attr(self.spec.partition_key.name).not_exists())
        except ConditionFailed as exc:
            raise ConditionFailed(self.table_name, "attribute_not_exists(id)", exc.key) from exc

    def update(self, partition_value: Any, sort_value: Any = None, /, **changes: Any) -> TModel:
        """Apply `changes` to an existing item and return it as stored.

        Refreshes `updated_at` when the model has one. Raises ValueError on an attempt
        to change a key attribute, and ItemNotFound when the item does not exist.
        """
        if not changes:
            return self.get_or_raise(partition_value, sort_value)
        if "updated_at" in self.model_cls.model_fields and "updated_at" not in changes:
            changes["updated_at"] = utc_now()
        for key_name in self.spec.key_attribute_names:
            if key_name in changes:
                msg = f"cannot update key attribute {key_name!r}"
                raise ValueError(msg)
        set_values, remove_names = self._split_changes(changes)
        key = self.key(partition_value, sort_value)
        try:
            stored = self.shared.update_attributes(
                key,
                set_values=set_values,
                remove_names=remove_names,
                condition=self._exists(),
                return_values="ALL_NEW",
            )
        except ConditionFailed as exc:
            raise ItemNotFound(self.table_name, key) from exc
        if stored is None:
            raise ItemNotFound(self.table_name, key)
        return self.from_item(stored)

    def _exists(self) -> ConditionBase:
        """The condition that this repository's item already exists.

        Returns:
            `attribute_exists` on the partition key, rendered with generated placeholders.
        """
        return Attr(self.spec.partition_key.name).exists()

    def _absent(self) -> ConditionBase:
        """The condition that this repository's item does not exist yet.

        Returns:
            `attribute_not_exists` on the partition key, rendered with generated placeholders.
        """
        return Attr(self.spec.partition_key.name).not_exists()

    def _split_changes(self, changes: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
        """Split `changes` and the derived attributes they imply into values to set and names to remove.

        A None value becomes a REMOVE, so the attribute is deleted rather than stored as a
        null and the item leaves any sparse index.

        Args:
            changes: The attribute names and new values of a partial update.

        Returns:
            The attributes to set, as DynamoDB values, and the attribute names to remove.

        Raises:
            ForbiddenAttribute: When `changes` names an attribute this table refuses.
            ValueError: When `changes` touches a derived key that needs a full put.
        """
        self._refuse_forbidden(changes)
        set_values: dict[str, Any] = {}
        remove_names: list[str] = []
        for attribute, value in {**changes, **self._derived_changes(changes)}.items():
            if value is None:
                remove_names.append(attribute)
            else:
                set_values[attribute] = to_dynamo_value(value)
        return set_values, remove_names

    def _derived_changes(self, changes: dict[str, Any]) -> dict[str, Any]:
        """The derived attributes `changes` implies, for the mirrors that can be updated.

        Raises ValueError for composite and coalesced keys, which cannot be recomputed
        from a partial update and need a full put. A tombstone removes every sparse
        constant, and clearing one needs a full put to restore them.
        """
        derived: dict[str, Any] = {}
        for source, target in self.spec.lowercase_mirrors:
            if source in changes:
                value = changes[source]
                derived[target] = value.lower() if isinstance(value, str) else None
        for target, sources in self.spec.composite_keys:
            if any(source in changes for source in sources):
                msg = f"updating {sources} requires a full put because {target!r} is derived from them"
                raise ValueError(msg)
        for target, sources in self.spec.coalesced_keys:
            if any(source in changes for source in sources):
                msg = f"updating {sources} requires a full put because {target!r} is derived from them"
                raise ValueError(msg)
        for target, _, absent_source in self.spec.sparse_constants:
            if absent_source in changes:
                msg = f"updating {absent_source!r} requires a full put because {target!r} depends on it"
                raise ValueError(msg)
            if DELETED_ATTRIBUTE in changes:
                if not changes[DELETED_ATTRIBUTE]:
                    msg = f"clearing {DELETED_ATTRIBUTE!r} requires a full put because {target!r} depends on it"
                    raise ValueError(msg)
                derived[target] = None
        return derived

    def delete(self, partition_value: Any, sort_value: Any = None, *, must_exist: bool = False) -> None:
        """Delete the item at this key, raising ItemNotFound when `must_exist` and it does not."""
        key = self.key(partition_value, sort_value)
        try:
            self.shared.delete(key, condition=self._exists() if must_exist else None)
        except ConditionFailed as exc:
            raise ItemNotFound(self.table_name, key) from exc

    def query(
        self,
        index: str | None,
        key_value: Any,
        *,
        range_condition: RangeCondition | None = None,
        limit: int | None = None,
        cursor: str | None = None,
        scan_forward: bool = True,
        filter_expression: ConditionBase | None = None,
    ) -> Page[TModel]:
        """One page of items matching a key, optionally on an index and filtered."""
        page = self.shared.query(
            self._key_condition(index, key_value, range_condition),
            index_name=index,
            filter_expression=filter_expression,
            limit=limit,
            start_key=decode_cursor(cursor),
            ascending=scan_forward,
        )
        items = [self.from_item(item) for item in page.items]
        return Page(items=items, next_cursor=encode_cursor(page.last_evaluated_key))

    def _key_condition(
        self, index: str | None, key_value: Any, range_condition: RangeCondition | None
    ) -> ConditionBase:
        """The key condition for a query on the table or one of its indexes.

        Args:
            index: The index to query, or None for the table.
            key_value: The hash key value to match.
            range_condition: An optional condition on the range key.

        Returns:
            The hash key equality, combined with the range condition when one is given.

        Raises:
            ValueError: When a range condition is given for a table or index with no range key.
        """
        hash_name, range_name = self._query_key_names(index)
        condition: ConditionBase = Key(hash_name).eq(to_dynamo_value(key_value))
        if range_condition is None:
            return condition
        if range_name is None:
            msg = f"{self.spec.logical_name} index {index!r} has no range key"
            raise ValueError(msg)
        return condition & range_condition.to_key_condition(range_name)

    def query_all(
        self,
        index: str | None,
        key_value: Any,
        *,
        range_condition: RangeCondition | None = None,
        scan_forward: bool = True,
        filter_expression: ConditionBase | None = None,
        page_size: int | None = None,
        reason: FullFetchReason,
    ) -> list[TModel]:
        """Every item matching a key, following the cursor until it is exhausted.

        `iter_all` owns the paging, so an empty filtered page that still carries a cursor
        is followed rather than mistaken for the end. A caller that only shows a list should
        read `query` one page at a time instead.

        Args:
            index: The index to query, or None for the table.
            key_value: The hash key value to match.
            range_condition: An optional condition on the range key.
            scan_forward: Read in ascending range key order when True.
            filter_expression: An optional filter applied after the key condition.
            page_size: The `Limit` of each page, or None for DynamoDB's 1 MB page.
            reason: Why the caller needs every matching item rather than one page.

        Returns:
            Every matching item, in range key order.

        Raises:
            ValueError: When a range condition is given for a table or index with no range key.
        """
        pages = self.shared.query_pages(
            self._key_condition(index, key_value, range_condition),
            page_size=page_size,
            index_name=index,
            filter_expression=filter_expression,
            ascending=scan_forward,
        )
        items = self.shared.iter_all(pages, reason=reason)
        return [self.from_item(item) for item in items]

    def count_query(self, index: str | None, key_value: Any) -> int:
        """How many items match a key, counted by the Query itself without returning them."""
        return self.shared.count(self._key_condition(index, key_value, None), index_name=index)

    def _query_key_names(self, index: str | None) -> tuple[str, str | None]:
        """The hash and range attribute names of the table or of one of its indexes."""
        if index is None:
            return self.spec.partition_key.name, self.spec.sort_key.name if self.spec.sort_key else None
        index_spec: IndexSpec = self.spec.index(index)
        return index_spec.hash_key.name, index_spec.range_key.name if index_spec.range_key else None

    def scan(
        self,
        *,
        filter_expression: ConditionBase | None = None,
        limit: int | None = None,
        cursor: str | None = None,
    ) -> Page[TModel]:
        """One page of the table, excluding the uniqueness reservation rows."""
        exclude_lookups: ConditionBase = ~Attr(self.spec.partition_key.name).begins_with(UNIQUE_KEY_PREFIX)
        combined = exclude_lookups if filter_expression is None else exclude_lookups & filter_expression
        page = self.shared.scan(filter_expression=combined, limit=limit, start_key=decode_cursor(cursor))
        items = [self.from_item(item) for item in page.items]
        return Page(items=items, next_cursor=encode_cursor(page.last_evaluated_key))

    def scan_all(
        self,
        *,
        filter_expression: ConditionBase | None = None,
        page_size: int | None = None,
        reason: FullFetchReason,
    ) -> list[TModel]:
        """The whole table, following the cursor until it is exhausted.

        `iter_all` owns the paging: an empty page that still carries a cursor is normal
        after a filter, and is the bug a hand-rolled loop reliably has.

        Args:
            filter_expression: An optional filter, combined with the exclusion of
                uniqueness reservation rows.
            page_size: The `Limit` of each page, or None for DynamoDB's 1 MB page.
            reason: Why the caller needs the whole table rather than one page.

        Returns:
            Every item in the table other than the uniqueness reservation rows.
        """
        exclude_lookups: ConditionBase = ~Attr(self.spec.partition_key.name).begins_with(UNIQUE_KEY_PREFIX)
        combined = exclude_lookups if filter_expression is None else exclude_lookups & filter_expression
        items = self.shared.iter_all(
            self.shared.scan_pages(filter_expression=combined, page_size=page_size), reason=reason
        )
        return [self.from_item(item) for item in items]

    def batch_get(self, keys: list[Any], *, consistent: bool = False) -> list[TModel]:
        """Fetch many items by key, chunked and retried while DynamoDB leaves keys unprocessed.

        The chunking, the backoff and the cap on retries are the package's. An uncapped
        retry of `UnprocessedKeys` is a hang rather than a retry, so it raises instead.
        """
        items = self.shared.batch_get([self._coerce_key(key) for key in keys], consistent=consistent)
        return [self.from_item(item) for item in items]

    def _coerce_key(self, key: Any) -> dict[str, Any]:
        """Normalise a key given as a dict, a tuple, or a bare partition value."""
        if isinstance(key, dict):
            return {name: to_dynamo_value(value) for name, value in cast("dict[str, Any]", key).items()}
        if isinstance(key, tuple):
            partition_value, sort_value = cast("tuple[Any, Any]", key)
            return self.key(partition_value, sort_value)
        return self.key(key)

    def batch_put(self, models: list[TModel]) -> None:
        """Write many items through the package's batch writer, which chunks and retries."""
        self.shared.put_many([self.to_item(model) for model in models])

    def batch_delete(self, keys: list[Any]) -> None:
        """Delete many items by key through the package's batch writer, which chunks and retries."""
        self.shared.delete_many([self._coerce_key(key) for key in keys])

    def put_action(self, model: TModel, *, condition: str | None = None) -> dict[str, Any]:
        """A transaction Put for `model`, under an optional condition expression."""
        return self.shared.put_action(self.to_item(model), condition=condition)

    def create_action(self, model: TModel) -> dict[str, Any]:
        """A transaction Put for `model` that fails if the key already exists."""
        return self.shared.put_action(self.to_item(model), condition=self._absent())

    def delete_action(
        self, partition_value: Any, sort_value: Any = None, *, must_exist: bool = False
    ) -> dict[str, Any]:
        """A transaction Delete for this key, optionally requiring that it exists."""
        condition = self._exists() if must_exist else None
        return self.shared.delete_action(self.key(partition_value, sort_value), condition=condition)

    def condition_check_action(
        self, partition_value: Any, sort_value: Any = None, *, exists: bool = True
    ) -> dict[str, Any]:
        """A transaction ConditionCheck asserting this key does or does not exist."""
        condition = self._exists() if exists else self._absent()
        return self.shared.condition_check(self.key(partition_value, sort_value), condition=condition)

    def update_action(self, partition_value: Any, sort_value: Any = None, /, **changes: Any) -> dict[str, Any]:
        """A transaction Update applying `changes` to an item that must already exist."""
        if "updated_at" in self.model_cls.model_fields and "updated_at" not in changes:
            changes["updated_at"] = utc_now()
        set_values, remove_names = self._split_changes(changes)
        return self.shared.update_attributes_action(
            self.key(partition_value, sort_value),
            set_values=set_values,
            remove_names=remove_names,
            condition=self._exists(),
        )

    def unique_lookup_item(self, attribute: str, value: str, owner_id: str | None = None) -> dict[str, Any]:
        """The reservation row for a unique attribute value, optionally owned.

        Raises ValueError on a composite table, where a single-attribute reservation
        key has no meaning.
        """
        if self.spec.is_composite:
            msg = f"{self.spec.logical_name} has a composite key; unique lookups need a single-attribute key"
            raise ValueError(msg)
        item: dict[str, Any] = {self.spec.partition_key.name: unique_lookup_key(attribute, value)}
        if owner_id is not None:
            item["owner_id"] = owner_id
        return item

    def ensure_unique_action(self, attribute: str, value: str, owner_id: str | None = None) -> dict[str, Any]:
        """A transaction Put that claims a unique value, failing if already claimed."""
        return self.shared.put_action(self.unique_lookup_item(attribute, value, owner_id), condition=self._absent())

    def release_unique_action(self, attribute: str, value: str) -> dict[str, Any]:
        """A transaction Delete that gives up a claimed unique value."""
        return self.shared.delete_action(self._unique_key(attribute, value))

    def _unique_key(self, attribute: str, value: str) -> dict[str, Any]:
        """The key of the reservation row for a unique attribute value.

        Args:
            attribute: The unique attribute's name.
            value: The value reserved.

        Returns:
            The reservation row's key.
        """
        return {self.spec.partition_key.name: unique_lookup_key(attribute, value)}

    def ensure_unique(self, attribute: str, value: str, owner_id: str | None = None) -> None:
        """Claim a unique value, raising ConditionFailed when another row holds it."""
        item = self.unique_lookup_item(attribute, value, owner_id)
        try:
            self.shared.put(item, condition=self._absent())
        except ConditionFailed as exc:
            raise ConditionFailed(self.table_name, f"unique {attribute}", item) from exc

    def release_unique(self, attribute: str, value: str) -> None:
        """Give up a claimed unique value so another row may take it."""
        self.shared.delete(self._unique_key(attribute, value))

    def is_unique_taken(self, attribute: str, value: str) -> bool:
        """True when a reservation row already holds this attribute value."""
        return self.shared.get(self._unique_key(attribute, value)) is not None


def transact_write(actions: list[dict[str, Any]]) -> None:
    """Run `actions` as one transaction, raising TransactionCanceled if it is rejected.

    The limit check, the call and the cancellation reasons are the package's. Region and
    endpoint come from this environment's settings so DynamoDB Local and moto both work.
    """
    kwargs = resource_kwargs()
    shared_transact_write(
        actions,
        region_name=kwargs.get("region_name"),
        endpoint_url=kwargs.get("endpoint_url"),
    )
