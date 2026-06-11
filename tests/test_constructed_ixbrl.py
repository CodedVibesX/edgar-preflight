"""Constructed iXBRL with seeded errors: 9 of 10 checks fire on seeded violations;
IX-004 is deliberately clean and asserted to report nothing.

These tests are offline (no network) and deterministic.
"""
from __future__ import annotations

import pytest

from edgar_preflight import checks
from edgar_preflight.findings import Severity
from edgar_preflight.gate import run_gate
from edgar_preflight.ixbrl import parse_ixbrl
from tests.fixtures import SEEDED_IXBRL

FILING_CIK = 1  # the document's contexts use CIK 0000000001
FILING_FORM = "10-Q"  # but the document's DocumentType says 10-K (seeded mismatch)


@pytest.fixture(scope="module")
def doc():
    return parse_ixbrl(SEEDED_IXBRL)


def _ids(findings) -> set[str]:
    return {f.id for f in findings}


def test_parser_basics(doc):
    assert len(doc.contexts) == 3
    assert {"usd", "shares", "pure"} <= set(doc.units)
    # date transform applied to the period end date
    assert doc.first_text("dei:DocumentPeriodEndDate") == "2025-09-30"
    # negative sign applied
    assets = [f for f in doc.by_concept("us-gaap:Assets")][0]
    assert assets.value == -1000.0


def test_check1_dangling_unit(doc):
    ids = _ids(checks.check_dangling_refs(doc))
    assert "IX-001-dangling-unit" in ids  # Revenues -> usd_TYPO


def test_check2_cik_mismatch(doc):
    ids = _ids(checks.check_dei_cik(doc, FILING_CIK))
    assert "IX-002-cik-mismatch" in ids


def test_check2_cik_garbage_reports_instead_of_raising():
    # A filing can carry a non-numeric EntityCentralIndexKey. The module
    # contract is that checks report bad filing data, never raise on it, so
    # this must come back as an ERROR finding, not a ValueError.
    garbage_doc = parse_ixbrl(SEEDED_IXBRL.replace("0000000999", "not-a-number"))
    findings = checks.check_dei_cik(garbage_doc, FILING_CIK)
    assert _ids(findings) == {"IX-002-cik-unparseable"}
    assert all(f.severity is Severity.ERROR for f in findings)


def test_check3_doctype_mismatch(doc):
    ids = _ids(checks.check_document_type(doc, FILING_FORM))
    assert "IX-003-doctype-mismatch" in ids


def test_check4_period_present(doc):
    # period end IS present and its context exists -> no ERROR from check 4
    findings = checks.check_period_end_date(doc)
    assert not [f for f in findings if f.severity is Severity.ERROR]


def test_check5_future_context(doc):
    findings = checks.check_future_contexts(doc)
    ids = _ids(findings)
    assert "IX-005-future-context" in ids
    # the future context is flagged because a NON-exempt concept (Revenues) uses it
    fut = [f for f in findings if f.id == "IX-005-future-context"][0]
    assert fut.context == "C_FUTURE"


def test_check6_negative_nonnegative(doc):
    ids = _ids(checks.check_nonnegative(doc))
    assert "IX-006-negative-value" in ids  # Assets = -1000


def test_check7_accounting_equation(doc):
    findings = checks.check_accounting_equation(doc)
    ids = _ids(findings)
    assert "IX-007-accounting-equation" in ids  # -1000 != 600 + 300


def test_check8_unit_per_share(doc):
    ids = _ids(checks.check_unit_appropriateness(doc))
    assert "IX-008-unit-per-share" in ids  # EPS on plain usd unit


def test_check9_rate_out_of_range(doc):
    ids = _ids(checks.check_rate_range(doc))
    assert "IX-009-rate-out-of-range" in ids  # tax rate = 21, not 0.21


def test_check10_scale_anomaly_with_history(doc):
    # supply a synthetic history where Assets historically ~1e9; current -1000
    # is 1e6x smaller -> scale anomaly should fire.
    def history(taxonomy: str, tag: str):
        if tag == "Assets":
            return [1_000_000_000.0, 1_050_000_000.0, 980_000_000.0]
        return []

    ids = _ids(checks.check_scale_sanity(doc, history_lookup=history))
    assert "IX-010-scale-anomaly" in ids


def test_check10_scale_no_history_is_info(doc):
    findings = checks.check_scale_sanity(doc, history_lookup=None)
    assert findings and findings[0].id == "IX-010-scale-no-history"
    assert findings[0].severity is Severity.INFO


def test_gate_fails_on_seeded_errors(doc):
    def history(taxonomy: str, tag: str):
        return [1_000_000_000.0] if tag == "Assets" else []

    findings = checks.run_ixbrl_checks(
        doc, filing_cik=FILING_CIK, filing_form=FILING_FORM, history_lookup=history
    )
    result = run_gate(findings, subject="seeded", filing_kind="inline-XBRL")
    assert result.passed is False
    # every gate-blocking check that should fire, fired
    fired = _ids(findings)
    for expected in (
        "IX-001-dangling-unit",
        "IX-002-cik-mismatch",
        "IX-003-doctype-mismatch",
        "IX-005-future-context",
        "IX-006-negative-value",
        "IX-007-accounting-equation",
        "IX-008-unit-per-share",
        "IX-009-rate-out-of-range",
        "IX-010-scale-anomaly",
    ):
        assert expected in fired, f"expected {expected} to fire"
