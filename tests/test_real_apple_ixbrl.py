"""Real Apple 10-Q inline-XBRL: parses, ties out, gate passes.

Network-dependent. Run with: pytest -m network
Skips automatically if SEC is unreachable.
"""
from __future__ import annotations

import pytest

from edgar_preflight import checks
from edgar_preflight.fetch import EdgarClient
from edgar_preflight.findings import Severity
from edgar_preflight.gate import run_gate
from edgar_preflight.ixbrl import parse_ixbrl

pytestmark = pytest.mark.network

APPLE_CIK = 320193
APPLE_10Q_URL = (
    "https://www.sec.gov/Archives/edgar/data/320193/"
    "000032019326000013/aapl-20260328.htm"
)


@pytest.fixture(scope="module")
def doc():
    client = EdgarClient()
    try:
        raw = client.get_bytes(APPLE_10Q_URL)
    except RuntimeError as exc:
        pytest.skip(f"SEC unreachable: {exc}")
    return parse_ixbrl(raw)


def test_parses_expected_shape(doc):
    assert len(doc.numeric_facts()) > 500
    assert "usd" in doc.units
    # the per-share divide unit exists and is parsed as a divide
    divide_units = [u for u in doc.units.values() if u.is_divide]
    assert divide_units, "expected at least one divide (per-share) unit"


def test_dei_matches_filing(doc):
    assert doc.first_text("dei:EntityCentralIndexKey") == "0000320193"
    assert doc.first_text("dei:DocumentType") == "10-Q"
    # date transform from "March 28, 2026" to ISO
    assert doc.first_text("dei:DocumentPeriodEndDate") == "2026-03-28"


def test_accounting_equation_ties(doc):
    findings = checks.check_accounting_equation(doc)
    errors = [f for f in findings if f.severity is Severity.ERROR]
    assert not errors, f"balance sheet should tie out, got {errors}"


def test_no_dangling_refs(doc):
    findings = checks.check_dangling_refs(doc)
    assert not findings, f"all refs should resolve, got {findings[:3]}"


def test_gate_passes_on_real_filing(doc):
    findings = checks.run_ixbrl_checks(
        doc, filing_cik=APPLE_CIK, filing_form="10-Q"
    )
    result = run_gate(findings, subject=APPLE_10Q_URL, filing_kind="inline-XBRL")
    assert result.passed, f"real accepted filing should pass; errors={result.errors}"
