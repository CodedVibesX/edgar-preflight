"""Form N-PORT (NPORT-P) parser and preflight checks.

NPORT-P is the SEC's monthly portfolio-holdings report for registered funds and
ETFs. IMPORTANT: NPORT-P is structured XML in the
``http://www.sec.gov/edgar/nport`` namespace -- it is NOT inline XBRL. The
parser and checks here are entirely separate from the iXBRL path.

Reference: Form N-PORT (https://www.sec.gov/files/formn-port.pdf).

Checks implemented:
  * required header fields present (registrant name, CIK, LEI; series name, id,
    LEI; report period end),
  * sum of holding percentages ~ 100% of net assets (within tolerance),
  * sum of holding USD values reconciles to total assets (within tolerance),
  * holdings missing identifiers (LEI / CUSIP / ISIN),
  * negative values where a holding value should be non-negative.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from lxml import etree

from edgar_preflight.findings import Finding, Severity

NPORT_NS = "http://www.sec.gov/edgar/nport"
NCOM_NS = "http://www.sec.gov/edgar/nportcommon"


@dataclass(frozen=True)
class Holding:
    """One portfolio holding (an ``invstOrSec`` element)."""

    name: Optional[str]
    lei: Optional[str]
    title: Optional[str]
    cusip: Optional[str]
    isin: Optional[str]
    ticker: Optional[str]
    balance: Optional[float]
    value_usd: Optional[float]
    pct_value: Optional[float]
    payoff_profile: Optional[str]
    asset_category: Optional[str]
    is_derivative: bool = False


@dataclass
class NportDocument:
    """Parsed NPORT-P filing: header metadata, fund totals, and holdings."""

    submission_type: Optional[str]
    reg_name: Optional[str]
    reg_cik: Optional[str]
    reg_lei: Optional[str]
    series_name: Optional[str]
    series_id: Optional[str]
    series_lei: Optional[str]
    rep_period_end: Optional[str]
    total_assets: Optional[float]
    total_liabilities: Optional[float]
    net_assets: Optional[float]
    holdings: list[Holding] = field(default_factory=list)


def _text(el: Optional[etree._Element]) -> Optional[str]:
    if el is None or el.text is None:
        return None
    s = el.text.strip()
    return s or None


def _float(el: Optional[etree._Element]) -> Optional[float]:
    s = _text(el)
    if s is None:
        return None
    try:
        return float(s)
    except ValueError:
        return None


def _attr(el: Optional[etree._Element], name: str) -> Optional[str]:
    if el is None:
        return None
    v = el.get(name)
    return v.strip() if v else None


def parse_nport(source) -> NportDocument:
    """Parse an NPORT-P XML document from a path, bytes, or raw string."""
    if isinstance(source, (bytes, bytearray)):
        root = etree.fromstring(bytes(source))
    elif isinstance(source, str) and source.lstrip().startswith("<"):
        root = etree.fromstring(source.encode("utf-8"))
    else:
        root = etree.parse(source).getroot()

    def find(path: str) -> Optional[etree._Element]:
        return root.find(path.format(ns=NPORT_NS))

    gen = find(".//{{{ns}}}genInfo")
    fund = find(".//{{{ns}}}fundInfo")
    header = find(".//{{{ns}}}headerData")

    holdings: list[Holding] = []
    for sec in root.iter(f"{{{NPORT_NS}}}invstOrSec"):
        ids = sec.find(f"{{{NPORT_NS}}}identifiers")
        isin = ticker = None
        if ids is not None:
            isin = _attr(ids.find(f"{{{NCOM_NS}}}isin"), "value") or _attr(
                ids.find(f"{{{NPORT_NS}}}isin"), "value"
            )
            ticker = _attr(ids.find(f"{{{NCOM_NS}}}ticker"), "value") or _attr(
                ids.find(f"{{{NPORT_NS}}}ticker"), "value"
            )
        holdings.append(
            Holding(
                name=_text(sec.find(f"{{{NPORT_NS}}}name")),
                lei=_text(sec.find(f"{{{NPORT_NS}}}lei")),
                title=_text(sec.find(f"{{{NPORT_NS}}}title")),
                cusip=_text(sec.find(f"{{{NPORT_NS}}}cusip")),
                isin=isin,
                ticker=ticker,
                balance=_float(sec.find(f"{{{NPORT_NS}}}balance")),
                value_usd=_float(sec.find(f"{{{NPORT_NS}}}valUSD")),
                pct_value=_float(sec.find(f"{{{NPORT_NS}}}pctVal")),
                payoff_profile=_text(sec.find(f"{{{NPORT_NS}}}payoffProfile")),
                asset_category=_text(sec.find(f"{{{NPORT_NS}}}assetCat")),
                is_derivative=(
                    sec.find(f".//{{{NPORT_NS}}}derivativeInfo") is not None
                    or _text(sec.find(f"{{{NPORT_NS}}}assetCat")) == "DE"
                ),
            )
        )

    def g(parent: Optional[etree._Element], tag: str) -> Optional[etree._Element]:
        return parent.find(f"{{{NPORT_NS}}}{tag}") if parent is not None else None

    return NportDocument(
        submission_type=_text(g(header, "submissionType")),
        reg_name=_text(g(gen, "regName")),
        reg_cik=_text(g(gen, "regCik")),
        reg_lei=_text(g(gen, "regLei")),
        series_name=_text(g(gen, "seriesName")),
        series_id=_text(g(gen, "seriesId")),
        series_lei=_text(g(gen, "seriesLei")),
        rep_period_end=_text(g(gen, "repPdDate")),
        total_assets=_float(g(fund, "totAssets")),
        total_liabilities=_float(g(fund, "totLiabs")),
        net_assets=_float(g(fund, "netAssets")),
        holdings=holdings,
    )


# ----------------------------------------------------------------------
# checks
# ----------------------------------------------------------------------
_REQUIRED_HEADER = (
    ("reg_name", "registrant name", "Item A.1"),
    ("reg_cik", "registrant CIK", "Item A.1"),
    ("reg_lei", "registrant LEI", "Item A.1.a"),
    ("series_name", "series name", "Item A.2"),
    ("series_id", "series id", "Item A.2"),
    ("series_lei", "series LEI", "Item A.2"),
    ("rep_period_end", "report period end date", "Item A.3"),
    ("net_assets", "net assets", "Item B.1"),
    ("total_assets", "total assets", "Item B.1"),
)


def check_nport_header(doc: NportDocument) -> list[Finding]:
    """Required N-PORT header / general-information fields must be present."""
    findings: list[Finding] = []
    for attr, label, item in _REQUIRED_HEADER:
        if getattr(doc, attr) in (None, ""):
            findings.append(
                Finding(
                    id="NP-001-missing-header-field",
                    severity=Severity.ERROR,
                    message=f"required header field '{label}' is missing",
                    concept=attr,
                    rule_ref=f"Form N-PORT {item}",
                )
            )
    return findings


def check_nport_pct_sum(doc: NportDocument, tol_pct: float = 1.0) -> list[Finding]:
    """Sum of holding pctVal should be ~100% of net assets (within tolerance).

    N-PORT pctVal is "percentage value, based on net asset value". The total can
    legitimately exceed or fall short of 100 due to payables/receivables and
    cash held outside ``invstOrSec``, so the tolerance is a few percent and the
    finding is a WARN, not a hard ERROR.
    """
    pcts = [h.pct_value for h in doc.holdings if h.pct_value is not None]
    if not pcts:
        return [
            Finding(
                id="NP-002-no-percentages",
                severity=Severity.WARN,
                message="no holding carried a pctVal; percentage-sum check skipped",
                rule_ref="Form N-PORT Item C.2",
            )
        ]
    total = sum(pcts)
    if abs(total - 100.0) > tol_pct:
        return [
            Finding(
                id="NP-002-pct-sum-off",
                severity=Severity.WARN,
                message=(
                    f"sum of holding pctVal = {total:.4f}%, more than {tol_pct}% away "
                    f"from 100% across {len(pcts)} holdings"
                ),
                rule_ref="Form N-PORT Item C.2",
            )
        ]
    return [
        Finding(
            id="NP-002-pct-sum-ok",
            severity=Severity.INFO,
            message=f"sum of holding pctVal = {total:.4f}% across {len(pcts)} holdings (~100%)",
            rule_ref="Form N-PORT Item C.2",
        )
    ]


def check_nport_value_reconciliation(
    doc: NportDocument, rel_tol: float = 0.01
) -> list[Finding]:
    """Sum of holding valUSD should reconcile to total assets within tolerance.

    Holdings (long, non-derivative securities) sum to roughly total assets;
    small differences arise from cash and other assets reported outside
    ``invstOrSec``. We compare to total assets (the closest aggregate) and warn
    if the gap exceeds ``rel_tol`` of net assets.
    """
    vals = [h.value_usd for h in doc.holdings if h.value_usd is not None]
    if not vals or doc.total_assets is None or doc.net_assets is None:
        return [
            Finding(
                id="NP-003-recon-skipped",
                severity=Severity.WARN,
                message="missing holding values or fund totals; value reconciliation skipped",
                rule_ref="Form N-PORT Item B.1 / C.1",
            )
        ]
    holdings_sum = sum(vals)
    gap = holdings_sum - doc.total_assets
    tol = abs(doc.net_assets) * rel_tol
    severity = Severity.INFO if abs(gap) <= tol else Severity.WARN
    return [
        Finding(
            id="NP-003-value-reconciliation",
            severity=severity,
            message=(
                f"sum of holding valUSD = {holdings_sum:,.2f}; total assets = "
                f"{doc.total_assets:,.2f}; gap {gap:,.2f} "
                f"({abs(gap) / abs(doc.net_assets) * 100:.3f}% of net assets, tol {rel_tol * 100:.2f}%)"
            ),
            rule_ref="Form N-PORT Item B.1 / C.1",
        )
    ]


def check_nport_identifiers(doc: NportDocument) -> list[Finding]:
    """Each holding should carry at least one standard identifier.

    A holding with no LEI, CUSIP, or ISIN cannot be reliably resolved. (Funds
    may legitimately report "N/A" for instruments without a CUSIP, so this is a
    WARN per holding rather than an ERROR.)
    """
    findings: list[Finding] = []
    for h in doc.holdings:
        has_lei = bool(h.lei)
        has_cusip = bool(h.cusip) and h.cusip.upper() not in ("N/A", "NA", "000000000")
        has_isin = bool(h.isin) and h.isin.upper() not in ("N/A", "NA")
        if not (has_lei or has_cusip or has_isin):
            findings.append(
                Finding(
                    id="NP-004-missing-identifier",
                    severity=Severity.WARN,
                    message=f"holding '{h.name or h.title}' has no LEI, CUSIP, or ISIN",
                    concept=h.name or h.title,
                    rule_ref="Form N-PORT Item C.1",
                )
            )
    return findings


def check_nport_negative_values(doc: NportDocument) -> list[Finding]:
    """Fund-level total/net assets must be non-negative; flag negative holding
    market values for positions explicitly marked Long.

    A long position's reported USD value should not be negative; short positions
    (payoffProfile = 'Short') legitimately carry negative values, so those are
    excluded. So are holdings with a missing or N/A payoffProfile; see the
    comment below on why that exemption is deliberate.
    """
    findings: list[Finding] = []
    if doc.total_assets is not None and doc.total_assets < 0:
        findings.append(
            Finding(
                id="NP-005-negative-total-assets",
                severity=Severity.ERROR,
                message=f"total assets is negative ({doc.total_assets:,.2f})",
                concept="total_assets",
                rule_ref="Form N-PORT Item B.1",
            )
        )
    if doc.net_assets is not None and doc.net_assets < 0:
        findings.append(
            Finding(
                id="NP-005-negative-net-assets",
                severity=Severity.ERROR,
                message=f"net assets is negative ({doc.net_assets:,.2f})",
                concept="net_assets",
                rule_ref="Form N-PORT Item B.1",
            )
        )
    for h in doc.holdings:
        if h.value_usd is None or h.value_usd >= 0:
            continue
        # Derivatives (assetCat == DE / a derivativeInfo block) and explicit
        # short positions legitimately carry negative market values; a total
        # return swap, for example, can be a net liability. A missing or N/A
        # payoffProfile is exempted the same way, deliberately: without an
        # explicit "Long" we are not confident the position is long, and a
        # false ERROR that blocks a lawful filing costs more than a miss
        # here. Net effect: only a holding explicitly marked Long can fire
        # this check. Pinned by test_np005_missing_payoff_profile_is_exempt.
        if h.is_derivative:
            continue
        if (h.payoff_profile or "").strip().lower() in ("short", "n/a", ""):
            continue
        findings.append(
            Finding(
                id="NP-005-negative-holding-value",
                severity=Severity.ERROR,
                message=(
                    f"long holding '{h.name or h.title}' has negative value "
                    f"{h.value_usd:,.2f}"
                ),
                concept=h.name or h.title,
                rule_ref="Form N-PORT Item C.1",
            )
        )
    return findings


def run_nport_checks(doc: NportDocument) -> list[Finding]:
    """Run every N-PORT check and return the combined findings."""
    findings: list[Finding] = []
    findings += check_nport_header(doc)
    findings += check_nport_pct_sum(doc)
    findings += check_nport_value_reconciliation(doc)
    findings += check_nport_identifiers(doc)
    findings += check_nport_negative_values(doc)
    return findings
