"""EDGAR HTTP client: rate-limited, cached, with the SEC-required User-Agent.

The SEC asks every automated client to send a descriptive User-Agent and to
stay under 10 requests/second
(https://www.sec.gov/os/webmaster-faq#developers). This client enforces both:
a token-style minimum interval between requests and a fixed User-Agent header.

All GETs are cached to disk keyed by URL so repeated runs (and the test suite)
do not re-hit EDGAR. Pass ``force=True`` to bypass the cache.
"""
from __future__ import annotations

import hashlib
import json
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Optional

# The SEC requires a descriptive User-Agent identifying the requester.
USER_AGENT = "Lawrence Wolters lawrence.wolters10@gmail.com"

# SEC fair-access limit is 10 req/s; we stay comfortably under it.
_MIN_INTERVAL_S = 0.15  # ~6.7 req/s worst case

_DEFAULT_CACHE = Path(__file__).resolve().parent.parent / ".cache"


class EdgarClient:
    """A small, rate-limited, disk-cached HTTP client for EDGAR endpoints."""

    def __init__(
        self,
        user_agent: str = USER_AGENT,
        cache_dir: Optional[Path] = None,
        min_interval_s: float = _MIN_INTERVAL_S,
    ) -> None:
        self.user_agent = user_agent
        self.cache_dir = Path(cache_dir) if cache_dir else _DEFAULT_CACHE
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self._min_interval_s = min_interval_s
        self._last_request_t = 0.0
        self._lock = threading.Lock()

    # -- low-level fetch -------------------------------------------------
    def _cache_path(self, url: str) -> Path:
        digest = hashlib.sha256(url.encode("utf-8")).hexdigest()[:24]
        # keep a human-readable hint in the filename
        hint = url.rstrip("/").split("/")[-1][:40].replace("?", "_")
        return self.cache_dir / f"{digest}__{hint}"

    def _throttle(self) -> None:
        with self._lock:
            elapsed = time.monotonic() - self._last_request_t
            if elapsed < self._min_interval_s:
                time.sleep(self._min_interval_s - elapsed)
            self._last_request_t = time.monotonic()

    def get_bytes(self, url: str, force: bool = False) -> bytes:
        """Fetch ``url`` and return raw bytes, using the on-disk cache."""
        cache_path = self._cache_path(url)
        if cache_path.exists() and not force:
            return cache_path.read_bytes()

        self._throttle()
        req = urllib.request.Request(url, headers={"User-Agent": self.user_agent})
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                data = resp.read()
        except urllib.error.HTTPError as exc:  # surface a clear message
            raise RuntimeError(f"EDGAR HTTP {exc.code} for {url}") from exc
        except urllib.error.URLError as exc:
            raise RuntimeError(f"EDGAR network error for {url}: {exc.reason}") from exc
        cache_path.write_bytes(data)
        return data

    def get_text(self, url: str, force: bool = False) -> str:
        return self.get_bytes(url, force=force).decode("utf-8", errors="replace")

    def get_json(self, url: str, force: bool = False) -> Any:
        return json.loads(self.get_bytes(url, force=force))

    # -- EDGAR-specific helpers -----------------------------------------
    @staticmethod
    def normalize_cik(cik: str | int) -> str:
        """Return a 10-digit zero-padded CIK string (no 'CIK' prefix)."""
        digits = str(cik).upper().replace("CIK", "").strip()
        if not digits.isdigit():
            raise ValueError(f"CIK must be numeric, got {cik!r}")
        return digits.zfill(10)

    def get_submissions(self, cik: str | int, force: bool = False) -> dict:
        """Fetch the submissions JSON for a CIK."""
        cik10 = self.normalize_cik(cik)
        url = f"https://data.sec.gov/submissions/CIK{cik10}.json"
        return self.get_json(url, force=force)

    def get_company_concept(
        self, cik: str | int, taxonomy: str, tag: str, force: bool = False
    ) -> Optional[dict]:
        """Fetch the companyconcept history for one tag, or None if 404."""
        cik10 = self.normalize_cik(cik)
        url = (
            f"https://data.sec.gov/api/xbrl/companyconcept/"
            f"CIK{cik10}/{taxonomy}/{tag}.json"
        )
        try:
            return self.get_json(url, force=force)
        except RuntimeError as exc:
            if "HTTP 404" in str(exc):
                return None  # company has never reported this concept
            raise

    def filing_index(
        self, cik: str | int, accession: str, force: bool = False
    ) -> dict:
        """Fetch a filing's directory listing (index.json)."""
        cik_int = int(self.normalize_cik(cik))
        acc_nodash = accession.replace("-", "")
        url = (
            f"https://www.sec.gov/Archives/edgar/data/"
            f"{cik_int}/{acc_nodash}/index.json"
        )
        return self.get_json(url, force=force)

    def resolve_primary_ixbrl(
        self, cik: str | int, accession: str, force: bool = False
    ) -> str:
        """Return the URL of a filing's primary inline-XBRL document.

        Picks the first ``.htm``/``.html`` item that is not an index or an
        R-file (rendered financial-report fragment). Raises if none is found.
        """
        cik_int = int(self.normalize_cik(cik))
        acc_nodash = accession.replace("-", "")
        index = self.filing_index(cik, accession, force=force)
        items = index.get("directory", {}).get("item", [])
        base = (
            f"https://www.sec.gov/Archives/edgar/data/"
            f"{cik_int}/{acc_nodash}/"
        )
        candidates = []
        for it in items:
            name = it.get("name", "")
            low = name.lower()
            if not (low.endswith(".htm") or low.endswith(".html")):
                continue
            if "index" in low or (low.startswith("r") and low[1:2].isdigit()):
                continue
            if low.endswith("-index.htm") or low.endswith("-index.html"):
                continue
            candidates.append(name)
        if not candidates:
            raise RuntimeError(
                f"no primary iXBRL .htm document found in filing {accession}"
            )
        # Prefer the shortest name (the primary doc, not an exhibit) but keep
        # deterministic ordering.
        candidates.sort(key=lambda n: (len(n), n))
        return base + candidates[0]

    def resolve_nport_xml(
        self, cik: str | int, accession: str, force: bool = False
    ) -> str:
        """Return the URL of an N-PORT filing's primary XML document."""
        cik_int = int(self.normalize_cik(cik))
        acc_nodash = accession.replace("-", "")
        index = self.filing_index(cik, accession, force=force)
        items = index.get("directory", {}).get("item", [])
        base = (
            f"https://www.sec.gov/Archives/edgar/data/"
            f"{cik_int}/{acc_nodash}/"
        )
        # N-PORT primary document is conventionally primary_doc.xml.
        names = [it.get("name", "") for it in items]
        if "primary_doc.xml" in names:
            return base + "primary_doc.xml"
        xmls = [n for n in names if n.lower().endswith(".xml")]
        if not xmls:
            raise RuntimeError(f"no XML document found in N-PORT filing {accession}")
        xmls.sort(key=lambda n: (len(n), n))
        return base + xmls[0]


def parse_filing_url(url: str) -> tuple[int, str, str]:
    """Pull (cik, accession-no-dashes, filename) out of an EDGAR Archives URL.

    Accepts both document URLs and ``...-index.htm`` URLs of the form
    ``.../Archives/edgar/data/<CIK>/<ACCESSION_NODASH>/<file>``.
    """
    parts = [p for p in url.split("/") if p]
    try:
        i = parts.index("data")
    except ValueError as exc:
        raise ValueError(f"not an EDGAR Archives URL: {url}") from exc
    cik = int(parts[i + 1])
    accession = parts[i + 2]
    filename = parts[i + 3] if len(parts) > i + 3 else ""
    return cik, accession, filename
