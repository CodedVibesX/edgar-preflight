"""Command-line entry point for edgar-preflight.

Usage:
    python -m edgar_preflight <CIK | filing-url>     run the iXBRL gate
    python -m edgar_preflight --nport <filing-url>   run the N-PORT gate
    python -m edgar_preflight <CIK> --form 10-Q      pick latest form of a type

For a bare CIK, the latest 10-K (or the form given by ``--form``) is located via
the submissions API, its primary inline-XBRL document is resolved, fetched, and
run through the gate. For a filing URL, the document is fetched directly. The
companyconcept API is used to supply history for the scale-sanity check.
"""
from __future__ import annotations

import argparse
import sys
from typing import Iterable, Optional

from edgar_preflight.checks import run_ixbrl_checks
from edgar_preflight.fetch import EdgarClient, parse_filing_url
from edgar_preflight.gate import format_report, run_gate
from edgar_preflight.ixbrl import parse_ixbrl
from edgar_preflight.nport import parse_nport, run_nport_checks


def _latest_filing_of_form(
    submissions: dict, forms: tuple[str, ...]
) -> Optional[tuple[str, str]]:
    """Return (form, accession) of the most recent filing whose form is in
    ``forms``, scanning the 'recent' block (already newest-first)."""
    recent = submissions.get("filings", {}).get("recent", {})
    form_list = recent.get("form", [])
    acc_list = recent.get("accessionNumber", [])
    wanted = {f.upper() for f in forms}
    for form, acc in zip(form_list, acc_list):
        if form.upper() in wanted:
            return form, acc
    return None


def _history_lookup_factory(client: EdgarClient, cik: int):
    """Build a history_lookup(taxonomy, tag) -> values using companyconcept."""

    def lookup(taxonomy: str, tag: str) -> Iterable[float]:
        data = client.get_company_concept(cik, taxonomy, tag)
        if not data:
            return []
        values: list[float] = []
        for unit_rows in data.get("units", {}).values():
            for row in unit_rows:
                val = row.get("val")
                if isinstance(val, (int, float)):
                    values.append(float(val))
        return values

    return lookup


def run_ixbrl_target(
    target: str,
    client: EdgarClient,
    form_override: Optional[str] = None,
    use_oracle: bool = False,
) -> int:
    """Resolve, fetch, parse, and gate an inline-XBRL filing. Returns exit code."""
    if target.lower().startswith("http"):
        cik, accession, _ = parse_filing_url(target)
        doc_url = target
        # derive form from submissions if available
        form = form_override
        if form is None:
            form = _form_for_accession(client, cik, accession)
        print(f"fetching iXBRL document: {doc_url}")
    else:
        cik = int(EdgarClient.normalize_cik(target))
        submissions = client.get_submissions(cik)
        forms = (form_override,) if form_override else ("10-K", "10-Q", "20-F", "40-F")
        hit = _latest_filing_of_form(submissions, forms)
        if hit is None:
            print(f"no filing of {forms} found for CIK {cik}", file=sys.stderr)
            return 2
        form, accession = hit
        doc_url = client.resolve_primary_ixbrl(cik, accession)
        print(f"CIK {cik} ({submissions.get('name')}): latest {form} = {accession}")
        print(f"resolved primary iXBRL document: {doc_url}")

    raw = client.get_bytes(doc_url)
    doc = parse_ixbrl(raw)
    print(
        f"parsed {len(doc.facts)} facts "
        f"({len(doc.numeric_facts())} numeric), "
        f"{len(doc.contexts)} contexts, {len(doc.units)} units\n"
    )

    history = _history_lookup_factory(client, cik)
    findings = run_ixbrl_checks(
        doc, filing_cik=cik, filing_form=form, history_lookup=history
    )
    result = run_gate(findings, subject=doc_url, filing_kind="inline-XBRL")
    print(format_report(result))

    if use_oracle:
        from edgar_preflight.arelle_oracle import (
            format_oracle_agreement,
            run_arelle_oracle,
        )

        print("\nrunning Arelle oracle (loads taxonomy from SEC; may take ~10-15s)...")
        oracle = run_arelle_oracle(doc_url)
        print(
            format_oracle_agreement(
                oracle, our_passed=result.passed, our_fact_count=len(doc.facts)
            )
        )
    return 0 if result.passed else 1


def _form_for_accession(
    client: EdgarClient, cik: int, accession: str
) -> Optional[str]:
    """Look up the form type for an accession from the submissions API."""
    try:
        submissions = client.get_submissions(cik)
    except RuntimeError:
        return None
    recent = submissions.get("filings", {}).get("recent", {})
    forms = recent.get("form", [])
    accs = recent.get("accessionNumber", [])
    target = accession.replace("-", "")
    for form, acc in zip(forms, accs):
        if acc.replace("-", "") == target:
            return form
    return None


def run_nport_target(target: str, client: EdgarClient) -> int:
    """Resolve, fetch, parse, and gate an N-PORT filing. Returns exit code."""
    if target.lower().startswith("http"):
        if target.rstrip("/").lower().endswith(".xml"):
            doc_url = target
        else:
            cik, accession, _ = parse_filing_url(target)
            doc_url = client.resolve_nport_xml(cik, accession)
    else:
        cik = int(EdgarClient.normalize_cik(target))
        submissions = client.get_submissions(cik)
        hit = _latest_filing_of_form(submissions, ("NPORT-P",))
        if hit is None:
            print(f"no NPORT-P filing found for CIK {cik}", file=sys.stderr)
            return 2
        _, accession = hit
        doc_url = client.resolve_nport_xml(cik, accession)
    print(f"fetching N-PORT document: {doc_url}")

    raw = client.get_bytes(doc_url)
    doc = parse_nport(raw)
    print(
        f"parsed N-PORT: registrant={doc.reg_name!r} series={doc.series_name!r} "
        f"holdings={len(doc.holdings)} net_assets={doc.net_assets}\n"
    )
    findings = run_nport_checks(doc)
    result = run_gate(findings, subject=doc_url, filing_kind="N-PORT")
    print(format_report(result))
    return 0 if result.passed else 1


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="edgar_preflight",
        description="Preflight validation gate for SEC EDGAR filings.",
    )
    p.add_argument(
        "target",
        help="a CIK (e.g. 320193) or an EDGAR Archives filing/document URL",
    )
    p.add_argument(
        "--nport",
        action="store_true",
        help="treat the target as an N-PORT (NPORT-P) filing instead of iXBRL",
    )
    p.add_argument(
        "--form",
        default=None,
        help="restrict CIK lookup to a specific form type (e.g. 10-Q)",
    )
    p.add_argument(
        "--oracle",
        action="store_true",
        help="also run the Arelle independent-validation oracle (iXBRL only)",
    )
    return p


def main(argv: Optional[list[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    client = EdgarClient()
    try:
        if args.nport:
            return run_nport_target(args.target, client)
        return run_ixbrl_target(
            args.target, client, form_override=args.form, use_oracle=args.oracle
        )
    except ValueError as exc:
        # Bad user input (e.g. a target that is neither a CIK nor an EDGAR URL)
        # is reported in one line, never a traceback. Checks already follow the
        # report-not-raise contract; the CLI entry point honors it too.
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
