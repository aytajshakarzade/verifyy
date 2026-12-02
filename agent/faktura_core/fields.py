"""Helpers for reading extracted fields and building evidence references."""
from __future__ import annotations

import hashlib
import re
from typing import Any

_PATH_TOKEN = re.compile(r"([A-Za-z_][A-Za-z0-9_]*)(?:\[(\d+)\])?")


def resolve(document: dict, path: str) -> Any:
    """Resolve 'a.b[2].c' inside a JSON-like document. Returns None if absent."""
    current: Any = document
    for part in path.split("."):
        m = _PATH_TOKEN.fullmatch(part)
        if not m:
            return None
        key, index = m.group(1), m.group(2)
        if not isinstance(current, dict) or key not in current:
            return None
        current = current[key]
        if index is not None:
            if not isinstance(current, list) or int(index) >= len(current):
                return None
            current = current[int(index)]
    return current


def usable(field: Any) -> bool:
    """A field can feed a deterministic check only if it was read clearly."""
    return (
        isinstance(field, dict)
        and field.get("status") == "present"
        and field.get("value") not in (None, "")
    )


def field_status(field: Any) -> str:
    if not isinstance(field, dict):
        return "missing"
    return field.get("status", "missing")


def evidence_from_field(document_id: str, path: str, field: Any, note: str | None = None) -> dict:
    source = field.get("source") if isinstance(field, dict) else None
    ev = {
        "document_id": (source or {}).get("document_id") or document_id,
        "document_role": "invoice",
        "page": (source or {}).get("page"),
        "field_path": path,
        "value_as_extracted": field.get("value") if isinstance(field, dict) else None,
        "raw_text": field.get("raw_text") if isinstance(field, dict) else None,
        "note": note,
    }
    return ev


def evidence_plain(document_id: str, role: str, path: str, value: Any, note: str | None = None) -> dict:
    return {
        "document_id": document_id,
        "document_role": role,
        "page": None,
        "field_path": path,
        "value_as_extracted": None if value is None else str(value),
        "raw_text": None,
        "note": note,
    }


def normalize_identifier(value: str | None) -> str:
    """Uppercase and strip everything except letters/digits (for tax IDs, PO numbers)."""
    if not value:
        return ""
    return re.sub(r"[^0-9A-Z]", "", value.upper())


def normalize_invoice_number(value: str | None) -> str:
    """Normalize invoice numbers for duplicate comparison.

    'SSS-2026-0101', 'sss 2026 0101' and 'SSS/2026/0101' all normalize to
    'SSS20260101'. Leading zeros are kept because 'INV-0101' and 'INV-101'
    may be different documents; that case is left to near-duplicate rules.
    """
    return normalize_identifier(value)


def normalize_name(value: str | None) -> str:
    if not value:
        return ""
    text = value.casefold()
    text = re.sub(r"[^\w\s]", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def bank_fingerprint(account: str | None) -> str | None:
    """One-way fingerprint so history never stores full account numbers."""
    norm = normalize_identifier(account)
    if not norm:
        return None
    return hashlib.sha256(norm.encode("utf-8")).hexdigest()[:16]


def mask_account(account: str | None) -> str | None:
    norm = normalize_identifier(account)
    if not norm:
        return None
    return "****" + norm[-4:]
