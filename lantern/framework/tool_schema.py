"""Small, deterministic JSON-like schema checks for Agent tools.

The runtime intentionally implements a bounded schema vocabulary.  It covers
the fields needed to guard tool boundaries without importing a full validation
engine or allowing schemas to execute code.
"""

from __future__ import annotations

from collections.abc import Mapping
from math import isfinite


_TYPE_NAMES = {"object", "array", "string", "integer", "number", "boolean", "null"}
_SCHEMA_KEYS = {
    "type", "required", "properties", "additionalProperties", "items", "enum",
    "minimum", "maximum", "minItems", "maxItems", "minLength", "maxLength",
    "description", "title",
}


def _sequence(value):
    return isinstance(value, (tuple, list)) and not isinstance(value, (str, bytes))


def _types(value, path):
    values = (value,) if isinstance(value, str) else value
    if (not _sequence(values) or not values
            or any(not isinstance(item, str) or item not in _TYPE_NAMES for item in values)):
        raise ValueError(f"{path}.type must name supported JSON-like types")
    if len(set(values)) != len(values):
        raise ValueError(f"{path}.type cannot repeat a type")
    return tuple(values)


def validate_schema_definition(schema, *, path="$"):
    """Validate one bounded schema definition and return it unchanged."""
    if not isinstance(schema, Mapping):
        raise TypeError(f"{path} schema must be a mapping")
    unknown = set(schema).difference(_SCHEMA_KEYS)
    if unknown:
        raise ValueError(f"{path} has unsupported schema keys")
    if "type" in schema:
        _types(schema["type"], path)
    if "required" in schema:
        required = schema["required"]
        if not _sequence(required) or any(not isinstance(item, str) or not item.strip()
                                          for item in required):
            raise ValueError(f"{path}.required must contain non-empty field names")
        if len(set(required)) != len(required):
            raise ValueError(f"{path}.required cannot repeat fields")
    if "properties" in schema:
        properties = schema["properties"]
        if not isinstance(properties, Mapping):
            raise TypeError(f"{path}.properties must be a mapping")
        for key, child in properties.items():
            if not isinstance(key, str) or not key.strip():
                raise ValueError(f"{path}.properties has an invalid field name")
            validate_schema_definition(child, path=f"{path}.properties.{key}")
    if "additionalProperties" in schema and type(schema["additionalProperties"]) is not bool:
        raise TypeError(f"{path}.additionalProperties must be a boolean")
    if "items" in schema:
        validate_schema_definition(schema["items"], path=f"{path}.items")
    if "enum" in schema:
        if not _sequence(schema["enum"]) or not schema["enum"]:
            raise ValueError(f"{path}.enum must be a non-empty sequence")
    for key in ("minimum", "maximum"):
        if key in schema and (type(schema[key]) not in (int, float)
                              or isinstance(schema[key], bool)
                              or (type(schema[key]) is float and not isfinite(schema[key]))):
            raise ValueError(f"{path}.{key} must be a finite number")
    for key in ("minItems", "maxItems", "minLength", "maxLength"):
        if key in schema and (type(schema[key]) is not int or schema[key] < 0):
            raise ValueError(f"{path}.{key} must be a non-negative integer")
    if schema.get("minimum") is not None and schema.get("maximum") is not None:
        if schema["minimum"] > schema["maximum"]:
            raise ValueError(f"{path}.minimum cannot exceed maximum")
    if schema.get("minItems") is not None and schema.get("maxItems") is not None:
        if schema["minItems"] > schema["maxItems"]:
            raise ValueError(f"{path}.minItems cannot exceed maxItems")
    if schema.get("minLength") is not None and schema.get("maxLength") is not None:
        if schema["minLength"] > schema["maxLength"]:
            raise ValueError(f"{path}.minLength cannot exceed maxLength")
    if "description" in schema and not isinstance(schema["description"], str):
        raise TypeError(f"{path}.description must be text")
    if "title" in schema and not isinstance(schema["title"], str):
        raise TypeError(f"{path}.title must be text")
    return schema


def _matches_type(value, expected):
    if expected == "object":
        return isinstance(value, Mapping)
    if expected == "array":
        return isinstance(value, (tuple, list))
    if expected == "string":
        return isinstance(value, str)
    if expected == "integer":
        return type(value) is int
    if expected == "number":
        return type(value) in (int, float)
    if expected == "boolean":
        return type(value) is bool
    if expected == "null":
        return value is None
    return False


def _same(left, right):
    return type(left) is type(right) and left == right


def validate_value(value, schema, *, path="$"):
    """Return a short failure reason, or ``None`` when a value is valid."""
    if not schema:
        return None
    expected = schema.get("type")
    if expected is not None:
        expected = (expected,) if isinstance(expected, str) else expected
        if not any(_matches_type(value, item) for item in expected):
            return f"{path}: type"
    if "enum" in schema and not any(_same(value, item) for item in schema["enum"]):
        return f"{path}: enum"
    if type(value) in (int, float) and not isinstance(value, bool):
        if schema.get("minimum") is not None and value < schema["minimum"]:
            return f"{path}: minimum"
        if schema.get("maximum") is not None and value > schema["maximum"]:
            return f"{path}: maximum"
    if isinstance(value, str):
        if schema.get("minLength") is not None and len(value) < schema["minLength"]:
            return f"{path}: minLength"
        if schema.get("maxLength") is not None and len(value) > schema["maxLength"]:
            return f"{path}: maxLength"
    if isinstance(value, (tuple, list)):
        if schema.get("minItems") is not None and len(value) < schema["minItems"]:
            return f"{path}: minItems"
        if schema.get("maxItems") is not None and len(value) > schema["maxItems"]:
            return f"{path}: maxItems"
        if "items" in schema:
            for index, item in enumerate(value):
                failure = validate_value(item, schema["items"], path=f"{path}[{index}]")
                if failure:
                    return failure
    if isinstance(value, Mapping):
        properties = schema.get("properties", {})
        required = schema.get("required", ())
        for key in required:
            if key not in value:
                return f"{path}.{key}: required"
        if schema.get("additionalProperties", True) is False:
            unknown = set(value).difference(properties)
            if unknown:
                return f"{path}: additionalProperties"
        for key, child in properties.items():
            if key in value:
                failure = validate_value(value[key], child, path=f"{path}.{key}")
                if failure:
                    return failure
    return None
