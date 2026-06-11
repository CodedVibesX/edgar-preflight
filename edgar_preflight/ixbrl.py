"""Inline-XBRL (iXBRL) parser built on lxml.

Extends the original tested ``parse_ixbrl.py`` (lxml-only fact extractor) with:
  * structured ``Context`` objects (period type/start/end/instant + dimensions),
  * structured ``Unit`` objects (measures, and numerator/denominator for the
    ``divide`` units used by per-share amounts),
  * ``nonNumeric`` facts (DEI text values, document dates) with ixt date
    transforms applied,
  * scale / sign / format handling for ``nonFraction`` numeric facts,
  * robustness to em-dash / nil / unknown-transform cells (return ``None``,
    never crash).

Arelle implements the full XBRL specification and the complete ixt transform
registry; this module implements the high-frequency subset EDGAR filers use,
which is enough for the preflight checks. The README is explicit about that.
"""
from __future__ import annotations

import datetime as _dt
from dataclasses import dataclass, field
from typing import Optional

from lxml import etree

IX_NS = "http://www.xbrl.org/2013/inlineXBRL"
XBRLI_NS = "http://www.xbrl.org/2003/instance"
XBRLDI_NS = "http://xbrl.org/2006/xbrldi"

# Cells that mean "no value" in a rendered filing: empty, ASCII hyphen, and
# the em-dash / en-dash / minus-sign / no-break-space glyphs filers use for
# zero or empty table cells. Written as escapes so every glyph is visible.
_NIL_CELLS = {"", "-", "\u2014", "\u2013", "\u2212", "\u00a0", "n/a", "N/A"}

_MONTHS = {
    "january": 1, "february": 2, "march": 3, "april": 4, "may": 5, "june": 6,
    "july": 7, "august": 8, "september": 9, "october": 10, "november": 11,
    "december": 12,
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "jun": 6, "jul": 7, "aug": 8,
    "sep": 9, "sept": 9, "oct": 10, "nov": 11, "dec": 12,
}

_WORD_NUMBERS = {
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
    "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11,
    "twelve": 12,
}


@dataclass(frozen=True)
class Fact:
    """A single inline-XBRL fact.

    ``value`` is the fully resolved numeric value (scale and sign applied) for
    ``nonFraction`` facts, or ``None`` for nil/empty/unparseable numeric cells.
    For ``nonNumeric`` facts ``value`` is ``None`` and the resolved text lives
    in ``text_value``.
    """

    name: str                      # concept QName, e.g. "us-gaap:Assets"
    context_ref: Optional[str]
    unit_ref: Optional[str]
    decimals: Optional[str]
    scale: Optional[str]
    sign: Optional[str]
    raw_text: Optional[str]
    value: Optional[float]         # numeric facts only
    is_numeric: bool
    is_nil: bool = False
    text_value: Optional[str] = None  # resolved text for nonNumeric facts

    @property
    def local_name(self) -> str:
        """Concept name without namespace prefix."""
        return self.name.split(":", 1)[-1] if self.name else ""


@dataclass(frozen=True)
class Context:
    """An xbrli:context: an entity + a period + optional dimensions."""

    id: str
    entity_cik: Optional[str]
    period_instant: Optional[str] = None
    period_start: Optional[str] = None
    period_end: Optional[str] = None
    dimensions: dict[str, str] = field(default_factory=dict)

    @property
    def is_instant(self) -> bool:
        return self.period_instant is not None

    @property
    def end_date(self) -> Optional[_dt.date]:
        """The date that bounds this context's period (instant or end)."""
        raw = self.period_instant or self.period_end
        return _parse_iso_date(raw) if raw else None


@dataclass(frozen=True)
class Unit:
    """An xbrli:unit. Either simple measures, or a divide (num/denom)."""

    id: str
    measures: tuple[str, ...] = ()
    numerator: tuple[str, ...] = ()
    denominator: tuple[str, ...] = ()

    @property
    def is_divide(self) -> bool:
        return bool(self.numerator or self.denominator)


@dataclass
class IxbrlDocument:
    """Parsed inline-XBRL document."""

    facts: list[Fact]
    contexts: dict[str, Context]
    units: dict[str, Unit]

    def numeric_facts(self) -> list[Fact]:
        return [f for f in self.facts if f.is_numeric]

    def by_concept(self, local_or_qname: str) -> list[Fact]:
        """All facts for a concept, matched by local name or full QName."""
        return [
            f
            for f in self.facts
            if f.name == local_or_qname or f.local_name == local_or_qname
        ]

    def first_text(self, local_or_qname: str) -> Optional[str]:
        for f in self.by_concept(local_or_qname):
            if f.text_value:
                return f.text_value
        return None


