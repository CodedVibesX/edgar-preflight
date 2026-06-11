#!/usr/bin/env python3
"""Demo: run the preflight gate against REAL filings and print the reports.

Runs four scenarios against live EDGAR data:
  1. Apple 10-Q inline-XBRL (expected PASS; balance sheet ties to the dollar).
  2. A constructed iXBRL with seeded errors (expected FAIL; 9 of 10 checks fire,
     IX-004 stays clean by design).
  3. Corgi ETF Trust I "Founder-Led ETF" NPORT-P (expected PASS; ~100% / reconciles).
  4. Corgi ETF Trust I "Founder-Led 2x Daily ETF" NPORT-P (a leveraged/derivative
     fund; expected PASS with informative WARNINGs).

With --oracle, also runs the Arelle independent oracle on the Apple filing.

Usage:
    python scripts/demo.py            # gates only
    python scripts/demo.py --oracle   # also run the Arelle oracle (slower)
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from edgar_preflight.checks import run_ixbrl_checks
from edgar_preflight.fetch import EdgarClient
from edgar_preflight.gate import format_report, run_gate
from edgar_preflight.ixbrl import parse_ixbrl
from edgar_preflight.nport import parse_nport, run_nport_checks
from tests.fixtures import SEEDED_IXBRL

APPLE_CIK = 320193
APPLE_10Q = (
    "https://www.sec.gov/Archives/edgar/data/320193/"
    "000032019326000013/aapl-20260328.htm"
)
CORGI_CIK = 2078265
CORGI_NPORT_EQUITY = (
    "https://www.sec.gov/Archives/edgar/data/2078265/"
    "000089418926016740/primary_doc.xml"
)
CORGI_NPORT_LEVERAGED = (
    "https://www.sec.gov/Archives/edgar/data/2078265/"
    "000089418926016739/primary_doc.xml"
)


def banner(text: str) -> None:
    print("\n" + "#" * 72)
    print("# " + text)
    print("#" * 72)


def demo_apple(client: EdgarClient, use_oracle: bool) -> None:
    banner("SCENARIO 1: REAL Apple 10-Q (inline-XBRL) -- expect PASS")
    raw = client.get_bytes(APPLE_10Q)
    doc = parse_ixbrl(raw)
    print(
        f"parsed {len(doc.facts)} facts "
        f"({len(doc.numeric_facts())} numeric), "
        f"{len(doc.contexts)} contexts, {len(doc.units)} units"
    )

    def history(taxonomy: str, tag: str):
        data = client.get_company_concept(APPLE_CIK, taxonomy, tag)
        if not data:
            return []
        return [
            row["val"]
            for rows in data.get("units", {}).values()
            for row in rows
            if isinstance(row.get("val"), (int, float))
        ]

    findings = run_ixbrl_checks(
        doc, filing_cik=APPLE_CIK, filing_form="10-Q", history_lookup=history
    )
    result = run_gate(findings, subject=APPLE_10Q, filing_kind="inline-XBRL")
    print(format_report(result))

    if use_oracle:
        from edgar_preflight.arelle_oracle import (
            format_oracle_agreement,
            run_arelle_oracle,
        )

        print("\nrunning Arelle oracle (loads taxonomy from SEC; ~10-15s)...")
        oracle = run_arelle_oracle(APPLE_10Q)
        print(
            format_oracle_agreement(
                oracle, our_passed=result.passed, our_fact_count=len(doc.facts)
            )
        )


def demo_seeded() -> None:
    banner("SCENARIO 2: CONSTRUCTED iXBRL with seeded errors -- expect FAIL")
    doc = parse_ixbrl(SEEDED_IXBRL)

    def history(taxonomy: str, tag: str):
        return [1_000_000_000.0] if tag == "Assets" else []

    findings = run_ixbrl_checks(
        doc, filing_cik=1, filing_form="10-Q", history_lookup=history
    )
    result = run_gate(findings, subject="constructed-seeded-sample", filing_kind="inline-XBRL")
    print(format_report(result))


def demo_nport(client: EdgarClient, url: str, label: str) -> None:
    banner(f"SCENARIO: REAL Corgi N-PORT -- {label}")
    raw = client.get_bytes(url)
    doc = parse_nport(raw)
    print(
        f"registrant={doc.reg_name!r} series={doc.series_name!r} "
        f"holdings={len(doc.holdings)} net_assets={doc.net_assets:,.2f}"
    )
    findings = run_nport_checks(doc)
    result = run_gate(findings, subject=url, filing_kind="N-PORT")
    print(format_report(result))


def main() -> int:
    use_oracle = "--oracle" in sys.argv[1:]
    client = EdgarClient()
    demo_apple(client, use_oracle)
    demo_seeded()
    demo_nport(client, CORGI_NPORT_EQUITY, "Founder-Led ETF (equity) -- expect PASS")
    demo_nport(
        client,
        CORGI_NPORT_LEVERAGED,
        "Founder-Led 2x Daily ETF (leveraged/derivative) -- expect PASS + WARNINGs",
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
