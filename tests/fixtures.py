"""Test fixtures: a constructed iXBRL document with deliberately seeded errors.

The document is structurally valid iXBRL but seeds one violation for each
inline-XBRL check so the test suite can assert each check fires. Comments map
every seeded error to the check id it should trigger.
"""

# Seeded errors, by check:
#   IX-001 dangling unit       : Revenues uses unit "usd_TYPO" (undefined)
#   IX-002 CIK mismatch        : dei:EntityCentralIndexKey = 0000000999 != filing CIK 1
#   IX-003 DocumentType        : dei:DocumentType = 10-K but filing form = 10-Q
#   IX-004 period context      : DocumentPeriodEndDate present, context ok (no error here)
#   IX-005 future context      : context C_FUTURE ends 2025-12-31 > period end 2025-09-30,
#                                 used by a non-exempt concept (us-gaap:Revenues)
#   IX-006 negative non-neg    : us-gaap:Assets reported negative
#   IX-007 accounting equation : Assets(-1000) != Liabilities(600)+Equity(300)
#   IX-008 unit per-share      : EarningsPerShareBasic uses plain "usd", not a divide unit
#   IX-009 rate out of range   : EffectiveIncomeTaxRateContinuingOperations = 21 (should be 0.21)
#   IX-010 scale anomaly       : exercised via a synthetic history_lookup in the test

SEEDED_IXBRL = """<?xml version="1.0" encoding="UTF-8"?>
<html xmlns="http://www.w3.org/1999/xhtml"
      xmlns:ix="http://www.xbrl.org/2013/inlineXBRL"
      xmlns:xbrli="http://www.xbrl.org/2003/instance"
      xmlns:us-gaap="http://fasb.org/us-gaap/2024"
      xmlns:dei="http://xbrl.sec.gov/dei/2024"
      xmlns:iso4217="http://www.xbrl.org/2003/iso4217">
<body>
<ix:header><ix:resources>
  <xbrli:context id="C1">
    <xbrli:entity><xbrli:identifier scheme="http://www.sec.gov/CIK">0000000001</xbrli:identifier></xbrli:entity>
    <xbrli:period><xbrli:instant>2025-09-30</xbrli:instant></xbrli:period>
  </xbrli:context>
  <xbrli:context id="C_DUR">
    <xbrli:entity><xbrli:identifier scheme="http://www.sec.gov/CIK">0000000001</xbrli:identifier></xbrli:entity>
    <xbrli:period><xbrli:startDate>2025-07-01</xbrli:startDate><xbrli:endDate>2025-09-30</xbrli:endDate></xbrli:period>
  </xbrli:context>
  <xbrli:context id="C_FUTURE">
    <xbrli:entity><xbrli:identifier scheme="http://www.sec.gov/CIK">0000000001</xbrli:identifier></xbrli:entity>
    <xbrli:period><xbrli:instant>2025-12-31</xbrli:instant></xbrli:period>
  </xbrli:context>
  <xbrli:unit id="usd"><xbrli:measure>iso4217:USD</xbrli:measure></xbrli:unit>
  <xbrli:unit id="shares"><xbrli:measure>xbrli:shares</xbrli:measure></xbrli:unit>
  <xbrli:unit id="pure"><xbrli:measure>xbrli:pure</xbrli:measure></xbrli:unit>
</ix:resources></ix:header>

<!-- DEI: CIK mismatch (IX-002) and wrong DocumentType (IX-003) -->
<p><ix:nonNumeric name="dei:EntityCentralIndexKey" contextRef="C1">0000000999</ix:nonNumeric></p>
<p><ix:nonNumeric name="dei:DocumentType" contextRef="C1">10-K</ix:nonNumeric></p>
<p><ix:nonNumeric name="dei:DocumentPeriodEndDate" contextRef="C1"
     format="ixt:date-monthname-day-year-en">September 30, 2025</ix:nonNumeric></p>

<!-- Assets negative (IX-006) and breaks the accounting equation (IX-007) -->
<p><ix:nonFraction name="us-gaap:Assets" contextRef="C1" unitRef="usd"
     decimals="0" scale="0" sign="-">1000</ix:nonFraction></p>
<p><ix:nonFraction name="us-gaap:Liabilities" contextRef="C1" unitRef="usd"
     decimals="0" scale="0">600</ix:nonFraction></p>
<p><ix:nonFraction name="us-gaap:StockholdersEquity" contextRef="C1" unitRef="usd"
     decimals="0" scale="0">300</ix:nonFraction></p>

<!-- Revenue on a FUTURE context (IX-005) with an UNDEFINED unit (IX-001) -->
<p><ix:nonFraction name="us-gaap:Revenues" contextRef="C_FUTURE" unitRef="usd_TYPO"
     decimals="0" scale="0">5000</ix:nonFraction></p>

<!-- EPS using a plain currency unit instead of a divide unit (IX-008) -->
<p><ix:nonFraction name="us-gaap:EarningsPerShareBasic" contextRef="C_DUR" unitRef="usd"
     decimals="2" scale="0">2</ix:nonFraction></p>

<!-- Tax rate entered as whole-number percent instead of decimal (IX-009) -->
<p><ix:nonFraction name="us-gaap:EffectiveIncomeTaxRateContinuingOperations"
     contextRef="C_DUR" unitRef="pure" decimals="2" scale="0">21</ix:nonFraction></p>
</body></html>"""


