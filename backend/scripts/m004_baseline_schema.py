"""M004 accuracy-harness baseline JSON schema.

Single source of truth for the shape of `.gsd/milestones/M004/baselines/<signal>.json`
and the per-signal envelope emitted by the harness CLI. Pure (no I/O, no shared
resources). Importable from inside `backend/` as `from scripts.m004_baseline_schema
import HARNESS_VERSION, validate_baseline`.

Downstream readers MUST fail loud on schema drift — `validate_baseline` raises
`BaselineSchemaError` rather than silently coercing. Schema drift propagates
through to the harness CLI (`m004_accuracy_harness --guard ...`) which surfaces
the offending file path and exits non-zero.

The `harness_version` field is a single int. Bump it (and the readers) when the
shape changes incompatibly. Adding a new signal is not a breaking change as long
as existing per-signal schemas stay stable; renaming or removing a required
field IS a breaking change.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Iterable

HARNESS_VERSION: int = 2

VALID_SIGNALS: tuple[str, ...] = (
    "car",
    "manufacturer",
    "category",
)

_COMMON_REQUIRED: tuple[str, ...] = (
    "harness_version",
    "signal",
    "sample_size",
    "generated_at",
)

_F1_SHAPED_SIGNALS: frozenset[str] = frozenset({"car", "manufacturer", "category"})

_F1_REQUIRED: tuple[str, ...] = ("precision", "recall", "f1")


class BaselineSchemaError(ValueError):
    """Raised when a baseline dict does not conform to the locked schema."""


def _require_keys(d: dict, keys: Iterable[str], *, context: str) -> None:
    """Raise BaselineSchemaError naming every required key absent from the dict."""
    missing = [k for k in keys if k not in d]
    if missing:
        msg = f"baseline {context} missing required field(s): {missing!r}"
        raise BaselineSchemaError(msg)


def _require_type(d: dict, key: str, expected: type | tuple[type, ...], *, context: str) -> None:
    """Raise BaselineSchemaError unless the key holds the expected type; bool is never accepted."""
    value = d[key]
    if isinstance(expected, tuple):
        ok = isinstance(value, expected) and not isinstance(value, bool)
    else:
        ok = isinstance(value, expected) and not (expected is int and isinstance(value, bool))
    if not ok:
        msg = f"baseline {context}: field {key!r} must be {expected!r}, got {type(value).__name__}={value!r}"
        raise BaselineSchemaError(msg)


def _require_metric(d: dict, key: str, *, context: str) -> None:
    """Raise BaselineSchemaError unless the key holds a number in the closed range [0, 1]."""
    _require_type(d, key, (int, float), context=context)
    v = d[key]
    if not (0.0 <= float(v) <= 1.0):
        msg = f"baseline {context}: metric {key!r} must be in [0, 1], got {v!r}"
        raise BaselineSchemaError(msg)


def validate_baseline(d: dict[str, Any]) -> None:
    """Validate a baseline dict in-place. Raise BaselineSchemaError on drift.

    Covers the common envelope plus per-signal shape:
      - car, manufacturer, category: precision/recall/f1
    """
    if not isinstance(d, dict):
        msg = f"baseline must be a dict, got {type(d).__name__}"
        raise BaselineSchemaError(msg)

    _require_keys(d, _COMMON_REQUIRED, context="envelope")

    if not isinstance(d["harness_version"], int) or isinstance(d["harness_version"], bool):
        msg = (
            f"baseline envelope: harness_version must be int, "
            f"got {type(d['harness_version']).__name__}={d['harness_version']!r}"
        )
        raise BaselineSchemaError(msg)
    if d["harness_version"] != HARNESS_VERSION:
        msg = (
            f"baseline envelope: harness_version mismatch — "
            f"file says {d['harness_version']!r}, current HARNESS_VERSION={HARNESS_VERSION}. "
            f"Re-run the harness with --baseline-out to regenerate, "
            f"or upgrade the schema reader."
        )
        raise BaselineSchemaError(msg)

    signal = d["signal"]
    if signal not in VALID_SIGNALS:
        msg = f"baseline envelope: signal must be one of {VALID_SIGNALS!r}, got {signal!r}"
        raise BaselineSchemaError(msg)

    _require_type(d, "sample_size", int, context="envelope")
    if d["sample_size"] < 0:
        msg = f"baseline envelope: sample_size must be >= 0, got {d['sample_size']!r}"
        raise BaselineSchemaError(msg)

    _require_type(d, "generated_at", str, context="envelope")
    if not d["generated_at"]:
        msg = "baseline envelope: generated_at must be a non-empty ISO8601 string"
        raise BaselineSchemaError(msg)

    ctx = f"signal={signal!r}"
    if signal in _F1_SHAPED_SIGNALS:
        _require_keys(d, _F1_REQUIRED, context=ctx)
        for k in _F1_REQUIRED:
            _require_metric(d, k, context=ctx)
    else:  # pragma: no cover — defensive; VALID_SIGNALS check above is the gate
        msg = f"baseline {ctx}: unhandled signal (schema bug — extend validate_baseline)"
        raise BaselineSchemaError(msg)
