"""Real Corgi ETF Trust I NPORT-P: parses, reconciliation runs, values pinned.

Network-dependent. Run with: pytest -m network
Skips automatically if SEC is unreachable.

These tests pin the ACTUAL parsed values of a specific live accession (the
Founder-Led equity ETF NPORT-P, accession 0000894189-26-016740, period
2026-03-31) -- real reconciliation numbers and a real parsed security
identifier -- not merely that a check produced output. Float comparisons use
tolerances so they stay stable across insignificant rounding differences while
still catching a regression that changes the numbers materially.
"""
from __future__ import annotations

import pytest

from edgar_preflight import nport
from edgar_preflight.fetch import EdgarClient
from edgar_preflight.findings import Severity

pytestmark = pytest.mark.network

CORGI_NPORT_XML = (
    "https://www.sec.gov/Archives/edgar/data/2078265/"
    "000089418926016740/primary_doc.xml"
)


@pytest.fixture(scope="module")
def doc():
    client = EdgarClient()
    try:
        raw = client.get_bytes(CORGI_NPORT_XML)
    except RuntimeError as exc:
        pytest.skip(f"SEC unreachable: {exc}")
    return nport.parse_nport(raw)


def test_header_parsed(doc):
    assert doc.reg_name == "Corgi ETF Trust I"
    assert doc.reg_cik == "0002078265"
    assert doc.reg_lei == "529900HSQC73ZP7RGT16"  # registrant LEI, exact
    assert doc.series_name == "Founder-Led ETF"
    assert doc.series_id == "S000096625"
    assert doc.rep_period_end == "2026-03-31"
    # Fund totals, pinned to the dollar (cents) of this accession.
    assert doc.total_assets == pytest.approx(22_344_286.44, abs=0.01)
    assert doc.net_assets == pytest.approx(22_334_109.76, abs=0.01)
    assert len(doc.holdings) == 51, "expected 51 real holdings in this accession"


def test_header_check_passes(doc):
    findings = nport.check_nport_header(doc)
    errors = [f for f in findings if f.severity is Severity.ERROR]
    assert not errors, f"real filing header should be complete, got {errors}"


def test_real_security_identifier_parsed(doc):
    """A real holding's bare <isin>/<ticker> (default nport namespace) parses.

    Corgi's live filings carry identifiers as ``<isin value=.../>`` under the
    default ``http://www.sec.gov/edgar/nport`` namespace -- NOT the ``ncom:``
    prefix some constructed fixtures use. This pins an ACTUAL identifier value
    from the filing, proving the real-data parse path (the NPORT_NS branch in
    parse_nport) fires.
    """
    by_ticker = {h.ticker: h for h in doc.holdings if h.ticker}
    # Airbnb is a real long equity position in this accession.
    assert "ABNB" in by_ticker, "expected Airbnb (ABNB) among parsed holdings"
    abnb = by_ticker["ABNB"]
    assert abnb.isin == "US0090661010"  # exact, real ISIN from the filing
    assert abnb.cusip == "009066101"
    assert abnb.name == "Airbnb Inc"
    # ISINs are 12 alphanumerics; sanity-check a few more real ones parsed.
    real_isins = {h.isin for h in doc.holdings if h.isin}
    assert "US03831W1080" in real_isins  # AppLovin (APP)
    assert "US79466L3024" in real_isins  # Salesforce (CRM)
    for isin in real_isins:
        assert len(isin) == 12 and isin.isalnum()


def test_pct_sum_near_100(doc):
    findings = nport.check_nport_pct_sum(doc)
    assert findings
    f = findings[0]
    assert "pctVal" in f.message
    # This accession's pctVal sum is ~100.0337% -> within the 1% tolerance,
    # so the check passes as INFO ("pct-sum-ok"), not a WARN.
    assert f.id == "NP-002-pct-sum-ok"
    assert f.severity is Severity.INFO
    pct_sum = sum(h.pct_value for h in doc.holdings if h.pct_value is not None)
    assert pct_sum == pytest.approx(100.0337, abs=0.01)


def test_value_reconciliation_runs(doc):
    findings = nport.check_nport_value_reconciliation(doc)
    assert findings and findings[0].id == "NP-003-value-reconciliation"
    f = findings[0]
    # Holdings reconcile to total assets within tolerance (0.012% of NAV) -> INFO.
    assert f.severity is Severity.INFO
    holdings_sum = sum(h.value_usd for h in doc.holdings if h.value_usd is not None)
    gap = holdings_sum - doc.total_assets
    # Real numbers for this accession: sum valUSD 22,341,646.26, total assets
    # 22,344,286.44, gap ~ -2,640.18 (cash/other assets outside invstOrSec).
    assert holdings_sum == pytest.approx(22_341_646.26, abs=0.01)
    assert gap == pytest.approx(-2_640.18, abs=1.0)
    assert abs(gap) <= abs(doc.net_assets) * 0.01  # within the 1% rel tolerance


def test_no_negative_fund_totals(doc):
    findings = nport.check_nport_negative_values(doc)
    # NOTE the parentheses: this is the precedence the test intends -- a fatal
    # finding is one whose id starts with the negative-fund-total prefix AND
    # concerns either total or net assets. Without the parens, Python's `and`
    # binds tighter than `or`, so the expression would also match ANY id that
    # merely contains "net" (e.g. a hypothetical net-value holding finding),
    # silently broadening the assertion.
    fatal = [
        f
        for f in findings
        if f.id.startswith("NP-005-negative-") and ("total" in f.id or "net" in f.id)
    ]
    assert not fatal, "real fund should not report negative total/net assets"
    # Positively assert the real totals are non-negative (the thing we care about).
    assert doc.total_assets is not None and doc.total_assets > 0
    assert doc.net_assets is not None and doc.net_assets > 0
