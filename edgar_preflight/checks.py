"""Inline-XBRL preflight checks.

Each check takes a parsed :class:`~edgar_preflight.ixbrl.IxbrlDocument` (plus a
small amount of filing metadata where relevant) and returns a list of
:class:`~edgar_preflight.findings.Finding`. Checks never raise on bad filing
data; they report it.

Rule references point at the source of truth for each check:
  * EFM   = SEC EDGAR Filer Manual (Volume II)
  * DQC_* = XBRL US Data Quality Committee rules (https://xbrl.us/data-rule/)
  * the accounting equation and unit checks are fundamental XBRL/GAAP invariants
"""
from __future__ import annotations

import datetime as _dt
import json
from functools import lru_cache
from pathlib import Path
from typing import Callable, Iterable, Optional

from edgar_preflight.findings import Finding, Severity
from edgar_preflight.ixbrl import IxbrlDocument

_DATA_DIR = Path(__file__).resolve().parent / "data"


@lru_cache(maxsize=1)
def _load_dqc_0015() -> tuple[frozenset[str], frozenset[str]]:
    """Load the curated non-negative concept subset and the rate-concept set."""
    data = json.loads((_DATA_DIR / "dqc_0015_nonneg_subset.json").read_text())
    return frozenset(data["concepts"]), frozenset(data["rate_concepts"])


def nonnegative_concepts() -> frozenset[str]:
    return _load_dqc_0015()[0]


def rate_concepts() -> frozenset[str]:
    return _load_dqc_0015()[1]


# ----------------------------------------------------------------------
# Check 1: dangling context / unit references
# ----------------------------------------------------------------------
def check_dangling_refs(doc: IxbrlDocument) -> list[Finding]:
    """Every fact's contextRef and (numeric) unitRef must resolve."""
    findings: list[Finding] = []
    for f in doc.facts:
        if f.context_ref is None or f.context_ref not in doc.contexts:
            findings.append(
                Finding(
                    id="IX-001-dangling-context",
                    severity=Severity.ERROR,
                    message=f"fact references context '{f.context_ref}' which is not defined",
                    concept=f.name,
                    context=f.context_ref,
                    rule_ref="EFM 6.5.x (context must be defined)",
                )
            )
        if f.is_numeric and (f.unit_ref is None or f.unit_ref not in doc.units):
            findings.append(
                Finding(
                    id="IX-001-dangling-unit",
                    severity=Severity.ERROR,
                    message=f"numeric fact references unit '{f.unit_ref}' which is not defined",
                    concept=f.name,
                    context=f.context_ref,
                    rule_ref="EFM 6.5.x (unit must be defined)",
                )
            )
    return findings


# ----------------------------------------------------------------------
# Check 2: DEI EntityCentralIndexKey == filing CIK
# ----------------------------------------------------------------------
def check_dei_cik(doc: IxbrlDocument, filing_cik: Optional[int]) -> list[Finding]:
    """dei:EntityCentralIndexKey must equal the filing's CIK."""
    reported = doc.first_text("dei:EntityCentralIndexKey")
    if reported is None:
        return [
            Finding(
                id="IX-002-cik-missing",
                severity=Severity.ERROR,
                message="dei:EntityCentralIndexKey is not present in the filing",
                concept="dei:EntityCentralIndexKey",
                rule_ref="EFM 6.5.20 (required DEI elements)",
            )
        ]
    if filing_cik is None:
        return [
            Finding(
                id="IX-002-cik-unverifiable",
                severity=Severity.WARN,
                message=(
                    f"dei:EntityCentralIndexKey={reported} present but no filing CIK "
                    "supplied to compare against"
                ),
                concept="dei:EntityCentralIndexKey",
                rule_ref="EFM 6.5.20",
            )
        ]
    try:
        reported_cik = int(reported)
    except ValueError:
        # A non-numeric EntityCentralIndexKey is bad filing data, and the
        # module contract is that checks report bad filing data, never raise.
        return [
            Finding(
                id="IX-002-cik-unparseable",
                severity=Severity.ERROR,
                message=(
                    f"dei:EntityCentralIndexKey='{reported}' is not a parseable "
                    "CIK integer"
                ),
                concept="dei:EntityCentralIndexKey",
                rule_ref="EFM 6.5.20",
            )
        ]
    if reported_cik != int(filing_cik):
        return [
            Finding(
                id="IX-002-cik-mismatch",
                severity=Severity.ERROR,
                message=(
                    f"dei:EntityCentralIndexKey={reported_cik} does not match filing "
                    f"CIK={int(filing_cik)}"
                ),
                concept="dei:EntityCentralIndexKey",
                rule_ref="EFM 6.5.20",
            )
        ]
    return []


