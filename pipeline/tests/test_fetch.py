import io
import random
import zipfile
from pathlib import Path

import httpx
import pytest

from pvsignal.fetch import Remote, discover, download, fetch, is_complete_zip
from pvsignal.jsonio import read_json
from pvsignal.quarters import Quarter

LISTING = """
<a href="https://fis.fda.gov/content/Exports/faers_ascii_2025Q4.zip">ASCII</a>
<a href="https://fis.fda.gov/content/Exports/faers_xml_2025Q4.zip">XML</a>
<!-- <a href="https://fis.fda.gov/content/Exports/faers_ascii_2025Q4.zip">dup</a> -->
<a href="https://fis.fda.gov/content/Exports/faers_ascii_2026q3.zip">ASCII</a>
<a href="https://fis.fda.gov/content/Exports/aers_ascii_2004q1.zip">ASCII</a>
<a href="https://fis.fda.gov/content/Exports/aers_sgml_2004q1.zip">SGML</a>
"""


def zip_bytes(payload: bytes | None = None) -> bytes:
    if payload is None:  # incompressible, so the zip is as large as the payload
        payload = random.Random(0).randbytes(5000)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("ASCII/DEMO26Q3.txt", payload)
    return buf.getvalue()


def test_discover_ascii_links_once_each_oldest_first() -> None:
    found = discover(LISTING)
    assert [str(r.quarter) for r in found] == ["2004q1", "2025q4", "2026q3"]
    assert found[1].url.endswith("faers_ascii_2025Q4.zip")
    assert [r.filename for r in found] == [
        "aers_ascii_2004q1.zip",
        "faers_ascii_2025q4.zip",
        "faers_ascii_2026q3.zip",
    ]


class RangeServer:
    """Serves one file; honours Range unless told not to; can drop the connection once."""

    def __init__(self, body: bytes, honour_range: bool = True, fail_first: bool = False):
        self.body, self.honour_range, self.fail_first = body, honour_range, fail_first
        self.requests: list[str | None] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        rng = request.headers.get("range")
        self.requests.append(rng)
        if self.fail_first:
            self.fail_first = False
            raise httpx.ReadError("connection dropped")
        if rng and self.honour_range:
            start = int(rng.removeprefix("bytes=").rstrip("-"))
            if start >= len(self.body):
                return httpx.Response(416)
            return httpx.Response(206, content=self.body[start:])
        return httpx.Response(200, content=self.body)


def client_for(server: RangeServer) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(server))


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch: pytest.MonkeyPatch) -> None:
    def instant(_seconds: float) -> None:
        return None

    monkeypatch.setattr("pvsignal.fetch.time.sleep", instant)


def test_download_resumes_a_partial_file(tmp_path: Path) -> None:
    body = zip_bytes()
    dest = tmp_path / "q.zip"
    dest.write_bytes(body[:1000])  # left by an interrupted run, under the final name
    server = RangeServer(body)
    download(client_for(server), "https://x/q.zip", dest)
    assert dest.read_bytes() == body
    assert server.requests == ["bytes=1000-"]
    assert not (tmp_path / "q.zip.part").exists()


def test_download_restarts_when_range_is_ignored(tmp_path: Path) -> None:
    body = zip_bytes()
    dest = tmp_path / "q.zip"
    dest.write_bytes(b"garbage-prefix")
    download(client_for(RangeServer(body, honour_range=False)), "https://x/q.zip", dest)
    assert dest.read_bytes() == body


def test_download_retries_after_a_dropped_connection(tmp_path: Path) -> None:
    body = zip_bytes()
    server = RangeServer(body, fail_first=True)
    download(client_for(server), "https://x/q.zip", tmp_path / "q.zip")
    assert (tmp_path / "q.zip").read_bytes() == body
    assert len(server.requests) == 2


def test_fetch_adopts_complete_files_and_downloads_the_rest(tmp_path: Path) -> None:
    body = zip_bytes()
    have = tmp_path / "faers_ascii_2026q2.zip"
    have.write_bytes(zip_bytes(b"already here"))
    server = RangeServer(body)
    remotes = [
        Remote(Quarter(2026, 2), "https://x/faers_ascii_2026q2.zip"),
        Remote(Quarter(2026, 3), "https://x/faers_ascii_2026q3.zip"),
    ]
    results = fetch(tmp_path, remotes, client_for(server), workers=2, log=lambda _m: None)
    assert [(str(r.quarter), r.status) for r in results] == [
        ("2026q2", "present"),
        ("2026q3", "downloaded"),
    ]
    assert len(server.requests) == 1  # nothing fetched for the file already present
    files = read_json(tmp_path / "manifest.json")["files"]
    assert set(files) == {"2026q2", "2026q3"}
    assert files["2026q3"]["bytes"] == len(body) and len(files["2026q3"]["sha256"]) == 64

    # A second run trusts the manifest and touches nothing.
    server.requests.clear()
    again = fetch(tmp_path, remotes, client_for(server), workers=2, log=lambda _m: None)
    assert all(r.status == "present" for r in again) and server.requests == []


def test_fetch_reports_a_corrupt_download(tmp_path: Path) -> None:
    server = RangeServer(b"this is not a zip")
    remotes = [Remote(Quarter(2026, 3), "https://x/faers_ascii_2026q3.zip")]
    with pytest.raises(RuntimeError, match="1 quarter"):
        fetch(tmp_path, remotes, client_for(server), log=lambda _m: None)
    assert (tmp_path / "faers_ascii_2026q3.zip.bad").exists()
    assert not is_complete_zip(tmp_path / "faers_ascii_2026q3.zip.bad")
