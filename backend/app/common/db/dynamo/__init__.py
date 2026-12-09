"""The DynamoDB layer's public surface: models, repositories and table specs."""

from webbpulse.dynamodb import ConditionFailed, DynamoError, IndexSpec, ItemNotFound, TransactionCanceled

from app.common.db.dynamo.models import DynamoModel, TimestampedDynamoModel, utc_now
from app.common.db.dynamo.repository import DynamoRepository, Page, RangeCondition
from app.common.db.dynamo.tables import TABLES, CarTableSpec, table_by_logical_name

__all__ = [
    "TABLES",
    "CarTableSpec",
    "ConditionFailed",
    "DynamoError",
    "DynamoModel",
    "DynamoRepository",
    "IndexSpec",
    "ItemNotFound",
    "Page",
    "RangeCondition",
    "TimestampedDynamoModel",
    "TransactionCanceled",
    "table_by_logical_name",
    "utc_now",
]