# ----------------------------------------------------------------------
# Check 3: DocumentType matches the filing form type
# ----------------------------------------------------------------------
def check_document_type(doc: IxbrlDocument, filing_form: Optional[str]) -> list[Finding]:
    """dei:DocumentType must match the submission's form type."""
    reported = doc.first_text("dei:DocumentType")
    if reported is None:
        return [
            Finding(
                id="IX-003-doctype-missing",
                severity=Severity.ERROR,
                message="dei:DocumentType is not present in the filing",
                concept="dei:DocumentType",
                rule_ref="EFM 6.5.20",
            )
        ]
    if filing_form is None:
        return [
            Finding(
                id="IX-003-doctype-unverifiable",
                severity=Severity.WARN,
                message=f"dei:DocumentType={reported} present but no filing form supplied",
                concept="dei:DocumentType",
                rule_ref="EFM 6.5.20",
            )
        ]
    if reported.strip().upper() != filing_form.strip().upper():
        return [
            Finding(
                id="IX-003-doctype-mismatch",
                severity=Severity.ERROR,
                message=(
                    f"dei:DocumentType='{reported}' does not match filing form "
                    f"'{filing_form}'"
                ),
                concept="dei:DocumentType",
                rule_ref="EFM 6.5.20",
            )
        ]
    return []


# ----------------------------------------------------------------------
# Check 4: DocumentPeriodEndDate present and its context exists
# ----------------------------------------------------------------------
def check_period_end_date(doc: IxbrlDocument) -> list[Finding]:
    """dei:DocumentPeriodEndDate must be present, parseable, and contextualised."""
    facts = [f for f in doc.by_concept("dei:DocumentPeriodEndDate")]
    if not facts:
        return [
            Finding(
                id="IX-004-period-missing",
                severity=Severity.ERROR,
                message="dei:DocumentPeriodEndDate is not present in the filing",
                concept="dei:DocumentPeriodEndDate",
                rule_ref="EFM 6.5.20",
            )
        ]
    findings: list[Finding] = []
    fact = facts[0]
    if fact.context_ref not in doc.contexts:
        findings.append(
            Finding(
                id="IX-004-period-context-missing",
                severity=Severity.ERROR,
                message=(
                    f"dei:DocumentPeriodEndDate references context "
                    f"'{fact.context_ref}' which is not defined"
                ),
                concept="dei:DocumentPeriodEndDate",
                context=fact.context_ref,
                rule_ref="EFM 6.5.20",
            )
        )
    if _doc_period_end_date(doc) is None:
        findings.append(
            Finding(
                id="IX-004-period-unparseable",
                severity=Severity.WARN,
                message=(
                    f"dei:DocumentPeriodEndDate value '{fact.text_value}' could not be "
                    "parsed to an ISO date"
                ),
                concept="dei:DocumentPeriodEndDate",
                context=fact.context_ref,
                rule_ref="EFM 6.5.20",
            )
        )
    return findings


def _doc_period_end_date(doc: IxbrlDocument) -> Optional[_dt.date]:
    raw = doc.first_text("dei:DocumentPeriodEndDate")
    if not raw:
        return None
    try:
        return _dt.date.fromisoformat(raw)
    except ValueError:
        return None