# Seeded N-PORT errors, by check:
#   NP-001 missing header : seriesLei omitted
#   NP-002 pct sum off    : holdings pctVal sum to ~70%, far from 100%
#   NP-003 recon          : holdings valUSD sum != total assets (gap > tolerance) -> WARN
#   NP-004 missing id     : "Mystery Holdco" has no LEI/CUSIP/ISIN
#   NP-005 negative value : long holding "Bad Long Co" has negative valUSD

SEEDED_NPORT = """<?xml version="1.0" encoding="UTF-8"?>
<edgarSubmission xmlns="http://www.sec.gov/edgar/nport"
                 xmlns:com="http://www.sec.gov/edgar/common"
                 xmlns:ncom="http://www.sec.gov/edgar/nportcommon">
  <headerData>
    <submissionType>NPORT-P</submissionType>
  </headerData>
  <formData>
    <genInfo>
      <regName>Seeded Test Trust</regName>
      <regCik>0000000123</regCik>
      <regLei>529900TESTREGLEI00000</regLei>
      <seriesName>Seeded Test ETF</seriesName>
      <seriesId>S000099999</seriesId>
      <!-- seriesLei intentionally omitted (NP-001) -->
      <repPdDate>2026-03-31</repPdDate>
    </genInfo>
    <fundInfo>
      <totAssets>1000000.00</totAssets>
      <totLiabs>0.00</totLiabs>
      <netAssets>1000000.00</netAssets>
    </fundInfo>
    <invstOrSecs>
      <invstOrSec>
        <name>Good Co</name>
        <lei>529900GOODCO000000000</lei>
        <title>Good Co</title>
        <cusip>111111111</cusip>
        <identifiers>
          <ncom:isin value="US1111111111"/>
          <ncom:ticker value="GOOD"/>
        </identifiers>
        <balance>100.0</balance>
        <valUSD>400000.00</valUSD>
        <pctVal>40.0</pctVal>
        <payoffProfile>Long</payoffProfile>
        <assetCat>EC</assetCat>
      </invstOrSec>
      <invstOrSec>
        <name>Mystery Holdco</name>
        <title>Mystery Holdco</title>
        <cusip>N/A</cusip>
        <identifiers/>
        <balance>50.0</balance>
        <valUSD>300000.00</valUSD>
        <pctVal>30.0</pctVal>
        <payoffProfile>Long</payoffProfile>
        <assetCat>EC</assetCat>
      </invstOrSec>
      <invstOrSec>
        <name>Bad Long Co</name>
        <lei>529900BADLONG00000000</lei>
        <title>Bad Long Co</title>
        <cusip>222222222</cusip>
        <identifiers>
          <ncom:isin value="US2222222222"/>
        </identifiers>
        <balance>10.0</balance>
        <valUSD>-5000.00</valUSD>
        <pctVal>0.5</pctVal>
        <payoffProfile>Long</payoffProfile>
        <assetCat>EC</assetCat>
      </invstOrSec>
    </invstOrSecs>
  </formData>
</edgarSubmission>"""
