"""Loading and querying configuration (validation settings and tax rules)."""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path

from .decimal_math import parse_decimal

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG_DIR = PROJECT_ROOT / "config"


@dataclass(frozen=True)
class RateLookup:
    status: str  # "ok", "jurisdiction_not_configured", "no_jurisdiction", "no_rates_for_date"
    jurisdiction_status: str | None  # confirmed / unconfirmed / synthetic
    allowed_rates: tuple[Decimal, ...]


class Config:
    def __init__(self, validation: dict, tax_rules: dict):
        self.validation = validation
        self.tax_rules = tax_rules
        self.rounding_mode: str = validation["rounding_mode"]
        self.rounding_tolerance: Decimal = parse_decimal(validation["rounding_tolerance"])
        self.currency_places: dict[str, int] = validation["currency_decimal_places"]
        self.near_dup_days: int = validation["duplicate_detection"]["near_duplicate_window_days"]
        self.unusual_min_history: int = validation["unusual_amount"]["min_history"]
        self.unusual_factor: Decimal = parse_decimal(validation["unusual_amount"]["factor"])
        self.severity_overrides: dict[str, str] = validation.get("severity_overrides", {})

    @classmethod
    def load(cls, config_dir: Path | str | None = None) -> "Config":
        cdir = Path(config_dir) if config_dir else DEFAULT_CONFIG_DIR
        validation = json.loads((cdir / "validation-config.json").read_text(encoding="utf-8"))
        tax_rules = json.loads((cdir / "tax-rules.json").read_text(encoding="utf-8"))
        return cls(validation, tax_rules)

    def fingerprint(self) -> str:
        blob = json.dumps([self.validation, self.tax_rules], sort_keys=True).encode("utf-8")
        return hashlib.sha256(blob).hexdigest()[:16]

    def decimal_places(self, currency: str | None) -> int | None:
        if not currency:
            return None
        return self.currency_places.get(currency.upper())

    def severity(self, rule_code: str, default: str) -> str:
        return self.severity_overrides.get(rule_code, default)

    def lookup_rates(self, jurisdiction: str | None, on_date: date) -> RateLookup:
        if not jurisdiction:
            return RateLookup("no_jurisdiction", None, ())
        entry = self.tax_rules.get("jurisdictions", {}).get(jurisdiction)
        if entry is None:
            return RateLookup("jurisdiction_not_configured", None, ())
        rates = []
        for r in entry["rates"]:
            start = date.fromisoformat(r["valid_from"])
            end = date.fromisoformat(r["valid_to"]) if r.get("valid_to") else None
            if start <= on_date and (end is None or on_date <= end):
                rates.append(parse_decimal(r["rate"]))
        if not rates:
            return RateLookup("no_rates_for_date", entry["status"], ())
        return RateLookup("ok", entry["status"], tuple(rates))
