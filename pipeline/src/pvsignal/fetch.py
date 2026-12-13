"""Fetch stage: discover the FDA's quarterly ASCII extracts and download them.

The FDA's file server limits each connection to about 40 KB/s but not the
number of connections (measured 2026-12-13, docs/08), so downloads run in
parallel and resume partial files with HTTP Range requests. A file counts as
fetched only once it opens as a zip and every member passes its CRC check.
"""

import hashlib
import re
import threading
import time
import zipfile
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

from pvsignal.jsonio import read_json, write_json
from pvsignal.quarters import Quarter

LISTING_URL = "https://fis.fda.gov/extensions/FPD-QDE-FAERS/FPD-QDE-FAERS.html"
USER_AGENT = "pvsignal-fetch/0.1"
MANIFEST = "manifest.json"
CHUNK = 1 << 16

_LINK = re.compile(
    r'href="(https://fis\.fda\.gov/content/Exports/(?:faers|aers)_ascii_(\d{4})[qQ]([1-4])\.zip)"'
)


@dataclass(frozen=True)
class Remote:
    quarter: Quarter
    url: str

    @property
    def filename(self) -> str:
        prefix = "faers" if self.quarter.era == "faers" else "aers"
        return f"{prefix}_ascii_{self.quarter}.zip"


def discover(html: str) -> list[Remote]:
    """ASCII extract links on the listing page, one per quarter, oldest first.

    The page carries commented-out duplicates of some entries; the first link
    seen for a quarter wins, and both copies point at the same file anyway.
    """
    found: dict[Quarter, Remote] = {}
    for m in _LINK.finditer(html):
        q = Quarter(int(m.group(2)), int(m.group(3)))
        found.setdefault(q, Remote(q, m.group(1)))
    return [found[q] for q in sorted(found)]


def is_complete_zip(path: Path) -> bool:
    try:
        with zipfile.ZipFile(path) as z:
            return z.testzip() is None
    except (zipfile.BadZipFile, OSError, EOFError):
        return False


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def download(client: httpx.Client, url: str, dest: Path, attempts: int = 8) -> None:
    """Download `url` to `dest`, resuming from whatever is already there.

    A partial file left by an earlier run, or by another tool, is resumed. If
    the server ignores the Range header and sends the whole file, the partial
    file is replaced rather than appended to.
    """
    part = dest.with_name(dest.name + ".part")
    if dest.exists() and not part.exists():
        dest.replace(part)  # an incomplete file under the final name
    last_error: Exception | None = None
    for attempt in range(attempts):
        have = part.stat().st_size if part.exists() else 0
        headers = {"Range": f"bytes={have}-"} if have else {}
        try:
            with client.stream("GET", url, headers=headers) as r:
                if r.status_code == 416:  # nothing left to send
                    break
                r.raise_for_status()
                mode = "ab" if r.status_code == 206 else "wb"
                with part.open(mode) as f:
                    for chunk in r.iter_bytes(CHUNK):
                        f.write(chunk)
            break
        except (httpx.HTTPError, OSError) as e:
            last_error = e
            time.sleep(min(60, 5 * 2**attempt))
    else:
        raise RuntimeError(f"giving up on {url} after {attempts} attempts") from last_error
    part.replace(dest)


@dataclass
class FetchResult:
    quarter: Quarter
    status: str  # "present" | "downloaded"
    bytes: int


def fetch(
    raw: Path,
    remotes: Iterable[Remote],
    client: httpx.Client,
    workers: int = 10,
    log: Callable[[str], None] = print,
) -> list[FetchResult]:
    """Make sure every remote is in `raw/` as a complete zip, and record it in the manifest."""
    raw.mkdir(parents=True, exist_ok=True)
    manifest_path = raw / MANIFEST
    manifest: dict[str, Any] = read_json(manifest_path) if manifest_path.exists() else {}
    files: dict[str, Any] = manifest.setdefault("files", {})
    lock = threading.Lock()

    def one(remote: Remote) -> FetchResult:
        dest = raw / remote.filename
        with lock:
            recorded = files.get(str(remote.quarter))
        if (
            recorded
            and dest.exists()
            and dest.stat().st_size == recorded["bytes"]
            and sha256(dest) == recorded["sha256"]
        ):
            return FetchResult(remote.quarter, "present", recorded["bytes"])
        status = "present"
        if not (dest.exists() and is_complete_zip(dest)):
            download(client, remote.url, dest)
            status = "downloaded"
            if not is_complete_zip(dest):
                dest.replace(dest.with_name(dest.name + ".bad"))
                raise RuntimeError(f"{remote.filename} is not a valid zip after download")
        entry = {
            "url": remote.url,
            "file": remote.filename,
            "bytes": dest.stat().st_size,
            "sha256": sha256(dest),
            "fetched_at": datetime.now(UTC).isoformat(timespec="seconds"),
        }
        with lock:
            files[str(remote.quarter)] = entry
        return FetchResult(remote.quarter, status, dest.stat().st_size)

    results: list[FetchResult] = []
    errors: list[str] = []
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(one, r): r for r in remotes}
        for fut in as_completed(futures):
            remote = futures[fut]
            try:
                res = fut.result()
            except Exception as e:  # report every failure, not just the first
                errors.append(f"{remote.quarter}: {e}")
                log(f"FAILED {remote.quarter}: {e}")
                continue
            results.append(res)
            log(f"{res.status:10} {res.quarter}  {res.bytes / 1e6:6.1f} MB")
            with lock:
                write_json(manifest_path, manifest)  # checkpoint after each file
    manifest["listing_url"] = LISTING_URL
    write_json(manifest_path, manifest)
    if errors:
        raise RuntimeError(f"{len(errors)} quarter(s) failed: " + "; ".join(errors))
    return sorted(results, key=lambda r: r.quarter)


def make_client() -> httpx.Client:
    return httpx.Client(
        headers={"User-Agent": USER_AGENT},
        timeout=httpx.Timeout(60.0, connect=30.0),
        follow_redirects=True,
    )
