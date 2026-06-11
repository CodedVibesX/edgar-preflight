"""Constructed N-PORT with seeded errors: assert every N-PORT check fires."""
from __future__ import annotations

import pytest

from edgar_preflight import nport
from edgar_preflight.findings import Severity
from edgar_preflight.gate import run_gate
from tests.fixtures import SEEDED_NPORT


@pytest.fixture(scope="module")
def doc():
    return nport.parse_nport(SEEDED_NPORT)


def _ids(findings):
    return {f.id for f in findings}


def test_parses(doc):
    assert doc.reg_name == "Seeded Test Trust"
    assert doc.net_assets == 1_000_000.0
    assert len(doc.holdings) == 3
    assert doc.holdings[0].isin == "US1111111111"
    assert doc.holdings[0].ticker == "GOOD"


def test_np001_missing_header(doc):
    findings = nport.check_nport_header(doc)
    assert "NP-001-missing-header-field" in _ids(findings)
    # specifically the omitted series LEI
    assert any(f.concept == "series_lei" for f in findings)


def test_np002_pct_sum_off(doc):
    findings = nport.check_nport_pct_sum(doc)
    assert "NP-002-pct-sum-off" in _ids(findings)  # 40+30+0.5 = 70.5%


def test_np003_reconciliation_runs(doc):
    findings = nport.check_nport_value_reconciliation(doc)
    assert "NP-003-value-reconciliation" in _ids(findings)
    # holdings sum 695000 vs total assets 1,000,000 -> large gap -> WARN
    assert findings[0].severity is Severity.WARN


def test_np004_missing_identifier(doc):
    findings = nport.check_nport_identifiers(doc)
    assert "NP-004-missing-identifier" in _ids(findings)
    assert any("Mystery Holdco" in (f.concept or "") for f in findings)


def test_np005_negative_holding(doc):
    findings = nport.check_nport_negative_values(doc)
    assert "NP-005-negative-holding-value" in _ids(findings)


def test_np005_missing_payoff_profile_is_exempt():
    """Pin the deliberate NP-005 exemption: a negative-value holding with NO
    payoffProfile produces no finding (missing profile = not confidently
    long). If this behavior ever changes it should be a conscious choice
    that updates this test, not an accident."""
    # Strip payoffProfile from the one negative holding. pctVal 0.5 is unique
    # to Bad Long Co in the seeded fixture, so the surgery is unambiguous.
    xml = SEEDED_NPORT.replace(
        "<pctVal>0.5</pctVal>\n        <payoffProfile>Long</payoffProfile>",
        "<pctVal>0.5</pctVal>",
    )
    assert xml != SEEDED_NPORT, "fixture anchor moved; fix the surgery above"
    doc = nport.parse_nport(xml)
    bad = next(h for h in doc.holdings if h.name == "Bad Long Co")
    assert bad.value_usd == -5000.00
    assert bad.payoff_profile is None
    findings = nport.check_nport_negative_values(doc)
    assert "NP-005-negative-holding-value" not in _ids(findings)


def test_gate_flags_errors(doc):
    findings = nport.run_nport_checks(doc)
    result = run_gate(findings, filing_kind="N-PORT")
    assert result.passed is False  # NP-001 and NP-005 are ERROR severity
    fired = _ids(findings)
    assert "NP-001-missing-header-field" in fired
    assert "NP-005-negative-holding-value" in fired
