"""Builder that accumulates checks and findings into a verification result."""
from __future__ import annotations

from decimal import Decimal
from typing import Any

from .config import Config
from .decimal_math import to_str

SEVERITY_ORDER = ["CRITICAL", "HIGH", "MEDIUM", "LOW", "INFO"]

_CLASSIFICATION_BY_CATEGORY = {
    "MISMATCH": "confirmed_error",
    "POTENTIAL_RISK": "potential_risk",
    "MISSING_INFORMATION": "information_gap",
    "NEEDS_HUMAN_REVIEW": "information_gap",
}


def highest_severity(severities: list[str]) -> str | None:
    for level in SEVERITY_ORDER:
        if level in severities:
            return level
    return None


class ResultBuilder:
    def __init__(self, document_id: str, config: Config):
        self.document_id = document_id
        self.config = config
        self.checks: list[dict] = []
        self.findings: list[dict] = []
        self.limitations: list[str] = []
        self.uncertainty_notes: list[str] = []
        self._reported_inputs: set[str] = set()
        self._check_counter: dict[str, int] = {}

    # ------------------------------------------------------------------ checks
    def new_check_id(self, rule_code: str) -> str:
        n = self._check_counter.get(rule_code, 0) + 1
        self._check_counter[rule_code] = n
        return f"{rule_code}-{n}"

    def add_check(
        self,
        *,
        rule_code: str,
        agent: str,
        description: str,
        status: str,
        result_category: str,
        calculation: dict | None = None,
        evidence: list[dict] | None = None,
        not_performed_reason: str | None = None,
        check_id: str | None = None,
    ) -> dict:
        check = {
            "check_id": check_id or self.new_check_id(rule_code),
            "rule_code": rule_code,
            "agent": agent,
            "description": description,
            "status": status,
            "result_category": result_category,
            "not_performed_reason": not_performed_reason,
            "evidence": evidence or [],
            "finding_ids": [],
            "fact_check": {"verdict": "NOT_CHECKED", "notes": [], "checked_by": None},
        }
        if calculation is not None:
            check["calculation"] = calculation
        self.checks.append(check)
        return check

    def not_performed(self, *, rule_code: str, agent: str, description: str, reason: str) -> dict:
        return self.add_check(
            rule_code=rule_code,
            agent=agent,
            description=description,
            status="NOT_PERFORMED",
            result_category="NEEDS_HUMAN_REVIEW",
            not_performed_reason=reason,
        )

    # ---------------------------------------------------------------- findings
    def add_finding(
        self,
        *,
        rule_code: str,
        agent: str,
        category: str,
        severity: str,
        certainty: str,
        finding_type: str,
        title: str,
        explanation: str,
        evidence: list[dict],
        recommended_action: str,
        check: dict | None = None,
        calculation: dict | None = None,
        risk_category: str | None = None,
        classification: str | None = None,
        apply_override: bool = True,
    ) -> dict:
        if not evidence:
            raise ValueError(f"finding {rule_code} has no evidence; every finding must cite its source")
        if category == "POTENTIAL_RISK" and certainty == "CONFIRMED":
            raise ValueError("a POTENTIAL_RISK cannot have CONFIRMED certainty")
        if apply_override:
            severity = self.config.severity(rule_code, severity)
        if classification is None:
            classification = _CLASSIFICATION_BY_CATEGORY[category]
            if category == "POTENTIAL_RISK" and certainty in ("POSSIBLE", "UNVERIFIED"):
                classification = "unverified_suspicion"
            if category == "MISMATCH" and certainty != "CONFIRMED":
                classification = "potential_risk"
        finding_id = f"{self.document_id}-F{len(self.findings) + 1:03d}"
        finding = {
            "finding_id": finding_id,
            "check_id": check["check_id"] if check else None,
            "rule_code": rule_code,
            "agent": agent,
            "category": category,
            "risk_category": risk_category,
            "severity": severity,
            "certainty": certainty,
            "finding_type": finding_type,
            "classification": classification,
            "title": title,
            "explanation": explanation,
            "evidence": evidence,
            "recommended_action": recommended_action,
            "fact_check": {"verdict": "NOT_CHECKED", "notes": [], "checked_by": None},
        }
        if calculation is not None:
            finding["calculation"] = calculation
        self.findings.append(finding)
        if check is not None:
            check["finding_ids"].append(finding_id)
        return finding

    def report_unusable_input(self, *, agent: str, path: str, field: Any, evidence: dict, purpose: str) -> None:
        """Report a field that blocks a check, once per field path."""
        if path in self._reported_inputs:
            return
        self._reported_inputs.add(path)
        status = field.get("status") if isinstance(field, dict) else "missing"
        if status in (None, "missing"):
            category, title = "MISSING_INFORMATION", f"Missing value: {path}"
            expl = f"The field {path} is not present on the document, so {purpose} could not be performed."
        else:
            category, title = "NEEDS_HUMAN_REVIEW", f"Value not clearly readable: {path} ({status})"
            expl = (
                f"The field {path} was extracted with status '{status}'. It is not used for calculations "
                f"until a person confirms the value, so {purpose} was not performed."
            )
        self.add_finding(
            rule_code="INPUT_UNUSABLE",
            agent=agent,
            category=category,
            severity="MEDIUM",
            certainty="CONFIRMED" if category == "MISSING_INFORMATION" else "UNVERIFIED",
            finding_type="data_quality",
            title=title,
            explanation=expl,
            evidence=[evidence],
            recommended_action="Check the original document and enter or confirm the value manually; then re-run verification.",
        )

    # ------------------------------------------------------- numeric comparison
    def compare_amounts(
        self,
        *,
        rule_code: str,
        agent: str,
        description: str,
        computed: Decimal,
        stated: Decimal,
        calculation: dict,
        evidence: list[dict],
        fail_severity: str,
        title: str,
        explanation_prefix: str,
        recommended_action: str,
        finding_type: str = "arithmetic_error",
    ) -> dict:
        diff = stated - computed
        tol = self.config.rounding_tolerance
        calculation["stated"] = to_str(stated)
        calculation["difference"] = to_str(diff)
        calculation["tolerance"] = to_str(tol)
        if diff == 0:
            return self.add_check(
                rule_code=rule_code, agent=agent, description=description, status="PASSED",
                result_category="VERIFIED", calculation=calculation, evidence=evidence,
            )
        if abs(diff) <= tol:
            check = self.add_check(
                rule_code=rule_code, agent=agent, description=description, status="WARNING",
                result_category="MISMATCH", calculation=calculation, evidence=evidence,
            )
            self.add_finding(
                rule_code=rule_code, agent=agent, category="MISMATCH", severity="INFO",
                certainty="CONFIRMED", finding_type="rounding_difference",
                title=f"Rounding difference: {title}",
                explanation=(
                    f"{explanation_prefix} Stated {to_str(stated)}, recalculated {to_str(computed)}, "
                    f"difference {to_str(diff)} is within the configured rounding tolerance of {to_str(tol)}. "
                    "This usually comes from a different rounding order (per line vs per total)."
                ),
                evidence=evidence, check=check, calculation=calculation,
                recommended_action="No action unless company policy requires exact agreement; note the supplier's rounding method.",
                apply_override=False,
            )
            return check
        check = self.add_check(
            rule_code=rule_code, agent=agent, description=description, status="FAILED",
            result_category="MISMATCH", calculation=calculation, evidence=evidence,
        )
        self.add_finding(
            rule_code=rule_code, agent=agent, category="MISMATCH", severity=fail_severity,
            certainty="CONFIRMED", finding_type=finding_type, title=title,
            explanation=(
                f"{explanation_prefix} Stated {to_str(stated)}, recalculated {to_str(computed)}, "
                f"difference {to_str(diff)} (tolerance {to_str(tol)})."
            ),
            evidence=evidence, check=check, calculation=calculation,
            recommended_action=recommended_action,
        )
        return check