# ----------------------------------------------------------------------
# Check 5: no context dated AFTER DocumentPeriodEndDate (DQC_0005)
# ----------------------------------------------------------------------
# DQC_0005 exempts a small set of DEI cover-page concepts that are legitimately
# dated after the period end (e.g. shares outstanding "as of" the filing date,
# the amendment/period markers themselves). A context used ONLY by these
# concepts is not a violation. See XBRL US DQC_0005 rule documentation.
_DQC_0005_EXEMPT_CONCEPTS = frozenset(
    {
        "dei:EntityCommonStockSharesOutstanding",
        "dei:DocumentPeriodEndDate",
        "dei:DocumentFiscalYearFocus",
        "dei:DocumentFiscalPeriodFocus",
        "dei:EntityFilerCategory",
        "dei:EntityWellKnownSeasonedIssuer",
        "dei:EntityVoluntaryFilers",
        "dei:EntityCurrentReportingStatus",
        "dei:EntityShellCompany",
        "dei:EntitySmallBusiness",
        "dei:EntityEmergingGrowthCompany",
        "dei:AmendmentFlag",
    }
)


def check_future_contexts(doc: IxbrlDocument) -> list[Finding]:
    """No reported context may end after the document period end date.

    Mirrors DQC_0005 'Context Dates After Period End Date'. A subsequent-events
    or forecast context dated after the period end is a common error. Following
    DQC_0005, contexts used ONLY by exempt DEI cover-page concepts (e.g.
    EntityCommonStockSharesOutstanding, which is reported as of the filing date)
    are not flagged.
    """
    period_end = _doc_period_end_date(doc)
    if period_end is None:
        return []  # cannot evaluate; check 4 already reports the missing date

    # map each used context to the set of concepts that reference it
    concepts_by_context: dict[str, set[str]] = {}
    for f in doc.facts:
        if f.context_ref:
            concepts_by_context.setdefault(f.context_ref, set()).add(f.name)

    findings: list[Finding] = []
    for cid in sorted(concepts_by_context):
        ctx = doc.contexts.get(cid)
        if ctx is None:
            continue  # dangling; check 1 handles it
        end = ctx.end_date
        if end is None or end <= period_end:
            continue
        # if every concept on this context is DQC_0005-exempt, skip it
        concepts = concepts_by_context[cid]
        if concepts and concepts <= _DQC_0005_EXEMPT_CONCEPTS:
            continue
        non_exempt = sorted(concepts - _DQC_0005_EXEMPT_CONCEPTS)
        findings.append(
            Finding(
                id="IX-005-future-context",
                severity=Severity.ERROR,
                message=(
                    f"context ends {end.isoformat()}, after DocumentPeriodEndDate "
                    f"{period_end.isoformat()}; non-exempt concepts: "
                    f"{', '.join(non_exempt[:5])}"
                ),
                context=cid,
                rule_ref="DQC_0005",
            )
        )
    return findings


# ----------------------------------------------------------------------
# Check 6: non-negative concepts reported negative (DQC_0015)
# ----------------------------------------------------------------------
def check_nonnegative(doc: IxbrlDocument) -> list[Finding]:
    """Concepts on the curated DQC_0015 subset must not be negative.

    Note: this uses a CURATED SUBSET of the official DQC_0015 element list (see
    data/dqc_0015_nonneg_subset.json). DQC_0015 carves out legitimate negatives
    via dimensional members (e.g. adjustment/elimination axes); to limit false
    positives we only flag facts whose context has no dimensions.
    """
    targets = nonnegative_concepts()
    findings: list[Finding] = []
    for f in doc.numeric_facts():
        if f.value is None or f.value >= 0:
            continue
        if f.local_name not in targets:
            continue
        ctx = doc.contexts.get(f.context_ref)
        if ctx is not None and ctx.dimensions:
            continue  # dimensional member may legitimately be negative
        findings.append(
            Finding(
                id="IX-006-negative-value",
                severity=Severity.ERROR,
                message=f"value {f.value:,.0f} is negative but concept is on the non-negative list",
                concept=f.name,
                context=f.context_ref,
                rule_ref="DQC_0015 (curated subset)",
            )
        )
    return findings


