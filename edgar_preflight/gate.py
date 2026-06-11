"""The preflight gate: aggregate findings and decide PASS / FAIL.

The gate is the product surface. It takes the findings from the applicable
checks, decides PASS/FAIL (FAIL if any ERROR is present), and renders a clean
human-readable report. This mirrors a CI preflight pattern: run the checks,
then block bad output before it ships.
"""
from __future__ import annotations

from edgar_preflight.findings import Finding, GateResult, Severity


def run_gate(
    findings: list[Finding],
    subject: str = "",
    filing_kind: str = "",
) -> GateResult:
    """Aggregate findings into a GateResult. FAIL iff any ERROR is present."""
    passed = not any(f.severity is Severity.ERROR for f in findings)
    return GateResult(
        passed=passed,
        findings=list(findings),
        subject=subject,
        filing_kind=filing_kind,
    )


_BAR = "=" * 72
_THIN = "-" * 72


def format_report(result: GateResult, show_info: bool = True) -> str:
    """Render a GateResult as a readable text report."""
    lines: list[str] = []
    lines.append(_BAR)
    lines.append("EDGAR PREFLIGHT GATE")
    if result.subject:
        lines.append(f"  subject : {result.subject}")
    if result.filing_kind:
        lines.append(f"  kind    : {result.filing_kind}")
    lines.append(_BAR)

    verdict = "PASS" if result.passed else "FAIL"
    lines.append(
        f"VERDICT : {verdict}   "
        f"({len(result.errors)} error, {len(result.warnings)} warn, "
        f"{len(result.infos)} info)"
    )
    lines.append(_THIN)

    def emit(title: str, items: list[Finding]) -> None:
        if not items:
            return
        lines.append(f"{title} ({len(items)}):")
        for f in items:
            ref = f" [{f.rule_ref}]" if f.rule_ref else ""
            loc = []
            if f.concept:
                loc.append(f"concept={f.concept}")
            if f.context:
                loc.append(f"context={f.context}")
            loc_s = ("  " + " ".join(loc)) if loc else ""
            lines.append(f"  - {f.id}{ref}")
            lines.append(f"      {f.message}{loc_s}")
        lines.append("")

    emit("ERRORS (gate-blocking)", result.errors)
    emit("WARNINGS", result.warnings)
    if show_info:
        emit("INFO", result.infos)

    if not result.findings:
        lines.append("no findings.")
    lines.append(_BAR)
    return "\n".join(lines)


def merge_gate(*results: GateResult) -> GateResult:
    """Combine several GateResults (e.g. iXBRL + N-PORT) into one verdict."""
    findings: list[Finding] = []
    subjects: list[str] = []
    kinds: list[str] = []
    for r in results:
        findings.extend(r.findings)
        if r.subject:
            subjects.append(r.subject)
        if r.filing_kind:
            kinds.append(r.filing_kind)
    return run_gate(
        findings,
        subject="; ".join(subjects),
        filing_kind="+".join(dict.fromkeys(kinds)),
    )