# ----------------------------------------------------------------------
# transforms
# ----------------------------------------------------------------------
def _parse_iso_date(s: str) -> Optional[_dt.date]:
    try:
        return _dt.date.fromisoformat(s.strip())
    except (ValueError, AttributeError):
        return None


def _apply_numeric_format(text: Optional[str], fmt: Optional[str]) -> Optional[str]:
    """Normalise a numeric cell to a plain decimal string, or None.

    Handles the common ixt transforms EDGAR uses for numbers. Unknown
    transforms fall through to grouping-strip, which covers num-dot-decimal.
    """
    if text is None:
        return None
    s = text.strip()
    if s.lower() in _NIL_CELLS:
        return None
    key = (fmt or "").split(":")[-1].lower()
    if "numword" in key or "wordsen" in key:
        return str(_WORD_NUMBERS[s.lower()]) if s.lower() in _WORD_NUMBERS else None
    if "comma-decimal" in key or "commadecimal" in key:  # European 1.234,56
        return s.replace(".", "").replace(",", ".")
    # num-dot-decimal and default: strip thousands separators / spaces.
    return s.replace(",", "").replace(" ", "").replace("\u00a0", "")


def _apply_text_format(text: Optional[str], fmt: Optional[str]) -> Optional[str]:
    """Resolve a nonNumeric cell, applying ixt *date* transforms to ISO form.

    EDGAR renders dates like "March 28, 2026" with transforms such as
    ``ixt:date-monthname-day-year-en`` / ``ixt-sec:datelongus``; the canonical
    XBRL value is ``2026-03-28``. We normalise the common English date formats;
    everything else is returned trimmed and unchanged.
    """
    if text is None:
        return None
    s = " ".join(text.split())  # collapse whitespace/newlines from nested spans
    key = (fmt or "").split(":")[-1].lower()
    if "date" in key:
        iso = _try_parse_english_date(s)
        if iso:
            return iso
    return s


def _try_parse_english_date(s: str) -> Optional[str]:
    """Best-effort parse of EDGAR's common English date renderings to ISO.

    Handles the two three-token month-name orderings EDGAR filers use:
    month-first ("March 28 2026", US/``datemonthdayyear``) and day-first
    ("28 March 2026", ``datedaymonthyear``). The month token is whichever of
    the first two positions is a known month name; the other is the day.
    """
    cleaned = s.replace(",", " ").replace(".", " ")
    tokens = [t for t in cleaned.split() if t]
    if len(tokens) != 3:
        return None
    a, b, year = tokens
    if not year.isdigit():
        return None
    # Month-first ("March 28 2026") vs day-first ("28 March 2026"): the month
    # is the token that names a month; the remaining token is the day.
    if a.lower() in _MONTHS and b.isdigit():
        mon, day = a, b
    elif b.lower() in _MONTHS and a.isdigit():
        mon, day = b, a
    else:
        return None
    try:
        return _dt.date(int(year), _MONTHS[mon.lower()], int(day)).isoformat()
    except ValueError:
        return None


def _to_number(
    text: Optional[str], scale: Optional[str], sign: Optional[str], fmt: Optional[str]
) -> Optional[float]:
    """Convert a numeric cell to float with scale (10^scale) and sign applied."""
    cleaned = _apply_numeric_format(text, fmt)
    if cleaned is None or cleaned == "":
        return None
    try:
        val = float(cleaned)
    except ValueError:
        return None  # unknown/garbled transform: skip, do not crash
    try:
        val *= 10 ** int(scale or 0)
    except ValueError:
        pass
    if sign == "-":
        val = -val
    return val


# ----------------------------------------------------------------------
# parsing
# ----------------------------------------------------------------------
def _local(tag: str) -> str:
    return etree.QName(tag).localname


def _load_root(source) -> etree._Element:
    if isinstance(source, (bytes, bytearray)):
        return etree.fromstring(bytes(source))
    if isinstance(source, str) and source.lstrip().startswith("<"):
        return etree.fromstring(source.encode("utf-8"))
    return etree.parse(source).getroot()