# ----------------------------------------------------------------------
# Check 7: accounting equation tie-out per context
# ----------------------------------------------------------------------
def check_accounting_equation(doc: IxbrlDocument, rel_tol: float = 1e-4) -> list[Finding]:
    """Assets == Liabilities + StockholdersEquity within rounding, per context.

    Falls back to Assets == LiabilitiesAndStockholdersEquity (the combined
    concept many filers, including Apple, report on the face of the balance
    sheet). Only undimensioned (consolidated) contexts are evaluated.
    """
    findings: list[Finding] = []
    evaluated = 0
    for cid, ctx in doc.contexts.items():
        if ctx.dimensions:
            continue
        assets = _value(doc, "us-gaap:Assets", cid)
        if assets is None:
            continue
        liab = _value(doc, "us-gaap:Liabilities", cid)
        equity = _value(doc, "us-gaap:StockholdersEquity", cid)
        combined = _value(doc, "us-gaap:LiabilitiesAndStockholdersEquity", cid)

        if liab is not None and equity is not None:
            rhs, rhs_label = liab + equity, "Liabilities+StockholdersEquity"
        elif combined is not None:
            rhs, rhs_label = combined, "LiabilitiesAndStockholdersEquity"
        else:
            continue

        evaluated += 1
        tol = max(1.0, abs(assets) * rel_tol)
        diff = assets - rhs
        if abs(diff) > tol:
            findings.append(
                Finding(
                    id="IX-007-accounting-equation",
                    severity=Severity.ERROR,
                    message=(
                        f"Assets {assets:,.0f} != {rhs_label} {rhs:,.0f} "
                        f"(diff {diff:,.0f}, tol {tol:,.0f})"
                    ),
                    concept="us-gaap:Assets",
                    context=cid,
                    rule_ref="Accounting equation (A = L + E)",
                )
            )
    if evaluated == 0:
        findings.append(
            Finding(
                id="IX-007-accounting-equation-skipped",
                severity=Severity.INFO,
                message="no consolidated context carried Assets and a liabilities+equity total",
                rule_ref="Accounting equation (A = L + E)",
            )
        )
    return findings


def _value(doc: IxbrlDocument, qname: str, context_ref: str) -> Optional[float]:
    for f in doc.facts:
        if f.name == qname and f.context_ref == context_ref and f.value is not None:
            return f.value
    return None


# ----------------------------------------------------------------------
# Check 8: unit appropriateness
# ----------------------------------------------------------------------
_PER_SHARE_HINTS = ("PerShare", "PerBasicShare", "PerDilutedShare")
_SHARE_CONCEPT_HINTS = ("SharesOutstanding", "SharesIssued", "SharesAuthorized")


def check_unit_appropriateness(doc: IxbrlDocument) -> list[Finding]:
    """Monetary -> iso4217 currency; share counts -> xbrli:shares; per-share -> divide.

    Uses concept-name heuristics (the precise mapping lives in the us-gaap
    taxonomy's item types; Arelle validates that fully). We flag clear mismatches
    only, to avoid false positives.
    """
    findings: list[Finding] = []
    for f in doc.numeric_facts():
        if f.unit_ref is None:
            continue  # dangling-unit handled by check 1
        unit = doc.units.get(f.unit_ref)
        if unit is None:
            continue
        local = f.local_name

        # per-share amounts should use a divide (currency / shares) unit
        if any(h in local for h in _PER_SHARE_HINTS):
            if not unit.is_divide:
                findings.append(
                    Finding(
                        id="IX-008-unit-per-share",
                        severity=Severity.WARN,
                        message=(
                            f"per-share concept uses unit '{f.unit_ref}' "
                            f"(measures={unit.measures}); expected a divide currency/shares unit"
                        ),
                        concept=f.name,
                        context=f.context_ref,
                        rule_ref="EFM 6.x unit consistency",
                    )
                )
            continue

        # explicit share-count concepts should be in xbrli:shares
        if any(h in local for h in _SHARE_CONCEPT_HINTS):
            if "xbrli:shares" not in unit.measures:
                findings.append(
                    Finding(
                        id="IX-008-unit-shares",
                        severity=Severity.WARN,
                        message=(
                            f"share-count concept uses unit '{f.unit_ref}' "
                            f"(measures={unit.measures}); expected xbrli:shares"
                        ),
                        concept=f.name,
                        context=f.context_ref,
                        rule_ref="EFM 6.x unit consistency",
                    )
                )
            continue

    return findings


