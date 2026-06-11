"""Structured result types shared across all checks.

A check never raises on bad *filing* data; it returns zero or more `Finding`s.
It may raise only on a genuine programming error. The gate collects findings
and decides PASS/FAIL purely on severity.
"""
from __future__ import annotations

import enum
from dataclasses import dataclass, field
from typing import Optional


class Severity(enum.Enum):
    """Severity of a finding. ERROR fails the gate; WARN does not."""

    ERROR = "ERROR"
    WARN = "WARN"
    INFO = "INFO"

    def __str__(self) -> str:  # nicer report output
        return self.value


@dataclass(frozen=True)
class Finding:
    """One result from one check.

    Attributes:
        id: stable machine id for the rule, e.g. ``"IX-005-future-context"``.
        severity: ERROR / WARN / INFO.
        message: human-readable description of what was found.
        concept: the XBRL concept / N-PORT field the finding is about, if any.
        context: the XBRL contextRef (or holding identifier) involved, if any.
        rule_ref: external rule this maps to, e.g. ``"DQC_0005"`` or an EFM /
            Form N-PORT citation. Lets a reviewer trace every check to a source.
    """

    id: str
    severity: Severity
    message: str
    concept: Optional[str] = None
    context: Optional[str] = None
    rule_ref: Optional[str] = None

    def __str__(self) -> str:
        loc = ""
        if self.concept:
            loc += f" concept={self.concept}"
        if self.context:
            loc += f" context={self.context}"
        ref = f" [{self.rule_ref}]" if self.rule_ref else ""
        return f"[{self.severity}] {self.id}{ref}: {self.message}{loc}"


@dataclass
class GateResult:
    """Aggregated outcome of running a set of checks against one filing."""

    passed: bool
    findings: list[Finding] = field(default_factory=list)
    subject: str = ""  # what was checked, e.g. a URL or CIK
    filing_kind: str = ""  # "inline-XBRL" or "N-PORT"

    @property
    def errors(self) -> list[Finding]:
        return [f for f in self.findings if f.severity is Severity.ERROR]

    @property
    def warnings(self) -> list[Finding]:
        return [f for f in self.findings if f.severity is Severity.WARN]

    @property
    def infos(self) -> list[Finding]:
        return [f for f in self.findings if f.severity is Severity.INFO]
