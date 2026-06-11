"""Optional independent oracle: run Arelle's XBRL validation and compare.

Arelle (https://arelle.org) is the reference open-source XBRL processor. We use
it as an *independent* second opinion: it parses the same filing through a
completely different code path (full DTS resolution + XBRL 2.1 / Dimensions /
Calculation validation) and reports its own messages. We then note where it
agrees with our lightweight lxml checks.

Scope and honesty:
  * This requires loading the filing from its SEC *directory URL* (not a bare
    .htm), so Arelle can resolve the companion schema (.xsd) and linkbases
    (.cal/.def/.lab/.pre). Loading a standalone .htm yields spurious
    "missingReferences" noise.
  * The ``arelle-release`` build available here does NOT ship the SEC EFM
    plugin (the ``validate/`` plugins are UK/ESEF/EBA/etc.), so this oracle runs
    *core XBRL* validation (spec conformance + calculations + dimensions), not
    the full EDGAR Filer Manual rule set. For full EFM/DQC coverage, install the
    EdgarRenderer / Arelle-EFM plugin and select the ``efm`` disclosure system.
  * Arelle's bundled ixt transformation registry can lag the newest SEC
    transformation namespace, producing ``ix11.11.1.2:invalidTransformation``
    messages that are registry-version artifacts, not filing defects. We bucket
    those separately so they do not masquerade as errors.

The oracle is intentionally import-guarded: if Arelle is not installed, the
caller gets a clear, structured "unavailable" result instead of an ImportError.
"""
from __future__ import annotations

import io
import logging
from dataclasses import dataclass, field
from typing import Optional

from edgar_preflight.fetch import USER_AGENT

# message codes that are Arelle/registry version artifacts, not filing defects
_TRANSFORM_NOISE = ("ix11.11.1.2:invalidTransformation",)
# message codes that indicate a genuine structural/data problem worth surfacing
_SUBSTANTIVE_HINTS = (
    "calc",  # calculation inconsistencies
    "xbrl.",  # core spec violations
    "xbrldie",  # dimension errors
    "xbrldte",  # dimension taxonomy errors
    "EFM",  # EFM rule (only if the plugin is present)
)


@dataclass
class OracleResult:
    """Outcome of an Arelle validation run."""

    available: bool
    loaded: bool = False
    fact_count: int = 0
    substantive_messages: list[str] = field(default_factory=list)
    transform_noise_count: int = 0
    other_message_count: int = 0
    note: str = ""

    @property
    def clean(self) -> bool:
        """True when Arelle loaded the filing and found no substantive issues."""
        return self.loaded and not self.substantive_messages


def run_arelle_oracle(
    filing_url: str, timeout_note: bool = True
) -> OracleResult:
    """Validate ``filing_url`` with Arelle and bucket its messages.

    ``filing_url`` must be the SEC URL of the primary inline-XBRL document so
    Arelle can resolve sibling schema/linkbase files over the network.
    """
    try:
        from arelle import Cntlr  # noqa: PLC0415  (guarded optional import)
    except Exception as exc:  # pragma: no cover - depends on environment
        return OracleResult(available=False, note=f"Arelle not importable: {exc}")

    log_buffer = io.StringIO()
    handler = logging.StreamHandler(log_buffer)
    handler.setLevel(logging.INFO)

    try:
        ctrl = Cntlr.Cntlr(logFileName="logToBuffer")
        ctrl.webCache.workOffline = False
        try:
            ctrl.webCache.httpUserAgent = USER_AGENT
        except Exception:  # older arelle attribute name differences
            pass
        ctrl.modelManager.validateInferDecimals = True

        model = ctrl.modelManager.load(filing_url)
        fact_count = len(getattr(model, "facts", []) or [])
        ctrl.modelManager.validate()

        lines = (
            ctrl.logHandler.getLines()
            if hasattr(ctrl.logHandler, "getLines")
            else []
        )
    except Exception as exc:  # pragma: no cover - network/environment dependent
        return OracleResult(
            available=True, loaded=False, note=f"Arelle load/validate failed: {exc}"
        )

    substantive: list[str] = []
    noise = 0
    other = 0
    for line in lines:
        if any(code in line for code in _TRANSFORM_NOISE):
            noise += 1
        elif any(hint in line for hint in _SUBSTANTIVE_HINTS):
            substantive.append(line.strip()[:200])
        else:
            other += 1

    return OracleResult(
        available=True,
        loaded=True,
        fact_count=fact_count,
        substantive_messages=substantive,
        transform_noise_count=noise,
        other_message_count=other,
        note=(
            "core XBRL validation only (SEC EFM plugin not installed in this "
            "environment)"
        ),
    )


def format_oracle_agreement(
    oracle: OracleResult, our_passed: bool, our_fact_count: Optional[int] = None
) -> str:
    """Render a short agreement note comparing the oracle to our gate verdict."""
    lines = ["ARELLE ORACLE (independent XBRL validation)"]
    if not oracle.available:
        lines.append(f"  unavailable: {oracle.note}")
        return "\n".join(lines)
    if not oracle.loaded:
        lines.append(f"  did not load: {oracle.note}")
        return "\n".join(lines)

    lines.append(f"  scope          : {oracle.note}")
    lines.append(f"  facts (arelle) : {oracle.fact_count}")
    if our_fact_count is not None:
        agree = "MATCH" if our_fact_count == oracle.fact_count else "DIFFER"
        lines.append(
            f"  facts (ours)   : {our_fact_count}  [{agree}]"
        )
    lines.append(f"  substantive    : {len(oracle.substantive_messages)} message(s)")
    lines.append(
        f"  transform noise: {oracle.transform_noise_count} "
        f"(arelle ixt registry version lag, not defects)"
    )
    for m in oracle.substantive_messages[:10]:
        lines.append(f"      - {m}")

    oracle_clean = oracle.clean
    if oracle_clean and our_passed:
        lines.append("  agreement      : AGREE -- both find no blocking issues")
    elif not oracle_clean and not our_passed:
        lines.append("  agreement      : AGREE -- both flag issues")
    else:
        lines.append(
            f"  agreement      : DIFFER -- oracle_clean={oracle_clean}, "
            f"our_gate_passed={our_passed} (expected; we run different rule sets)"
        )
    return "\n".join(lines)
