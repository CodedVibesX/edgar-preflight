"""edgar-preflight: a preflight validation gate for SEC EDGAR filings.

The package pulls real filings from EDGAR and runs a battery of structural and
data-quality checks (inline-XBRL for operating-company financial statements,
XML for fund N-PORT portfolio reports) before a filing is submitted. The goal
mirrors a CI "preflight gate": run the checks, aggregate findings, and block
bad output before it ships.

Public surface:
    Finding, Severity            -- the structured result of a single check
    EdgarClient                  -- rate-limited EDGAR HTTP client
    parse_ixbrl                  -- inline-XBRL parser (Facts/Contexts/Units)
    run_ixbrl_checks             -- all inline-XBRL checks
    parse_nport, run_nport_checks-- N-PORT parser + checks
    run_gate                     -- aggregate findings into a PASS/FAIL gate
"""
from edgar_preflight.findings import Finding, Severity, GateResult
from edgar_preflight.fetch import EdgarClient, USER_AGENT
from edgar_preflight.ixbrl import parse_ixbrl, Fact, Context, Unit, IxbrlDocument
from edgar_preflight.checks import run_ixbrl_checks
from edgar_preflight.nport import parse_nport, run_nport_checks, NportDocument
from edgar_preflight.gate import run_gate, format_report

__all__ = [
    "Finding",
    "Severity",
    "GateResult",
    "EdgarClient",
    "USER_AGENT",
    "parse_ixbrl",
    "Fact",
    "Context",
    "Unit",
    "IxbrlDocument",
    "run_ixbrl_checks",
    "parse_nport",
    "run_nport_checks",
    "NportDocument",
    "run_gate",
    "format_report",
]

__version__ = "0.1.0"