def _parse_contexts(root: etree._Element) -> dict[str, Context]:
    contexts: dict[str, Context] = {}
    for ctx in root.iter(f"{{{XBRLI_NS}}}context"):
        cid = ctx.get("id")
        if not cid:
            continue
        cik = None
        ident = ctx.find(f".//{{{XBRLI_NS}}}identifier")
        if ident is not None and ident.text:
            cik = ident.text.strip()
        instant = ctx.find(f".//{{{XBRLI_NS}}}instant")
        start = ctx.find(f".//{{{XBRLI_NS}}}startDate")
        end = ctx.find(f".//{{{XBRLI_NS}}}endDate")
        dims: dict[str, str] = {}
        for m in ctx.iter(f"{{{XBRLDI_NS}}}explicitMember"):
            dim = m.get("dimension")
            if dim is not None and m.text:
                dims[dim] = m.text.strip()
        for m in ctx.iter(f"{{{XBRLDI_NS}}}typedMember"):
            dim = m.get("dimension")
            if dim is not None:
                child = next(iter(m), None)
                dims[dim] = (child.text or "").strip() if child is not None else ""
        contexts[cid] = Context(
            id=cid,
            entity_cik=cik,
            period_instant=instant.text.strip() if instant is not None and instant.text else None,
            period_start=start.text.strip() if start is not None and start.text else None,
            period_end=end.text.strip() if end is not None and end.text else None,
            dimensions=dims,
        )
    return contexts


def _measures_under(divide: etree._Element, side: str) -> tuple[str, ...]:
    """Collect iso/measure QNames under a divide's numerator or denominator."""
    out: list[str] = []
    for wrapper in divide.iter(f"{{{XBRLI_NS}}}{side}"):
        for measure in wrapper.iter(f"{{{XBRLI_NS}}}measure"):
            if measure.text:
                out.append(measure.text.strip())
    return tuple(out)


def _parse_units(root: etree._Element) -> dict[str, Unit]:
    units: dict[str, Unit] = {}
    for unit in root.iter(f"{{{XBRLI_NS}}}unit"):
        uid = unit.get("id")
        if not uid:
            continue
        divide = unit.find(f"{{{XBRLI_NS}}}divide")
        if divide is not None:
            num = _measures_under(divide, "unitNumerator")
            den = _measures_under(divide, "unitDenominator")
            units[uid] = Unit(id=uid, numerator=num, denominator=den)
        else:
            measures = tuple(
                m.text.strip()
                for m in unit.iter(f"{{{XBRLI_NS}}}measure")
                if m.text
            )
            units[uid] = Unit(id=uid, measures=measures)
    return units


def parse_ixbrl(source) -> IxbrlDocument:
    """Parse iXBRL from a path, URL-fetched bytes, or a raw string/bytes.

    Returns an :class:`IxbrlDocument` with facts, contexts, and units.
    """
    root = _load_root(source)
    contexts = _parse_contexts(root)
    units = _parse_units(root)

    facts: list[Fact] = []

    # numeric facts
    for el in root.iter(f"{{{IX_NS}}}nonFraction"):
        scale = el.get("scale")
        sign = el.get("sign")
        fmt = el.get("format")
        text = el.text
        nil = (el.get(f"{{{XBRLI_NS}}}nil") == "true") or (
            (text or "").strip().lower() in _NIL_CELLS
        )
        value = None if nil else _to_number(text, scale, sign, fmt)
        facts.append(
            Fact(
                name=el.get("name"),
                context_ref=el.get("contextRef"),
                unit_ref=el.get("unitRef"),
                decimals=el.get("decimals"),
                scale=scale,
                sign=sign,
                raw_text=text.strip() if text else text,
                value=value,
                is_numeric=True,
                is_nil=nil,
            )
        )

    # nonNumeric facts (DEI strings, dates). Text may be nested in spans.
    for el in root.iter(f"{{{IX_NS}}}nonNumeric"):
        fmt = el.get("format")
        raw = "".join(el.itertext())
        nil = el.get(f"{{{XBRLI_NS}}}nil") == "true"
        resolved = None if nil else _apply_text_format(raw, fmt)
        facts.append(
            Fact(
                name=el.get("name"),
                context_ref=el.get("contextRef"),
                unit_ref=None,
                decimals=None,
                scale=None,
                sign=None,
                raw_text=" ".join(raw.split()) if raw else raw,
                value=None,
                is_numeric=False,
                is_nil=nil,
                text_value=resolved,
            )
        )

    return IxbrlDocument(facts=facts, contexts=contexts, units=units)
