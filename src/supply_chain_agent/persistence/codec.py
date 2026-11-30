"""Safe, typed JSON encoding for the project's persisted Python value objects.

Only classes declared in the explicit application module allow-list can be reconstructed from
stored payloads. Database content cannot request arbitrary imports or constructors.
"""

from __future__ import annotations

import base64
import importlib
import json
from dataclasses import fields, is_dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from enum import Enum
from types import MappingProxyType
from typing import Any

_ALLOWED_MODULES = (
    "supply_chain_agent.memory.common",
    "supply_chain_agent.memory.working",
    "supply_chain_agent.memory.episodic",
    "supply_chain_agent.memory.semantic",
    "supply_chain_agent.memory.procedural",
    "supply_chain_agent.actions.contracts",
    "supply_chain_agent.mechanisms.common",
    "supply_chain_agent.mechanisms.b1",
    "supply_chain_agent.mechanisms.b2",
    "supply_chain_agent.mechanisms.b2.procedures",
    "supply_chain_agent.mechanisms.b3",
    "supply_chain_agent.mechanisms.b4",
    "supply_chain_agent.mechanisms.b6",
    "supply_chain_agent.planning.contracts",
    "supply_chain_agent.simulator.commands",
    "supply_chain_agent.runtime.contracts",
    "supply_chain_agent.domain.common",
    "supply_chain_agent.domain.catalog",
    "supply_chain_agent.domain.disruption",
    "supply_chain_agent.domain.enums",
    "supply_chain_agent.domain.identifiers",
    "supply_chain_agent.domain.inventory",
    "supply_chain_agent.domain.logistics",
    "supply_chain_agent.domain.orders",
    "supply_chain_agent.domain.procurement",
    "supply_chain_agent.domain.recovery",
    "supply_chain_agent.domain.supplier",
    "supply_chain_agent.domain.world",
    "supply_chain_agent.persistence.records",
)


def _type_key(value_type: type[Any]) -> str:
    return f"{value_type.__module__}:{value_type.__qualname__}"


def _build_type_registry() -> dict[str, type[Any]]:
    registry: dict[str, type[Any]] = {}
    for module_name in _ALLOWED_MODULES:
        module = importlib.import_module(module_name)
        for candidate in vars(module).values():
            if not isinstance(candidate, type) or candidate.__module__ != module_name:
                continue
            if is_dataclass(candidate) or issubclass(candidate, Enum):
                registry[_type_key(candidate)] = candidate
    return registry


_TYPE_REGISTRY = _build_type_registry()


def encode_value(value: Any) -> Any:
    """Encode supported application values into JSON-compatible tagged structures."""
    # StrEnum and IntEnum inherit from primitive types, so enums must be handled first.
    if isinstance(value, Enum):
        key = _type_key(type(value))
        if key not in _TYPE_REGISTRY:
            raise TypeError(f"enum type is not registered for persistence: {key}")
        return {"$enum": key, "value": value.value}
    if value is None or isinstance(value, (bool, int, str)):
        return value
    if isinstance(value, float):
        if value != value or value in (float("inf"), float("-inf")):
            raise ValueError("non-finite floats cannot be persisted")
        return value
    if isinstance(value, datetime):
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("naive datetimes cannot be persisted")
        return {"$datetime": value.isoformat()}
    if isinstance(value, date):
        return {"$date": value.isoformat()}
    if isinstance(value, timedelta):
        return {"$timedelta_seconds": value.total_seconds()}
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise ValueError("non-finite decimals cannot be persisted")
        return {"$decimal": str(value)}
    if isinstance(value, bytes):
        return {"$bytes_base64": base64.b64encode(value).decode("ascii")}
    if is_dataclass(value) and not isinstance(value, type):
        key = _type_key(type(value))
        if key not in _TYPE_REGISTRY:
            raise TypeError(f"dataclass type is not registered for persistence: {key}")
        return {
            "$dataclass": key,
            "fields": {
                item.name: encode_value(getattr(value, item.name)) for item in fields(value)
            },
        }
    if hasattr(value, "items"):
        return {
            "$mapping": [[encode_value(key), encode_value(item)] for key, item in value.items()]
        }
    if isinstance(value, tuple):
        return {"$tuple": [encode_value(item) for item in value]}
    if isinstance(value, frozenset):
        encoded = [encode_value(item) for item in value]
        encoded.sort(key=lambda item: json.dumps(item, sort_keys=True, separators=(",", ":")))
        return {"$frozenset": encoded}
    if isinstance(value, set):
        encoded = [encode_value(item) for item in value]
        encoded.sort(key=lambda item: json.dumps(item, sort_keys=True, separators=(",", ":")))
        return {"$set": encoded}
    if isinstance(value, list):
        return [encode_value(item) for item in value]
    raise TypeError(f"type is not registered for persistence: {type(value).__qualname__}")


def decode_value(value: Any) -> Any:
    """Decode tagged JSON using only the explicit, code-owned type registry."""
    if isinstance(value, list):
        return [decode_value(item) for item in value]
    if not isinstance(value, dict):
        return value
    if "$enum" in value:
        enum_type = _TYPE_REGISTRY.get(value["$enum"])
        if enum_type is None or not issubclass(enum_type, Enum):
            raise ValueError(f"unregistered persisted enum type: {value["$enum"]}")
        return enum_type(value["value"])
    if "$datetime" in value:
        return datetime.fromisoformat(value["$datetime"])
    if "$date" in value:
        return date.fromisoformat(value["$date"])
    if "$timedelta_seconds" in value:
        return timedelta(seconds=float(value["$timedelta_seconds"]))
    if "$decimal" in value:
        return Decimal(value["$decimal"])
    if "$bytes_base64" in value:
        return base64.b64decode(value["$bytes_base64"], validate=True)
    if "$tuple" in value:
        return tuple(decode_value(item) for item in value["$tuple"])
    if "$frozenset" in value:
        return frozenset(decode_value(item) for item in value["$frozenset"])
    if "$set" in value:
        return set(decode_value(item) for item in value["$set"])
    if "$mapping" in value:
        return MappingProxyType(
            {decode_value(key): decode_value(item) for key, item in value["$mapping"]}
        )
    if "$dataclass" in value:
        model_type = _TYPE_REGISTRY.get(value["$dataclass"])
        if model_type is None or not is_dataclass(model_type):
            raise ValueError(f"unregistered persisted dataclass type: {value["$dataclass"]}")
        payload = value.get("fields")
        if not isinstance(payload, dict):
            raise ValueError("persisted dataclass fields must be an object")
        allowed_fields = {item.name for item in fields(model_type)}
        if set(payload) != allowed_fields:
            raise ValueError(
                f"persisted {model_type.__name__} field set does not match this version"
            )
        return model_type(**{name: decode_value(item) for name, item in payload.items()})
    return {key: decode_value(item) for key, item in value.items()}


def dumps(value: Any) -> str:
    return json.dumps(
        encode_value(value),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )


def loads(value: Any) -> Any:
    if isinstance(value, str):
        value = json.loads(value)
    return decode_value(value)
