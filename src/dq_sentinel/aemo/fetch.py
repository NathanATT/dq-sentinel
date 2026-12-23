"""Download AEMO's monthly price and demand files and check them against the manifest.

AEMO publishes one CSV per region per month on NEMweb, free and with no key:
https://www.nemweb.com.au/Reports/CURRENT/WebData/NEM/PRICEANDDEMAND/

The files used for the results in this repository are committed under
`real/aemo/raw/`, so nothing here is needed to reproduce them. This module is
for refreshing the data, or for checking that a fresh download matches what was
analysed.
"""

from __future__ import annotations

import csv
import hashlib
import re
import time
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from dq_sentinel.config import PROJECT_ROOT

BASE_URL = "https://www.nemweb.com.au/Reports/CURRENT/WebData/NEM/PRICEANDDEMAND/"
REAL_DIR = PROJECT_ROOT / "real" / "aemo"
RAW_DIR = REAL_DIR / "raw"
MANIFEST = REAL_DIR / "manifest.csv"
# NEMweb turns away requests with no browser-like user agent.
USER_AGENT = "Mozilla/5.0 (compatible; dq-sentinel)"
FILE_RE = re.compile(r"PRICE_AND_DEMAND_(\d{6})_([A-Z]+1)\.csv", re.IGNORECASE)


@dataclass(frozen=True)
class ManifestRow:
    file: str
    month: str
    region: str
    sha256: str
    bytes: int
    rows: int


def months(first: str, last: str) -> list[str]:
    """Every YYYYMM from `first` to `last`, inclusive."""
    y, m = int(first[:4]), int(first[4:])
    out = []
    while f"{y:04d}{m:02d}" <= last:
        out.append(f"{y:04d}{m:02d}")
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def _get(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=60) as resp:
        return resp.read()


def listing() -> dict[tuple[str, str], str]:
    """(month, region) -> file name, from the NEMweb directory page.

    The extension's case varies from month to month (.csv or .CSV), so names are
    read from the listing rather than built.
    """
    html = _get(BASE_URL).decode("utf-8", "replace")
    found = {}
    for name in re.findall(r'HREF="[^"]*/(PRICE_AND_DEMAND_[^"/]+)"', html, re.IGNORECASE):
        m = FILE_RE.fullmatch(name)
        if m:
            found[(m.group(1), m.group(2).upper())] = name
    return found


def describe(path: Path) -> ManifestRow:
    data = path.read_bytes()
    m = FILE_RE.fullmatch(path.name)
    if m is None:
        raise ValueError(f"{path.name} is not a PRICE_AND_DEMAND file")
    rows = max(data.count(b"\n") - 1, 0)
    return ManifestRow(
        path.name, m.group(1), m.group(2).upper(), hashlib.sha256(data).hexdigest(), len(data), rows
    )


def fetch(first: str, last: str, region: str, out: Path = RAW_DIR) -> list[ManifestRow]:
    out.mkdir(parents=True, exist_ok=True)
    names = listing()
    fetched = []
    for month in months(first, last):
        name = names.get((month, region))
        if name is None:
            raise FileNotFoundError(f"NEMweb lists no file for {region} {month}")
        (out / name).write_bytes(_get(BASE_URL + name))
        fetched.append(describe(out / name))
        time.sleep(0.2)  # be gentle with a public server
    return fetched


def write_manifest(rows: list[ManifestRow], path: Path = MANIFEST) -> None:
    with path.open("w", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["file", "month", "region", "sha256", "bytes", "rows"])
        for r in sorted(rows, key=lambda r: (r.region, r.month)):
            w.writerow([r.file, r.month, r.region, r.sha256, r.bytes, r.rows])


def read_manifest(path: Path = MANIFEST) -> list[ManifestRow]:
    with path.open() as f:
        return [
            ManifestRow(r["file"], r["month"], r["region"], r["sha256"], int(r["bytes"]),
                        int(r["rows"]))
            for r in csv.DictReader(f)
        ]  # fmt: skip


def verify(raw: Path = RAW_DIR, manifest: Path = MANIFEST) -> list[str]:
    """Problems found comparing the files in `raw` with the manifest (empty = all match)."""
    problems = []
    for row in read_manifest(manifest):
        path = raw / row.file
        if not path.exists():
            problems.append(f"{row.file} is missing")
            continue
        got = describe(path)
        if got.sha256 != row.sha256:
            problems.append(
                f"{row.file} differs from the manifest ({got.rows} rows, {row.rows} listed)"
            )
    listed = {r.file for r in read_manifest(manifest)}
    problems += [
        f"{p.name} is not in the manifest" for p in sorted(raw.glob("*")) if p.name not in listed
    ]
    return problems