# ----------------------------------------------------------------------
# Check 9: percentage / ratio range
# ----------------------------------------------------------------------
def check_rate_range(doc: IxbrlDocument) -> list[Finding]:
    """Rate concepts are decimals in us-gaap; a value far outside [-1, 1] is suspect.

    Catches the classic error of entering 21 (meaning 21%) where the taxonomy
    expects 0.21. We flag |value| > 1.5 for known rate concepts.
    """
    rates = rate_concepts()
    findings: list[Finding] = []
    for f in doc.numeric_facts():
        if f.value is None or f.local_name not in rates:
            continue
        if abs(f.value) > 1.5:
            findings.append(
                Finding(
                    id="IX-009-rate-out-of-range",
                    severity=Severity.WARN,
                    message=(
                        f"rate value {f.value} is outside the expected decimal range "
                        f"[-1, 1]; was it entered as a whole-number percent "
                        f"({f.value}% -> {f.value / 100})?"
                    ),
                    concept=f.name,
                    context=f.context_ref,
                    rule_ref="us-gaap percentItemType (decimal, not percent)",
                )
            )
    return findings


# ----------------------------------------------------------------------
# Check 10: scale sanity vs companyconcept history
# ----------------------------------------------------------------------
def check_scale_sanity(
    doc: IxbrlDocument,
    history_lookup: Optional[Callable[[str, str], Iterable[float]]] = None,
    concepts: Iterable[str] = ("us-gaap:Assets", "us-gaap:Liabilities"),
    factor: float = 100.0,
) -> list[Finding]:
    """Flag a value that is wildly off the same concept's historical magnitude.

    ``history_lookup(taxonomy, tag)`` should yield prior reported values for the
    company (e.g. from the companyconcept API). If a current value differs from
    the historical median by more than ``factor`` x (or 1/factor), that usually
    means a scale (10^n) error. If no history is available the check is a no-op
    INFO so the report is honest about what ran.
    """
    if history_lookup is None:
        return [
            Finding(
                id="IX-010-scale-no-history",
                severity=Severity.INFO,
                message="no companyconcept history supplied; scale-sanity check skipped",
                rule_ref="Scale plausibility vs filer history",
            )
        ]
    findings: list[Finding] = []
    for qname in concepts:
        taxonomy, _, tag = qname.partition(":")
        history = [h for h in history_lookup(taxonomy, tag) if h]
        if not history:
            continue
        median = sorted(history)[len(history) // 2]
        if median == 0:
            continue
        for f in doc.by_concept(qname):
            if f.value is None or f.value == 0:
                continue
            ratio = abs(f.value) / abs(median)
            if ratio > factor or ratio < 1.0 / factor:
                findings.append(
                    Finding(
                        id="IX-010-scale-anomaly",
                        severity=Severity.WARN,
                        message=(
                            f"value {f.value:,.0f} is {ratio:,.1f}x the historical median "
                            f"{median:,.0f}; possible scale (10^n) error"
                        ),
                        concept=f.name,
                        context=f.context_ref,
                        rule_ref="Scale plausibility vs filer history",
                    )
                )
    return findings


# ----------------------------------------------------------------------
# orchestration
# ----------------------------------------------------------------------
def run_ixbrl_checks(
    doc: IxbrlDocument,
    filing_cik: Optional[int] = None,
    filing_form: Optional[str] = None,
    history_lookup: Optional[Callable[[str, str], Iterable[float]]] = None,
) -> list[Finding]:
    """Run every inline-XBRL check and return the combined findings."""
    findings: list[Finding] = []
    findings += check_dangling_refs(doc)
    findings += check_dei_cik(doc, filing_cik)
    findings += check_document_type(doc, filing_form)
    findings += check_period_end_date(doc)
    findings += check_future_contexts(doc)
    findings += check_nonnegative(doc)
    findings += check_accounting_equation(doc)
    findings += check_unit_appropriateness(doc)
    findings += check_rate_range(doc)
    findings += check_scale_sanity(doc, history_lookup)
    return findings
