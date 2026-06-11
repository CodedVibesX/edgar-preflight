# edgar-preflight

A **preflight validation gate** for SEC EDGAR filings. It pulls *real* filings
from EDGAR and runs a battery of structural and data-quality checks **before a
filing is submitted**, blocking on anything that would be an error.

For an ETF issuer's filing team this is a tool you could put to work on day
one: point it at the NPORT-P or financial-statement document you are about to
submit and it returns PASS or FAIL with an itemized, rule-referenced
explanation, before EDGAR ever sees the filing. It catches the mistakes that
actually get submissions bounced or, worse, published wrong: broken iXBRL
structure, DEI fields that contradict the submission, holdings that do not
reconcile to fund totals. The point is to move the failure earlier, from the
SEC's queue to your terminal.

It covers two filing families that matter to an ETF issuer like
[Corgi](https://corgi.insure) (Corgi ETF Trust I):

1. **Inline XBRL (iXBRL)**: the format operating companies use for the
   financial statements in 10-K / 10-Q / 20-F filings.
2. **Form N-PORT (NPORT-P)**: the monthly portfolio-holdings report that
   registered funds and ETFs file. **N-PORT is structured XML, not inline
   XBRL**; this project keeps the two code paths and their checks strictly
   separate, because conflating them is a common and costly mistake.

The gate mirrors a CI "preflight" pattern: run the checks, aggregate the
findings by severity, and return **PASS / FAIL** (FAIL on any `ERROR`) so a bad
filing is caught before it ships to EDGAR.

---

## Why this matters for an ETF issuer

When you operate an ETF trust you are a *filer*, not just a reader, of EDGAR
data. Every monthly **NPORT-P** and every registration / shareholder-report
document has to be structurally valid and internally consistent or it bounces
(or, worse, publishes wrong numbers). The SEC validates submissions against the
**EDGAR Filer Manual (EFM)**; the market additionally scores them against the
**XBRL US Data Quality Committee (DQC)** rules. A preflight gate that runs the
same classes of checks locally turns "submit and pray" into "submit when green."

This tool was built and verified against Corgi's own live filings:

- Corgi ETF Trust I, CIK **0002078265**, files **NPORT-P** monthly.
- Founder-Led ETF (series S000096625), a plain long-only equity ETF.
- Founder-Led 2x Daily ETF, a leveraged fund that holds a total-return swap.

Both were run through the gate; see [Demo](#demo) and
[`DEMO_OUTPUT.txt`](DEMO_OUTPUT.txt).

---

## Install

```bash
pip install -r requirements.txt          # lxml, pytest, arelle-release
# in a locked-down environment:
pip install --break-system-packages -r requirements.txt
```

Python 3.10+. The only hard runtime dependency is **lxml**. `arelle-release` is
optional (powers the independent oracle); `pytest` is for the test suite.

---

## Run

```bash
# Gate the latest 10-K/10-Q for a CIK (resolves the primary iXBRL doc, fetches it)
python -m edgar_preflight 320193

# Gate a specific iXBRL document URL
python -m edgar_preflight https://www.sec.gov/Archives/edgar/data/320193/000032019326000013/aapl-20260328.htm

# Pick a specific form type
python -m edgar_preflight 320193 --form 10-Q

# Gate an N-PORT (NPORT-P) filing -- by CIK, index URL, or primary_doc.xml URL
python -m edgar_preflight --nport https://www.sec.gov/Archives/edgar/data/2078265/000089418926016740/primary_doc.xml
python -m edgar_preflight --nport 2078265

# Also run the Arelle independent-validation oracle (iXBRL only, slower)
python -m edgar_preflight 320193 --oracle

# Full demo against real Apple + Corgi filings
python scripts/demo.py            # gates only
python scripts/demo.py --oracle   # also runs the Arelle oracle
```

The client sends the **SEC-required descriptive User-Agent**
(`Lawrence Wolters lawrence.wolters10@gmail.com`), rate-limits to stay well
under the SEC's 10 req/s ceiling, and caches every download to `.cache/` so
repeated runs and the test suite do not re-hit EDGAR.

---

## Checks

Every check returns structured `Finding(id, severity, concept, context,
message, rule_ref)` objects. `ERROR` fails the gate; `WARN` and `INFO` do not.

### Inline-XBRL checks

| ID | Check | Severity | Maps to |
|----|-------|----------|---------|
| IX-001 | **Dangling refs**: every `contextRef` / `unitRef` resolves to a defined context / unit | ERROR | EFM 6.5.x (context/unit must be defined) |
| IX-002 | **DEI / CIK consistency**: `dei:EntityCentralIndexKey` == filing CIK | ERROR | EFM 6.5.20 (required DEI) |
| IX-003 | **DocumentType**: `dei:DocumentType` matches the submission form type | ERROR | EFM 6.5.20 |
| IX-004 | **DocumentPeriodEndDate** present, parseable, and its context exists | ERROR | EFM 6.5.20 |
| IX-005 | **No future contexts**: no reported context ends *after* `DocumentPeriodEndDate` (with the DQC_0005 cover-page exemptions, e.g. shares outstanding as of the filing date) | ERROR | [DQC_0005](https://xbrl.us/data-rule/dqc_0005/) |
| IX-006 | **Non-negative concepts**: concepts on a curated DQC_0015 subset are not reported negative (dimensional members excluded) | ERROR | [DQC_0015](https://xbrl.us/data-rule/dqc_0015/) (curated subset) |
| IX-007 | **Accounting equation**: `Assets == Liabilities + StockholdersEquity` (or `== LiabilitiesAndStockholdersEquity`) within rounding, per consolidated context | ERROR | Accounting identity (A = L + E) |
| IX-008 | **Unit appropriateness**: per-share concepts use a `divide` (currency/shares) unit; share counts use `xbrli:shares` | WARN | EFM unit consistency |
| IX-009 | **Rate range**: rate/percent concepts are decimals in `[-1, 1]`; flags `21` where `0.21` was meant | WARN | us-gaap `percentItemType` |
| IX-010 | **Scale sanity**: current value vs the same concept's history from the companyconcept API; flags ~100x magnitude jumps (scale errors) | WARN | Scale plausibility vs filer history |

### N-PORT (NPORT-P) checks

| ID | Check | Severity | Maps to |
|----|-------|----------|---------|
| NP-001 | **Required header fields**: registrant name/CIK/LEI, series name/id/LEI, report period end, fund totals all present | ERROR | Form N-PORT Items A.1-A.3, B.1 |
| NP-002 | **Percentage sum**: sum of holding `pctVal` ~ 100% of net assets within tolerance | WARN/INFO | Form N-PORT Item C.2 |
| NP-003 | **Value reconciliation**: sum of holding `valUSD` reconciles to total assets within tolerance | WARN/INFO | Form N-PORT Items B.1 / C.1 |
| NP-004 | **Missing identifiers**: each holding carries at least one of LEI / CUSIP / ISIN | WARN | Form N-PORT Item C.1 |
| NP-005 | **Negative values**: fund total/net assets non-negative; holdings explicitly marked Long (and non-derivative) non-negative. Derivatives, shorts, and holdings with a missing payoffProfile are exempt | ERROR | Form N-PORT Items B.1 / C.1 |

Reference: [Form N-PORT](https://www.sec.gov/files/formn-port.pdf),
[EDGAR Filer Manual](https://www.sec.gov/info/edgar/edmanuals.htm),
[XBRL US DQC rules](https://xbrl.us/data-quality/rules-guidance/).

---

## The gate

`edgar_preflight.gate.run_gate(findings)` aggregates findings into a
`GateResult` and decides **PASS iff there are zero `ERROR` findings**.
`format_report()` renders the clean text report shown in the demo. `merge_gate()`
combines several results (e.g. iXBRL + N-PORT for a combined filing) into one
verdict. This is the product surface: a single green/red decision plus an
itemized, rule-referenced explanation.

---

## Architecture

```
edgar_preflight/
  fetch.py          EDGAR client: SEC User-Agent, rate limiting, disk cache,
                    submissions / companyconcept / index resolution
  ixbrl.py          lxml inline-XBRL parser -> Facts / Contexts / Units
                    (scale, sign, ixt number + date transforms, em-dash/nil safe)
  checks.py         the 10 inline-XBRL checks (IX-001 .. IX-010)
  nport.py          N-PORT XML parser + the 5 N-PORT checks (NP-001 .. NP-005)
  findings.py       Finding / Severity / GateResult types
  gate.py           run_gate + format_report (+ merge_gate)
  cli.py            python -m edgar_preflight <CIK|url> [--nport] [--form] [--oracle]
  arelle_oracle.py  optional independent Arelle validation + agreement note
  data/
    dqc_0015_nonneg_subset.json   curated non-negative + rate concept lists
tests/              constructed (seeded-error) + real Apple + real Corgi tests
scripts/demo.py     runs the gate on real Apple + Corgi filings
```

---

## Demo

`scripts/demo.py` runs four real scenarios; full transcript in
[`DEMO_OUTPUT.txt`](DEMO_OUTPUT.txt). Summary of the captured run:

> **These demo numbers were captured against specific live SEC accessions:**
> the Apple 10-Q iXBRL at accession `0000320193-26-000013`
> (`aapl-20260328.htm`) and the two Corgi NPORT-P filings at accessions
> `0000894189-26-016740` (Founder-Led ETF) and `0000894189-26-016739`
> (Founder-Led 2x Daily ETF), all for period 2026-03-31. EDGAR document URLs
> can rotate or be superseded; if a URL 404s or the figures shift, re-run
> `python scripts/demo.py --oracle` to refresh `DEMO_OUTPUT.txt` against the
> then-current filings.

| Scenario | Filing | Verdict | Notes |
|----------|--------|---------|-------|
| 1 | Apple 10-Q (real iXBRL, 845 facts) | **PASS** | clean filing: checks IX-001..IX-008 actively evaluate Apple's data and find nothing wrong (refs resolve, DEI/CIK/doctype/period match, no future contexts, no negatives, balance sheet ties to the dollar at $371,082M, units appropriate). IX-009 and IX-010 do **not** meaningfully fire here -- see note below. Arelle oracle independently parses the same 845 facts and AGREES |
| 2 | Constructed iXBRL with seeded errors (**seeded fixture, not a live filing**) | **FAIL** | 6 errors + 3 warnings. This is the scenario in which 9 of the 10 iXBRL checks visibly fire with findings (IX-004 is deliberately left clean in the fixture and reports nothing); the other nine each have a violation seeded for them (incl. the IX-009 rate and IX-010 scale cases). On the real Apple filing, IX-009 and IX-010 do not produce findings (see note below) |
| 3 | Corgi Founder-Led ETF NPORT-P (51 real holdings) | **PASS** | pctVal sum 100.0337%; holdings reconcile to total assets within 0.012% |
| 4 | Corgi Founder-Led 2x Daily ETF NPORT-P (leveraged) | **PASS** + WARN | a total-return swap nets the fund's pctVal to -0.47% and breaks naive value reconciliation; surfaced as WARNINGs, not blocked |

Scenario 4 is the interesting one: the *same* checks correctly distinguish a
plain equity ETF (clean PASS) from a leveraged derivative ETF (PASS with
informative warnings), because the negative-value check excludes derivatives
(`assetCat = DE` / a `derivativeInfo` block) and shorts.

**Which iXBRL checks actually exercise on the real Apple 10-Q (be honest):**
Eight of the ten checks (IX-001 through IX-008) actively evaluate Apple's
facts and confirm the filing is clean. Two do **not** meaningfully fire on
Apple:

- **IX-009 (rate range)** finds nothing: none of the concepts on the curated
  rate-concept list (e.g. `EffectiveIncomeTaxRateContinuingOperations`) appear
  in this Apple 10-Q, so the check has no fact to evaluate. It fires only on
  the seeded fixture (Scenario 2), which contains a rate concept entered as a
  whole-number percent.
- **IX-010 (scale sanity)** is a no-op `INFO` (`IX-010-scale-no-history`)
  unless a `history_lookup` (the companyconcept API) is wired in. The demo
  does wire it for Apple, and IX-010 then evaluates Apple's Assets/Liabilities
  against ~140 historical data points and still reports **no finding** because
  the values are in line with history. It produces a substantive `WARN` only
  on a real scale error, which is what the seeded fixture exercises.

In short: the live Apple filing demonstrates IX-001..IX-008 on real data and a
clean PASS; IX-009 and IX-010 are demonstrated to *fire substantively* only on
the seeded fixture. The gate verdict and the 845-fact Arelle agreement are
real either way.

---

## Tests

```bash
python -m pytest                 # all 33 tests (offline + network)
python -m pytest -m "not network"  # 22 offline tests only
python -m pytest -m network        # 11 real-EDGAR tests
```

- **Constructed iXBRL** (`test_constructed_ixbrl.py`): a structurally valid
  document with one seeded violation per check; asserts each check fires and the
  gate FAILs.
- **Constructed N-PORT** (`test_constructed_nport.py`): seeded N-PORT; asserts
  each N-PORT check fires.
- **Real Apple iXBRL** (`test_real_apple_ixbrl.py`, `network`): parses, DEI
  matches, balance sheet ties, gate PASSes. Skips if SEC is unreachable.
- **Real Corgi N-PORT** (`test_real_corgi_nport.py`, `network`): parses, header
  complete, and **pins the actual parsed values** of a specific accession: the
  registrant/series LEIs, the pctVal sum (~100.0337%), the value-reconciliation
  gap (~ -$2,640.18), and a real security identifier (Airbnb ISIN US0090661010 /
  ticker ABNB). Float comparisons use tolerances. Skips if SEC is unreachable.

The repo ships with `.cache/` committed: recorded SEC responses, so the
`network`-marked tests and the demo also run offline. Delete `.cache/` to
force live fetches.

Captured result: **33 passed** (see `DEMO_OUTPUT.txt`).

---

## Scope and limitations (read this)

This is an honest preflight gate, not a full EFM/DQC validator. Specifically:

- **Curated DQC_0015 subset.** `data/dqc_0015_nonneg_subset.json` is a hand-
  picked set of ~40 high-frequency `us-gaap` non-negative concepts. The official
  DQC_0015 element list has ~2,000 entries, is versioned per `us-gaap` taxonomy
  year, and encodes dimensional carve-outs. Use the official assertion set (or
  Arelle + the DQC plugin) for complete coverage. The file documents this in
  its own `_about` field, and findings are labeled `DQC_0015 (curated subset)`.

- **Arelle oracle runs core XBRL validation, not full EFM.** The
  `arelle-release` build available here does **not** ship the SEC EFM plugin
  (its `validate/` plugins are UK/ESEF/EBA/etc.). The oracle therefore runs
  XBRL 2.1 + Dimensions + Calculation validation (a real, independent second
  opinion that confirmed Apple's filing is structurally sound and parsed the
  exact same 845 facts) but **not** the EDGAR Filer Manual rule set. For full
  EFM/DQC coverage, install the `EdgarRenderer` / Arelle-EFM plugin and select
  the `efm` disclosure system. The oracle reports its own scope honestly and
  buckets Arelle's `ix11.11.1.2:invalidTransformation` messages (a registry
  version-lag artifact in this build) separately from substantive issues.

- **The iXBRL parser implements a high-frequency transform subset.** It handles
  the `ixt` number and date transforms EDGAR filers commonly use and treats em-dash / nil cells
  as empty rather than crashing, but Arelle implements the full transform registry and
  the complete XBRL specification. Unknown transforms degrade to `None`/passthrough
  rather than crashing.

- **N-PORT checks are structural + reconciliation, not the full Form N-PORT
  schema.** They validate the fields and invariants that catch the common,
  costly errors (missing header fields, sums that don't reconcile, missing
  identifiers, invalid negatives). They are not a substitute for SEC schema
  validation of the entire N-PORT taxonomy. One deliberate gap: NP-005 only
  flags holdings explicitly marked Long, so a negative-value holding whose
  payoffProfile is missing is skipped rather than flagged (a missing profile
  is treated as not confidently long).

- **Heuristic checks may have edge cases.** Unit-appropriateness (IX-008) and
  rate-range (IX-009) use concept-name heuristics tuned to avoid false positives;
  they are `WARN`, not `ERROR`, by design.

Everything in this repository was actually executed against live SEC data; the
demo and test transcripts are real, not illustrative.

---

## License

MIT, see [LICENSE](LICENSE). edgar-preflight is a standalone open-source tool
by Lawrence Wolters; it is not affiliated with, or endorsed by, the SEC or any
issuer named in the examples.
