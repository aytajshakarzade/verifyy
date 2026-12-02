"""JSON Schema validation for all data contracts (Draft 2020-12)."""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

from jsonschema import Draft202012Validator, FormatChecker
from referencing import Registry, Resource

SCHEMA_DIR = Path(__file__).resolve().parent.parent / "schemas"
SCHEMA_NAMES = {
    "common": "common.schema.json",
    "invoice": "invoice.schema.json",
    "purchase-order": "purchase-order.schema.json",
    "invoice-history": "invoice-history.schema.json",
    "verification-result": "verification-result.schema.json",
    "audit-report": "audit-report.schema.json",
    "tax-rules": "tax-rules.schema.json",
    "validation-config": "validation-config.schema.json",
}


@lru_cache(maxsize=1)
def _registry() -> tuple[Registry, dict]:
    schemas = {}
    resources = []
    for name, file in SCHEMA_NAMES.items():
        schema = json.loads((SCHEMA_DIR / file).read_text(encoding="utf-8"))
        schemas[name] = schema
        resources.append((schema["$id"], Resource.from_contents(schema)))
    return Registry().with_resources(resources), schemas


def check_schemas() -> list[str]:
    """Check that every schema file is itself a valid Draft 2020-12 schema."""
    errors = []
    _, schemas = _registry()
    for name, schema in schemas.items():
        try:
            Draft202012Validator.check_schema(schema)
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{name}: {exc}")
    return errors


def validate(name: str, instance: dict) -> list[str]:
    """Return a list of human-readable errors (empty list = valid)."""
    registry, schemas = _registry()
    validator = Draft202012Validator(schemas[name], registry=registry, format_checker=FormatChecker())
    errors = sorted(validator.iter_errors(instance), key=lambda e: list(e.absolute_path))
    return [f"{'/'.join(str(p) for p in e.absolute_path) or '<root>'}: {e.message}" for e in errors]
